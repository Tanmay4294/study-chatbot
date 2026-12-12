import json
from functools import lru_cache
from itertools import batched
from uuid import UUID, uuid5
from sqlalchemy import text
from app.db import Session, engine
from app.ingestion import blocks, chunks
from app.providers.embed import FakeEmbedder
from app.settings import settings
from worker.app import app


@lru_cache
def embedder():
    if settings.embed_model == "fake":
        return FakeEmbedder()
    from fastembed import TextEmbedding

    return TextEmbedding(
        model_name=settings.embed_model, cache_dir="/data/models", threads=2
    )


def run(owner, version):
    key = dict(o=owner, v=version)
    # Only one worker may process a version. Session-level lock spans status commits.

    with engine.connect() as conn:
        lock = "hashtextextended(:v,0)"
        if not conn.scalar(text(f"select pg_try_advisory_lock({lock})"), key):
            return
        conn.commit()
        try:
            with Session(bind=conn) as db:
                row = (
                    db.execute(
                        text("""select v.*, d.deleted_at from document_versions v join documents d
                    on d.id=v.document_id and d.owner_id=v.owner_id where v.owner_id=:o and v.id=cast(:v as uuid)"""),
                        key,
                    )
                    .mappings()
                    .first()
                )
                if (
                    not row
                    or row.deleted_at
                    or row.status not in ("queued", "processing")
                ):
                    return
                key["d"] = row.document_id
                db.execute(
                    text(
                        "update document_versions set status='processing',updated_at=now() where id=:v and owner_id=:o"
                    ),
                    key,
                )
                db.commit()
                try:
                    units = list(blocks(row.storage_path))
                    pages = sorted({b["page"] for b in units if b.get("needs_ocr")})
                    db.execute(
                        text("delete from chunks where version_id=:v and owner_id=:o"),
                        key,
                    )
                    n = 0
                    for batch in batched(chunks(units), 32):
                        vectors = embedder().embed([c["text"] for c in batch])
                        for c, vec in zip(batch, vectors, strict=True):
                            db.execute(
                                text("""insert into chunks(id,owner_id,document_id,version_id,ordinal,text,chapter,section,locator,embedding)
                                values(:id,:o,:d,:v,:n,:text,:chapter,:section,cast(:loc as jsonb),cast(:vec as vector))"""),
                                dict(
                                    **key,
                                    **c,
                                    id=uuid5(UUID(version), str(n)),
                                    n=n,
                                    loc=json.dumps(c["locator"]),
                                    vec=json.dumps(list(map(float, vec))),
                                ),
                            )
                            n += 1
                    published = db.execute(
                        text(
                            """update documents set current_version_id=:v where id=:d and owner_id=:o and deleted_at is null"""
                        ),
                        key,
                    )
                    if not published.rowcount:
                        db.rollback()
                        return
                    db.execute(
                        text("""update document_versions set status='ready',error=null,embedding_model=:model,embedding_dim=384,
                        ocr_pages=cast(:pages as jsonb),updated_at=now() where id=:v and owner_id=:o"""),
                        dict(
                            **key, model=settings.embed_model, pages=json.dumps(pages)
                        ),
                    )
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    db.execute(
                        text(
                            "update document_versions set status='failed',error=:error,updated_at=now() where id=:v and owner_id=:o"
                        ),
                        dict(**key, error=f"Ingestion failed ({type(exc).__name__})"),
                    )
                    db.commit()
                    raise
        finally:
            conn.execute(text(f"select pg_advisory_unlock({lock})"), key)
            conn.commit()


@app.task(acks_late=True)
def process_version(owner, version):
    run(owner, version)


@app.task
def reconcile():
    with Session() as db:
        rows = db.execute(
            text("""select v.owner_id,v.id from document_versions v join documents d on v.document_id=d.id and v.owner_id=d.owner_id
            where d.deleted_at is null and ((status='queued' and updated_at<now()-interval '2 minutes')
            or (status='processing' and updated_at<now()-interval '15 minutes'))""")
        )
        for owner, version in rows:
            process_version.delay(str(owner), str(version))
