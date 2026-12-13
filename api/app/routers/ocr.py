import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from app.db import get_db
from app.deps import csrf_guard, current_user
from app.routers.library import enqueue, require

router = APIRouter(prefix="/documents", dependencies=[Depends(csrf_guard)])


def pending(db, user, doc, lock=False):
    require(db, "documents", doc, user)
    row = (
        db.execute(
            text(
                "select * from document_versions where document_id=:d and owner_id=:o order by version_no desc limit 1"
                + (" for update" if lock else "")
            ),
            {"d": doc, "o": user.id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Version unavailable")
    return row


@router.get("/{id}/ocr")
def pages(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    version = pending(db, user, id)
    if version.status != "needs_review":
        raise HTTPException(409, "OCR review is not pending")
    result = []
    for p in db.execute(
        text(
            "select id,page,width,height from ocr_pages where owner_id=:o and version_id=:v order by page"
        ),
        {"o": user.id, "v": version.id},
    ).mappings():
        words = (
            db.execute(
                text(
                    "select id,original,corrected,bbox,image_bbox,confidence from ocr_words where owner_id=:o and page_id=:p order by ordinal"
                ),
                {"o": user.id, "p": p.id},
            )
            .mappings()
            .all()
        )
        result.append(
            dict(p)
            | {
                "words": [
                    dict(word) | {"uncertain": word.confidence < 0.6} for word in words
                ]
            }
        )
    return {"version_id": version.id, "pages": result}


@router.get("/{id}/ocr/{page}/image")
def page_image(id: UUID, page: UUID, user=Depends(current_user), db=Depends(get_db)):
    version = pending(db, user, id)
    row = db.execute(
        text(
            "select image from ocr_pages where id=:p and version_id=:v and owner_id=:o"
        ),
        {"p": page, "v": version.id, "o": user.id},
    ).first()
    if not row:
        raise HTTPException(404, "Page unavailable")
    return Response(
        bytes(row.image),
        media_type="image/png",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class Correction(BaseModel):
    id: UUID
    text: str = Field(max_length=5000)


class Confirm(BaseModel):
    corrections: list[Correction] = Field(default_factory=list, max_length=20000)
    skip: bool = False


@router.post("/{id}/ocr/confirm", status_code=202)
def confirm(id: UUID, body: Confirm, user=Depends(current_user), db=Depends(get_db)):
    version = pending(db, user, id, True)
    if version.status != "needs_review":
        raise HTTPException(409, "OCR review is not pending")
    if len({x.id for x in body.corrections}) != len(body.corrections):
        raise HTTPException(422, "Duplicate word")
    if not body.skip:
        for word in body.corrections:
            result = db.execute(
                text("""update ocr_words set corrected=:value where id=:id and owner_id=:o and page_id in
                (select id from ocr_pages where version_id=:v and owner_id=:o)"""),
                {"value": word.text, "id": word.id, "o": user.id, "v": version.id},
            )
            if not result.rowcount:
                raise HTTPException(404, "Word unavailable")
    db.execute(
        text(
            "update document_versions set status='queued',ocr_confirmed=true,updated_at=now() where id=:v and owner_id=:o"
        ),
        {"v": version.id, "o": user.id},
    )
    db.commit()
    enqueue(user.id, version.id)
    return {"status": "queued"}


class AddText(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


@router.post("/{id}/ocr/{page}/text", status_code=201)
def add_text(
    id: UUID, page: UUID, body: AddText, user=Depends(current_user), db=Depends(get_db)
):
    version = pending(db, user, id, True)
    if version.status != "needs_review":
        raise HTTPException(409, "OCR review is not pending")
    row = (
        db.execute(
            text(
                "select * from ocr_pages where id=:p and version_id=:v and owner_id=:o"
            ),
            {"p": page, "v": version.id, "o": user.id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Page unavailable")
    # A user transcription with no detected word boxes is associated with the full page.
    if db.execute(
        text("select 1 from ocr_words where page_id=:p limit 1"), {"p": page}
    ).first():
        raise HTTPException(409, "Edit detected words instead")
    import pymupdf

    if version.storage_path.lower().endswith(".pdf"):
        with pymupdf.open(version.storage_path) as pdf:
            rect = pdf[row.page - 1].rect
            bbox = [0, 0, rect.width, rect.height]
    else:
        bbox = [0, 0, row.width, row.height]
    db.execute(
        text("""insert into ocr_words(owner_id,page_id,ordinal,original,corrected,bbox,image_bbox,confidence)
        values(:o,:p,0,'',:value,cast(:bbox as jsonb),cast(:image_bbox as jsonb),0)"""),
        {
            "o": user.id,
            "p": page,
            "value": body.text,
            "bbox": json.dumps(bbox),
            "image_bbox": json.dumps([0, 0, row.width, row.height]),
        },
    )
    db.commit()
    return {"ok": True}
