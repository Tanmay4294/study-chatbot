from app.updates import snapshot as source_snapshot, model_version, review
from app.settings import settings
from pathlib import Path
from typing import Annotated
import os
from tempfile import NamedTemporaryFile
import hashlib
import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from kombu.exceptions import OperationalError
from app.db import get_db
from app.deps import current_user, csrf_guard
from app.pack_export import html_export, markdown_export
from worker.packs import build_pack

router = APIRouter(prefix="/packs", dependencies=[Depends(csrf_guard)])


class RequestPack(BaseModel):
    conversation_id: UUID | None = None
    collection_id: UUID | None = None
    settings: dict = Field(default_factory=dict)


class CardUpdate(BaseModel):
    state: str = Field(pattern="^(new|saved|difficult)$")


class SaveAnswer(BaseModel):
    message_id: int


def owned(db, owner, pack):
    row = (
        db.execute(
            text("select * from packs where id=:p and owner_id=:o"),
            {"p": pack, "o": owner},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Pack unavailable")
    return row


def queue(owner, pack):
    try:
        build_pack.apply_async(args=[str(owner), str(pack)], retry=False)
    except OperationalError:
        pass


@router.post("", status_code=202)
def create(body: RequestPack, user=Depends(current_user), db=Depends(get_db)):
    if bool(body.conversation_id) == bool(body.collection_id):
        raise HTTPException(422, "Select one conversation or collection")
    owner = user.id
    if body.conversation_id:
        convo = (
            db.execute(
                text(
                    "select * from conversations where id=:id and owner_id=:o for update"
                ),
                {"id": body.conversation_id, "o": owner},
            )
            .mappings()
            .first()
        )
        if not convo:
            raise HTTPException(404, "Conversation unavailable")
        ids = convo.selected_document_ids
        revision = db.scalar(
            text(
                "select coalesce(max(id),0) from messages where conversation_id=:id and owner_id=:o"
            ),
            {"id": body.conversation_id, "o": owner},
        )
        title = convo.title
    else:
        collection = (
            db.execute(
                text("select * from collections where id=:id and owner_id=:o"),
                {"id": body.collection_id, "o": owner},
            )
            .mappings()
            .first()
        )
        if not collection:
            raise HTTPException(404, "Collection unavailable")
        ids = db.scalars(
            text(
                "select document_id from collection_documents where collection_id=:id"
            ),
            {"id": body.collection_id},
        ).all()
        revision = 0
        title = collection.name
    snapshot = source_snapshot(db, owner, ids)
    if not snapshot:
        raise HTTPException(422, "No ready document passages found")
    frequency = []
    if body.collection_id:
        frequency = [
            dict(row)
            for row in db.execute(
                text("""select t.id,t.name,count(distinct q.paper_id) as papers,count(distinct q.id) as questions,
            (select count(*) from papers p join documents d on d.id=p.document_id and d.owner_id=p.owner_id and d.deleted_at is null where p.owner_id=t.owner_id and p.collection_id=t.collection_id) as total_papers
            from topics t left join paper_questions q on q.topic_id=t.id and q.owner_id=t.owner_id
            where t.owner_id=:o and t.collection_id=:c group by t.id order by t.id"""),
                {"o": owner, "c": body.collection_id},
            ).mappings()
        ]
    key = hashlib.sha256(
        json.dumps(
            [
                str(owner),
                str(body.conversation_id),
                str(body.collection_id),
                revision,
                body.settings,
                snapshot,
                frequency,
                model_version(),
            ],
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        ).encode()
    ).hexdigest()
    params = {
        "o": owner,
        "conversation": body.conversation_id,
        "collection": body.collection_id,
        "title": title,
        "key": key,
        "settings": json.dumps(body.settings, sort_keys=True),
        "snapshot": json.dumps(snapshot),
        "model": model_version(),
    }
    row = (
        db.execute(
            text("""insert into packs(owner_id,conversation_id,collection_id,title,job_key,status,settings,source_snapshot,model_version)
        values(:o,:conversation,:collection,:title,:key,'queued',cast(:settings as jsonb),cast(:snapshot as jsonb),:model)
        on conflict(job_key) do nothing returning id,status"""),
            params,
        )
        .mappings()
        .first()
    )
    if not row:
        row = (
            db.execute(
                text("select id,status from packs where owner_id=:o and job_key=:key"),
                params,
            )
            .mappings()
            .one()
        )
    db.commit()
    if row.status == "queued":
        queue(owner, row.id)
    return dict(row)


@router.get("")
def list_packs(
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    user=Depends(current_user),
    db=Depends(get_db),
):
    return (
        db.execute(
            text(
                "select id,title,status,error,conversation_id,collection_id,created_at,settings,revision_no,current_revision_id,root_id from packs where owner_id=:o order by created_at desc limit :limit offset :offset"
            ),
            {"o": user.id, "limit": limit, "offset": offset},
        )
        .mappings()
        .all()
    )


@router.get("/{id}")
def get_pack(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    pack = owned(db, user.id, id)
    if pack.status != "ready":
        return dict(
            id=pack.id,
            title=pack.title,
            status=pack.status,
            error=pack.error,
            sections=[],
            cards=[],
        )
    sections = (
        db.execute(
            text(
                "select id,kind,title,body,chunk_ids,excerpts,notes from revision_sections where pack_id=:p order by kind,ordinal"
            ),
            {"p": id},
        )
        .mappings()
        .all()
    )
    cards = (
        db.execute(
            text(
                "select id,question,answer,chunk_ids,difficulty,state,excerpts from flashcards where pack_id=:p and owner_id=:o order by id"
            ),
            {"p": id, "o": user.id},
        )
        .mappings()
        .all()
    )
    return {
        "id": pack.id,
        "title": pack.title,
        "status": pack.status,
        "error": pack.error,
        "sections": sections,
        "cards": cards,
    }


@router.post("/{id}/retry", status_code=202)
def retry(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    pack = owned(db, user.id, id)
    if pack.parent_id:
        current = db.scalar(
            text(
                "select current_revision_id from packs where id=:root and owner_id=:o for update"
            ),
            {"root": pack.root_id, "o": user.id},
        )
        active = db.scalar(
            text("select id from packs where parent_id=:p and status<>'failed'"),
            {"p": pack.parent_id},
        )
        if current != pack.parent_id or active:
            raise HTTPException(409, "A later update superseded this revision")
    changed = db.execute(
        text(
            "update packs set status='queued',updated_at=now(),error=null where id=:p and owner_id=:o and status='failed'"
        ),
        {"p": id, "o": user.id},
    )
    if not changed.rowcount:
        raise HTTPException(409, "Only failed packs can be retried")
    db.commit()
    queue(user.id, id)
    return {"status": "queued"}


@router.post("/{id}/cards/{card}")
def update_card(
    id: UUID,
    card: UUID,
    body: CardUpdate,
    user=Depends(current_user),
    db=Depends(get_db),
):
    owned(db, user.id, id)
    result = db.execute(
        text(
            "update flashcards set state=:state where id=:card and pack_id=:p and owner_id=:o"
        ),
        {"state": body.state, "card": card, "p": id, "o": user.id},
    )
    if not result.rowcount:
        raise HTTPException(404, "Card unavailable")
    db.commit()
    return {"ok": True}


@router.post("/{id}/answers", status_code=201)
def save_answer(
    id: UUID, body: SaveAnswer, user=Depends(current_user), db=Depends(get_db)
):
    pack = owned(db, user.id, id)
    if pack.status != "ready":
        raise HTTPException(409, "Pack is not ready")
    message = (
        db.execute(
            text(
                "select claims,notes,content from messages where id=:m and owner_id=:o and conversation_id=:c and role='assistant'"
            ),
            {"m": body.message_id, "o": user.id, "c": pack.conversation_id},
        )
        .mappings()
        .first()
    )
    if not message:
        raise HTTPException(404, "Answer unavailable")
    notes_data = message.get("notes")
    if notes_data:
        note_ids = []
        for k in ("one_line", "mnemonic"):
            if notes_data.get(k):
                note_ids.extend(notes_data[k].get("chunk_ids", []))
        for k in ("key_points", "tables", "terms", "steps", "formulas", "exam_tips"):
            for item in notes_data.get(k, []):
                note_ids.extend(item.get("chunk_ids", []))
        ids = list(dict.fromkeys(UUID(cid) for cid in note_ids))
        if not ids:
            raise HTTPException(422, "Answer must have citations")
        body_text = message["content"]
    else:
        claims = [c for c in message.claims if c.get("supported") and c.get("sources")]
        if not claims or len(claims) != len(message.claims):
            raise HTTPException(422, "Answer must have citations for every claim")
        ids = list(dict.fromkeys(UUID(s["chunk_id"]) for c in claims for s in c["sources"]))
        body_text = " ".join(c["text"] for c in claims)
    snapshot = {u["id"]: u for u in pack.source_snapshot}
    if any(str(cid) not in snapshot for cid in ids):
        raise HTTPException(422, "Answer sources are not in this pack snapshot")
    excerpts = [
        snapshot[str(cid)]["document_title"]
        + " — "
        + snapshot[str(cid)]["location"]
        + "\n"
        + snapshot[str(cid)]["text"]
        for cid in ids
    ]
    db.execute(
        text("select id from packs where id=:p and owner_id=:o for update"),
        {"p": id, "o": user.id},
    )
    ordinal = db.scalar(
        text(
            "select coalesce(max(ordinal),-1)+1 from revision_sections where pack_id=:p and kind='saved_answer'"
        ),
        {"p": id},
    )
    sid = db.scalar(
        text("""insert into pack_sections(pack_id,kind,ordinal,title,body,chunk_ids,source_fingerprint,prompt_version,excerpts,notes)
        values(:p,'saved_answer',:n,'Saved chat answer',:body,:ids,:fingerprint,'saved-answer-v1',cast(:excerpts as jsonb),cast(:notes as jsonb)) returning id"""),
        {
            "p": id,
            "n": ordinal,
            "body": body_text,
            "ids": ids,
            "fingerprint": hashlib.sha256(json.dumps(excerpts).encode()).hexdigest(),
            "excerpts": json.dumps(excerpts),
            "notes": json.dumps(notes_data, default=str) if notes_data is not None else None,
        },
    )
    db.execute(
        text(
            "update pack_sections set model_version=:m,generation_settings=cast(:opts as jsonb) where id=:s"
        ),
        {"s": sid, "m": "saved-chat-answer", "opts": json.dumps(pack.settings)},
    )
    db.execute(
        text(
            "insert into section_deps select :s,unnest(cast(:hashes as text[])) on conflict do nothing"
        ),
        {
            "s": sid,
            "hashes": [
                hashlib.sha256(snapshot[str(i)]["text"].encode()).hexdigest()
                for i in ids
            ],
        },
    )
    db.commit()
    return {"ok": True}


@router.get("/{id}/download/{format}")
def download(id: UUID, format: str, user=Depends(current_user), db=Depends(get_db)):
    pack = owned(db, user.id, id)
    if pack.status != "ready":
        raise HTTPException(409, "Pack is not ready")
    sections = (
        db.execute(
            text(
                "select * from revision_sections where pack_id=:p order by kind,ordinal"
            ),
            {"p": id},
        )
        .mappings()
        .all()
    )
    cards = (
        db.execute(
            text(
                "select * from flashcards where pack_id=:p and owner_id=:o order by id"
            ),
            {"p": id, "o": user.id},
        )
        .mappings()
        .all()
    )
    questions = []
    for q in db.execute(
        text("""select q.prompt,q.kind,q.options,q.answer_key,q.excerpts from questions q
        join quizzes z on z.id=q.quiz_id and z.owner_id=q.owner_id where z.pack_id=:p and z.owner_id=:o order by z.created_at,q.id"""),
        {"p": id, "o": user.id},
    ).mappings():
        answer = q.answer_key["answer"]
        if q.kind == "mcq":
            answer = q.options[int(answer)]
        questions.append(dict(q) | {"display_answer": answer})
    if format == "html":
        import base64

        diagrams = [
            {
                "title": d.title,
                "outline": d.outline,
                "svg_base64": base64.b64encode(d.svg.encode()).decode(),
            }
            for d in db.execute(
                text(
                    "select title,outline,svg from diagrams where pack_id=:p and owner_id=:o order by created_at"
                ),
                {"p": id, "o": user.id},
            ).mappings()
        ]
        content, media = (
            html_export(pack, sections, cards, questions, diagrams),
            "text/html",
        )
    elif format == "md":
        content, media = (
            markdown_export(pack, sections, cards, questions),
            "text/markdown",
        )
    else:
        raise HTTPException(404, "Format unavailable")
    data = content.encode()
    name = f"revision-{pack.root_id or id}-r{pack.revision_no}-{hashlib.sha256(data).hexdigest()}.{format}"
    folder = Path(settings.file_root) / str(user.id) / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if not path.exists():
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(data)
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp.name)
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Location": f"/api/packs/{id}/exports/{name}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class Approval(BaseModel):
    token: str = Field(min_length=64, max_length=64)


@router.get("/{id}/updates")
def changes(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    pack = owned(db, user.id, id)
    root = owned(db, user.id, pack.root_id or id)
    if root.current_revision_id != id or pack.status != "ready":
        raise HTTPException(409, "Select the currently published revision")
    return review(db, pack)[1]


@router.post("/{id}/updates", status_code=202)
def approve(id: UUID, body: Approval, user=Depends(current_user), db=Depends(get_db)):
    pack = owned(db, user.id, id)
    root = pack.root_id or id
    current = db.scalar(
        text(
            "select current_revision_id from packs where id=:r and owner_id=:o for update"
        ),
        {"r": root, "o": user.id},
    )
    if current != id:
        raise HTTPException(409, "Revision changed. Review the latest pack.")
    units, plan = review(db, pack)
    if not plan["available"] or plan["token"] != body.token:
        raise HTTPException(409, "Sources changed. Review the update again.")
    existing = db.execute(
        text(
            "select id,job_key,status from packs where parent_id=:p and status<>'failed'"
        ),
        {"p": id},
    ).first()
    if existing and existing.job_key != body.token:
        raise HTTPException(409, "Another update is already building")
    params = {
        "p": id,
        "r": root,
        "key": body.token,
        "m": model_version(),
        "s": json.dumps(units),
    }
    new = db.scalar(
        text("""insert into packs(owner_id,parent_id,root_id,revision_no,conversation_id,collection_id,title,job_key,status,settings,source_snapshot,model_version)
        select owner_id,id,:r,revision_no+1,conversation_id,collection_id,title,:key,'queued',settings,cast(:s as jsonb),:m from packs where id=:p
        on conflict(job_key) do update set status=case when packs.status='failed' then 'queued' else packs.status end returning id"""),
        params,
    )
    db.commit()
    queue(user.id, new)
    return {"id": new}


@router.get("/{id}/exports/{name}")
def archived_export(
    id: UUID, name: str, user=Depends(current_user), db=Depends(get_db)
):
    import re
    from fastapi.responses import FileResponse

    pack = owned(db, user.id, id)
    if not re.fullmatch(
        rf"revision-{pack.root_id or id}-r{pack.revision_no}-[0-9a-f]{{64}}\.(html|md)",
        name,
    ):
        raise HTTPException(404, "Export unavailable")
    path = Path(settings.file_root) / str(user.id) / "exports" / name
    if not path.is_file():
        raise HTTPException(404, "Export unavailable")
    return FileResponse(path, filename=name)
