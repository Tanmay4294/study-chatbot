import argparse
import json
from itertools import batched

from sqlalchemy import text

from app.db import Session
from app.settings import settings


def reembed(db, embed, model_name, *, force=False, batch_size=32, owner=None):
    """Recompute chunk vectors with the supplied embedder and update each current version."""
    versions = (
        db.execute(
            text(
                """select v.id, v.owner_id from document_versions v
                join documents d on d.id=v.document_id and d.owner_id=v.owner_id
                where d.deleted_at is null and d.current_version_id=v.id
                and (cast(:force as boolean) or v.embedding_model is distinct from :model)
                and (cast(:owner as uuid) is null or v.owner_id=:owner)
                order by v.id"""
            ),
            {"model": model_name, "force": force, "owner": owner},
        )
        .mappings()
        .all()
    )
    chunks_done = 0
    for version in versions:
        rows = (
            db.execute(
                text(
                    "select id,text from chunks where version_id=:v and owner_id=:o order by ordinal"
                ),
                {"v": version["id"], "o": version["owner_id"]},
            )
            .mappings()
            .all()
        )
        for batch in batched(rows, batch_size):
            vectors = embed.embed([row["text"] for row in batch])
            for row, vector in zip(batch, vectors, strict=True):
                if len(vector) != settings.embed_dim:
                    raise ValueError(
                        f"Embedding model returned {len(vector)} dimensions; "
                        f"this schema requires {settings.embed_dim}."
                    )
                db.execute(
                    text(
                        "update chunks set embedding=cast(:vec as vector) where id=:id and owner_id=:o"
                    ),
                    {
                        "vec": json.dumps(list(map(float, vector))),
                        "id": row["id"],
                        "o": version["owner_id"],
                    },
                )
                chunks_done += 1
            db.commit()
        db.execute(
            text(
                """update document_versions set embedding_model=:model, embedding_dim=:dim
                where id=:v and owner_id=:o"""
            ),
            {
                "model": model_name,
                "dim": settings.embed_dim,
                "v": version["id"],
                "o": version["owner_id"],
            },
        )
        db.commit()
    return {"versions": len(versions), "chunks": chunks_done}


def main():
    parser = argparse.ArgumentParser(
        description="Recompute chunk embeddings for current document versions."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-embed every current version, including ones already marked with this model.",
    )
    args = parser.parse_args()
    from worker.ingest import embedder

    with Session() as db:
        result = reembed(db, embedder(), settings.embed_model, force=args.force)
    print(
        f"Re-embedded {result['chunks']} chunks in {result['versions']} versions "
        f"with {settings.embed_model}."
    )


if __name__ == "__main__":
    main()
