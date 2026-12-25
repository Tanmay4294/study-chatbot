import json
from typing import Annotated, Literal
from uuid import UUID
import pymupdf
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import text
from app.db import get_db, Session
from app.deps import current_user, csrf_guard
from app.answers import REWRITE, stream_answer, stream_notes
from app.providers.llm import ExtractiveLLM, TEMPORARY_PROVIDER_ERRORS, get_llm
from app.ratelimit import limit
from app.retrieval import BASE, FIELDS, Mode, check_docs, retrieve
from app.settings import settings

router = APIRouter(dependencies=[Depends(csrf_guard)])


class Selection(BaseModel):
    document_ids: list[UUID] = Field(min_length=1, max_length=100)


class Search(Selection):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    mode: Mode = "reranked"
    page: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    chunk_ids: list[UUID] | None = Field(default=None, max_length=100)
    bbox: tuple[float, float, float, float] | None = None

    @model_validator(mode="after")
    def valid_bbox(self):
        if self.page_end and (not self.page or self.page_end < self.page):
            raise ValueError("The ending page must follow the starting page")
        if self.bbox and (
            not self.page
            or self.bbox[0] >= self.bbox[2]
            or self.bbox[1] >= self.bbox[3]
        ):
            raise ValueError("A region requires a page and ordered coordinates")
        return self


class Ask(Search):
    conversation_id: UUID
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    answer_format: Literal["plain", "notes"] = "plain"
    learning_mode: Literal[
        "beginner",
        "technical",
        "teacher",
        "examples",
        "exam",
        "revision",
        "socratic",
        "interview",
    ] = "technical"


