import json
from functools import lru_cache
from itertools import batched
from uuid import UUID, uuid5
from sqlalchemy import text
from app.db import Session, engine
from app.ingestion import blocks, chunks
from app.ocr import lines_from_words, provider, render_page
from pathlib import Path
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


def beat(db, key):
    """Refresh updated_at and commit staged rows (invisible until publish)."""
    db.execute(
        text(
            "update document_versions set updated_at=now() where id=:v and owner_id=:o"
        ),
        key,
    )
    db.commit()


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
                attempts = db.execute(
                    text(
                        "update document_versions set attempts=attempts+1,status='processing',updated_at=now() where id=:v and owner_id=:o returning attempts"
                    ),
                    key,
                ).scalar_one()
                if attempts > 3:
                    db.execute(
                        text(
                            "update document_versions set status='failed',error=:error,updated_at=now() where id=:v and owner_id=:o"
                        ),
                        key
                        | {
                            "error": "Failed three times. The file may be too large or damaged."
                        },
                    )
                    db.commit()
                    return
                db.commit()
                try:
                    is_image = Path(row.storage_path).suffix.lower() in (
                        ".png",
                        ".jpg",
                        ".jpeg",
                    )
                    units = [] if is_image else list(blocks(row.storage_path))
                    total_pages = len({u["page"] for u in units if u.get("page")})
                    pages = sorted({b["page"] for b in units if b.get("needs_ocr")})
                    if is_image:
                        pages = [1]
                    needs_ocr_review = is_image or (
                        bool(pages) and (len(pages) / max(total_pages, 1) > 0.30)
                    )
                    if pages and needs_ocr_review and not row.ocr_confirmed:
                        db.execute(
                            text(
                                "delete from ocr_pages where version_id=:v and owner_id=:o"
                            ),
                            key,
                        )
                        for page_number in pages:
                            image, width, height, words = render_page(
                                row.storage_path, page_number, provider()
                            )
                            page_id = db.execute(
                                text("""insert into ocr_pages(owner_id,version_id,page,image,width,height)
                                values(:o,:v,:page,:image,:width,:height) returning id"""),
                                key
                                | {
                                    "page": page_number,
                                    "image": image,
                                    "width": width,
                                    "height": height,
                                },
                            ).scalar_one()
                            for index, word in enumerate(words):
                                db.execute(
                                    text("""insert into ocr_words(owner_id,page_id,ordinal,original,bbox,image_bbox,confidence)
                                    values(:o,:page_id,:ordinal,:original,cast(:bbox as jsonb),cast(:image_bbox as jsonb),:confidence)"""),
                                    {
                                        "o": owner,
                                        "page_id": page_id,
                                        "ordinal": index,
                                        "original": word["text"],
                                        "bbox": json.dumps(word["bbox"]),
                                        "image_bbox": json.dumps(word["image_bbox"]),
                                        "confidence": word["confidence"],
                                    },
                                )
                            beat(db, key)
                        if pages:
                            live = db.execute(
                                text(
                                    "select id from documents where id=:d and owner_id=:o and deleted_at is null for update"
                                ),
                                key,
                            ).first()
                            if not live:
                                db.rollback()
                                return
                            updated = db.execute(
                                text("""update document_versions set status='needs_review',ocr_pages=cast(:pages as jsonb),updated_at=now()
                                where id=:v and owner_id=:o and exists(select 1 from documents where id=:d and owner_id=:o and deleted_at is null)"""),
                                key | {"pages": json.dumps(pages)},
                            )
                            if not updated.rowcount:
                                db.rollback()
                                return
                            db.commit()
                            return
                    if row.ocr_confirmed:
                        for page_number in pages:
                            words = (
                                db.execute(
                                    text("""select w.original,w.corrected,w.bbox,w.image_bbox from ocr_words w join ocr_pages p on p.id=w.page_id and p.owner_id=w.owner_id
                                where p.version_id=:v and p.page=:page and p.owner_id=:o order by w.ordinal"""),
                                    key | {"page": page_number},
                                )
                                .mappings()
                                .all()
                            )
                            if words:
                                units = [
                                    u for u in units if u.get("page") != page_number
                                ]
                                units.extend(
                                    line | {"page": page_number, "needs_ocr": True}
                                    for line in lines_from_words(words)
                                )
                        units.sort(key=lambda u: u.get("page") or 0)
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
                        beat(db, key)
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
                    detail = str(exc).strip()
                    reason = (
                        f"Ingestion failed ({type(exc).__name__}): {detail[:200]}"
                        if detail
                        else f"Ingestion failed ({type(exc).__name__})"
                    )
                    db.execute(
                        text(
                            "update document_versions set status='failed',error=:error,updated_at=now() where id=:v and owner_id=:o"
                        ),
                        dict(**key, error=reason),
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