def owned(db, owner, id, lock=False):
    row = (
        db.execute(
            text(
                "select * from conversations where id=:id and owner_id=:owner"
                + (" for update" if lock else "")
            ),
            dict(id=id, owner=owner),
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Conversation unavailable")
    return row


@router.post("/conversations", status_code=201)
def create(body: Selection, user=Depends(current_user), db=Depends(get_db)):
    check_docs(db, user.id, body.document_ids)
    row = (
        db.execute(
            text(
                """insert into conversations(owner_id,title,selected_document_ids) values(:o,'New conversation',:docs) returning *"""
            ),
            dict(o=user.id, docs=body.document_ids),
        )
        .mappings()
        .one()
    )
    db.commit()
    return row


@router.get("/conversations")
def conversations(
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    user=Depends(current_user),
    db=Depends(get_db),
):
    return (
        db.execute(
            text(
                "select * from conversations where owner_id=:o order by created_at desc limit :limit offset :offset"
            ),
            {"o": user.id, "limit": limit, "offset": offset},
        )
        .mappings()
        .all()
    )


@router.get("/conversations/{id}")
def history(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    row = owned(db, user.id, id)
    messages = (
        db.execute(
            text(
                "select id,role,content,claims,notes,debug from messages where conversation_id=:id and owner_id=:o order by id"
            ),
            dict(id=id, o=user.id),
        )
        .mappings()
        .all()
    )
    return dict(**row, messages=messages)


@router.post("/search")
def search(body: Search, user=Depends(current_user), db=Depends(get_db)):
    return retrieve(
        db,
        user.id,
        body.document_ids,
        body.question,
        body.mode,
        body.page,
        body.chunk_ids,
        bbox=body.bbox,
        page_end=body.page_end,
    )


def source(db, user, id):
    row = (
        db.execute(
            text(FIELDS + ",v.storage_path" + BASE + " and c.id=:id"),
            dict(owner=user.id, id=id),
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Passage unavailable")
    return dict(row)


@router.get("/chunks/{id}")
def passage(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    row = source(db, user, id)
    if row["mime"] == "application/pdf" and row["locator"].get("page"):
        with pymupdf.open(row["storage_path"]) as pdf:
            rect = pdf[row["locator"]["page"] - 1].rect
            row["page_width"], row["page_height"] = rect.width, rect.height
    elif row["mime"].startswith("image/"):
        from PIL import Image, ImageOps

        with Image.open(row["storage_path"]) as image:
            image = ImageOps.exif_transpose(image)
            row["page_width"], row["page_height"] = image.size
    row.pop("storage_path")
    return row


@router.get("/chunks/{id}/highlight")
def highlight(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    row = source(db, user, id)
    if row["mime"].startswith("image/"):
        from app.ocr import highlighted_image

        return Response(
            highlighted_image(row["storage_path"], row["locator"].get("bboxes", [])),
            media_type="image/png",
            headers={"Cache-Control": "private,no-store"},
        )
    if row["mime"] != "application/pdf":
        raise HTTPException(404, "PDF unavailable")
    with pymupdf.open(row["storage_path"]) as pdf:
        page = pdf[row["locator"]["page"] - 1]
        for box in row["locator"]["bboxes"]:
            page.draw_rect(
                pymupdf.Rect(box),
                color=None,
                fill=(1, 0.8, 0),
                fill_opacity=0.35,
                overlay=True,
            )
        scale = min(1.5, 1200 / max(page.rect.width, page.rect.height))
        return Response(
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"),
            media_type="image/png",
            headers={"Cache-Control": "private,no-store"},
        )


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, default=str)}\n\n"


def _existing_turn(session, owner, conversation_id, idempotency_key):
    if not idempotency_key:
        return None
    row = (
        session.execute(
            text("""select id,content,claims,notes,debug from messages
                where owner_id=:o and conversation_id=:id and idempotency_key=:k and role='assistant'"""),
            dict(o=owner, id=conversation_id, k=idempotency_key),
        )
        .mappings()
        .first()
    )
    if not row:
        return None
    return dict(
        text=row["content"],
        claims=row["claims"],
        notes=row["notes"],
        abstained=bool((row["debug"] or {}).get("abstained", False)),
        message_id=row["id"],
    )


@router.post("/chat/ask")
def ask(body: Ask, user=Depends(current_user), db=Depends(get_db)):
    limit("ask-user", str(user.id), 30, 60)
    owner = user.id
    owned(db, owner, body.conversation_id)
    check_docs(db, owner, body.document_ids)
    db.rollback()

    def stream():
        yield event("status", {"step": "rewriting"})
        try:
            key = dict(o=owner, id=body.conversation_id)
            with Session() as session:
                existing = _existing_turn(
                    session, owner, body.conversation_id, body.idempotency_key
                )
                if existing:
                    for token in existing["text"].splitlines(keepends=True):
                        for start in range(0, len(token), 16):
                            yield event("token", {"t": token[start : start + 16]})
                    yield event("final", existing)
                    return
                turns = (
                    session.execute(
                        text(
                            """select role,left(content,400) as content from messages where owner_id=:o and conversation_id=:id order by id desc limit 6"""
                        ),
                        key,
                    )
                    .mappings()
                    .all()
                )
            llm = get_llm()
            q = body.question
            if turns:
                history = json.dumps(dict(question=q, history=[dict(t) for t in reversed(turns)]))
                try:
                    rewrite = llm.complete(REWRITE, history)
                except TEMPORARY_PROVIDER_ERRORS:
                    rewrite = ExtractiveLLM().complete(REWRITE, history)
                q = rewrite.strip()[:2000] or q
            yield event("status", {"step": "retrieving", "query": q})
            with Session() as session:
                rows = retrieve(
                    session,
                    owner,
                    body.document_ids,
                    q,
                    body.mode,
                    body.page,
                    body.chunk_ids,
                    bbox=body.bbox,
                    page_end=body.page_end,
                )
                paper_freq = {}
                if body.answer_format == "notes":
                    freq_rows = (
                        session.execute(
                            text("""select t.name, count(distinct pq.paper_id) as papers,
                                (select count(*) from papers p join documents d on d.id=p.document_id
                                 and d.owner_id=p.owner_id and d.deleted_at is null
                                 where p.owner_id=t.owner_id and p.collection_id=t.collection_id) as total
                                from topics t left join paper_questions pq on pq.topic_id=t.id and pq.owner_id=t.owner_id
                                where t.owner_id=:o group by t.id"""),
                            {"o": owner},
                        )
                        .mappings()
                        .all()
                    )
                    paper_freq = {
                        r["name"]: (int(r["papers"]), int(r["total"]))
                        for r in freq_rows
                        if r["total"]
                    }
            yield event("status", {"step": "answering"})
            result = None
            stream_iter = (
                stream_notes(
                    llm,
                    q,
                    rows,
                    settings.abstain_threshold,
                    body.learning_mode,
                    paper_freq=paper_freq,
                )
                if body.answer_format == "notes"
                else stream_answer(
                    llm, q, rows, settings.abstain_threshold, body.learning_mode
                )
            )
            for kind, payload in stream_iter:
                if kind == "token":
                    yield event("token", {"t": payload})
                elif kind == "final":
                    result = payload
            debug = dict(
                query=q,
                mode=body.mode,
                answer_format=body.answer_format,
                learning_mode=body.learning_mode,
                page=body.page,
                chunk_ids=body.chunk_ids,
                bbox=body.bbox,
                page_end=body.page_end,
                document_ids=body.document_ids,
                retrieved=[r["id"] for r in rows],
                abstained=result["abstained"],
            )
            with Session() as session:
                convo = owned(session, owner, body.conversation_id, True)
                existing = _existing_turn(
                    session, owner, body.conversation_id, body.idempotency_key
                )
                if existing:
                    result = existing
                else:
                    for role, content, claims, notes_val in [
                        ("user", body.question, [], None),
                        (
                            "assistant",
                            result["text"],
                            result["claims"],
                            result.get("notes"),
                        ),
                    ]:
                        saved = session.execute(
                            text("""insert into messages(owner_id,conversation_id,role,content,claims,notes,debug,idempotency_key)
                            values(:o,:id,:role,:content,cast(:claims as jsonb),cast(:notes as jsonb),cast(:debug as jsonb),:idem) returning id"""),
                            key
                            | dict(
                                role=role,
                                content=content,
                                claims=json.dumps(claims),
                                notes=json.dumps(notes_val, default=str)
                                if notes_val is not None
                                else None,
                                debug=json.dumps(debug, default=str),
                                idem=body.idempotency_key
                                if role == "assistant"
                                else None,
                            ),
                        )
                        if role == "assistant":
                            result["message_id"] = saved.scalar_one()
                    session.execute(
                        text(
                            "update conversations set title=:title,selected_document_ids=:docs where owner_id=:o and id=:id"
                        ),
                        key
                        | dict(
                            title=convo.title if turns else body.question[:80],
                            docs=body.document_ids,
                        ),
                    )
                    session.commit()
            yield event("final", result)
        except HTTPException as exc:
            yield event("error",{"message":str(exc.detail)})
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Chat turn failed")
            yield event(
                "error",
                {
                    "message": "Could not complete this turn. Check the model configuration and retry."
                },
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
