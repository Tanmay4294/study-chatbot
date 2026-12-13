import json
from uuid import UUID
from typing import Literal
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.audio import Turn, directory, phrases, podcast
from app.db import get_db
from app.deps import current_user, csrf_guard
from app.providers.speech import SpeechError, transcriber, synthesizer
from app.settings import settings
from worker.audio import BudgetExceeded, check_budget, enqueue

router = APIRouter(prefix="/voice", dependencies=[Depends(csrf_guard)])


@router.post("/transcribe")
def transcribe(audio: UploadFile = File(...), user=Depends(current_user)):
    limit = 12 * 1024 * 1024
    data = audio.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "Recording exceeds 12 MB")
    if not data:
        raise HTTPException(422, "Recording is empty")
    try:
        return {"transcript": transcriber().transcribe(data)}
    except SpeechError as exc:
        raise HTTPException(422, str(exc)) from exc


def owned(db, owner, job_id):
    row = (
        db.execute(
            text("select * from audio_jobs where owner_id=:o and id=:id"),
            {"o": owner, "id": job_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Audio unavailable")
    return row


def budget(db, owner, turns):
    try:
        check_budget(db, owner, turns, synthesizer().model)
    except BudgetExceeded as exc:
        raise HTTPException(429, str(exc)) from exc


def create_job(db, owner, kind, title, turns):
    if not turns:
        raise HTTPException(422, "No spoken text available")
    if len(turns) > settings.audio_max_segments:
        raise HTTPException(422, "Script exceeds the audio segment limit")
    budget(db, owner, turns)
    job = db.scalar(
        text("""insert into audio_jobs(owner_id,kind,title,script,segments_total)
        values(:o,:k,:t,cast(:s as jsonb),:n) returning id"""),
        {"o": owner, "k": kind, "t": title, "s": json.dumps(turns), "n": len(turns)},
    )
    db.commit()
    enqueue(job)
    return owned(db, owner, job)


@router.post("/answers/{message_id}", status_code=202)
def read_answer(message_id: int, user=Depends(current_user), db=Depends(get_db)):
    content = db.scalar(
        text(
            "select content from messages where owner_id=:o and id=:id and role='assistant'"
        ),
        {"o": user.id, "id": message_id},
    )
    if not content:
        raise HTTPException(404, "Answer unavailable")
    return create_job(
        db,
        user.id,
        "answer",
        "Spoken reply",
        [{"speaker": "analyst", "text": p, "chunk_ids": []} for p in phrases(content)],
    )


class Generate(BaseModel):
    kind: Literal["summary", "podcast"]
    source_id: UUID


@router.post("/jobs", status_code=202)
def generate(body: Generate, user=Depends(current_user), db=Depends(get_db)):
    args = {"id": body.source_id, "o": user.id}
    if body.kind == "podcast":
        title = db.scalar(
            text(
                "select title from documents where id=:id and owner_id=:o and deleted_at is null"
            ),
            args,
        )
        if title is None:
            raise HTTPException(404, "Document unavailable")
        rows = db.execute(
            text("""select c.id,c.text from documents d join chunks c
            on c.version_id=d.current_version_id and c.owner_id=d.owner_id
            where d.id=:id and d.owner_id=:o order by c.ordinal limit :n"""),
            args | {"n": (settings.audio_max_segments - 2) // 2},
        ).all()
        if not rows:
            raise HTTPException(422, "No indexed passages available")
        try:
            turns = podcast(title, rows)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                502, "Podcast script could not be generated with valid citations"
            ) from exc
    else:
        title = db.scalar(
            text(
                "select title from packs where id=:id and owner_id=:o and status='ready'"
            ),
            args,
        )
        if title is None:
            raise HTTPException(404, "Ready revision pack unavailable")
        rows = db.execute(
            text("""select s.body,s.chunk_ids from revision_sections s
            where s.pack_id=:id and s.kind='chapter_summary' order by s.ordinal"""),
            args,
        ).all()
        turns = []
        for row in rows:
            valid = db.scalars(
                text("""select c.id from chunks c join documents d on d.id=c.document_id
                where c.owner_id=:o and d.deleted_at is null and c.version_id=d.current_version_id
                and c.id=any(:ids)"""),
                args | {"ids": row.chunk_ids},
            ).all()
            if not valid or set(valid) != set(row.chunk_ids):
                raise HTTPException(
                    422, "Chapter sources changed. Generate a fresh revision pack."
                )
            turns.extend(
                Turn(speaker="analyst", text=p, chunk_ids=valid).model_dump(mode="json")
                for p in phrases(row.body)
            )
    return create_job(db, user.id, body.kind, title, turns)


@router.get("/jobs")
def jobs(user=Depends(current_user), db=Depends(get_db)):
    return (
        db.execute(
            text(
                "select id,title,kind,status from audio_jobs where owner_id=:o and kind<>'answer' order by created_at desc"
            ),
            {"o": user.id},
        )
        .mappings()
        .all()
    )


@router.get("/jobs/{job_id}")
def detail(job_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return owned(db, user.id, job_id)


@router.post("/jobs/{job_id}/{action}")
def control(
    job_id: UUID,
    action: Literal["retry", "cancel"],
    user=Depends(current_user),
    db=Depends(get_db),
):
    job = owned(db, user.id, job_id)
    if action == "retry":
        budget(db, user.id, job.script)
    sql = (
        "update audio_jobs set status='cancelled' where status in ('queued','running')"
        if action == "cancel"
        else "update audio_jobs set status='queued',error=null,segments_done=0 where status in ('failed','cancelled')"
    )
    changed = db.execute(
        text(sql + " and owner_id=:o and id=:id"), {"o": user.id, "id": job_id}
    )
    if not changed.rowcount:
        raise HTTPException(409, "Audio job status has changed")
    db.commit()
    if action == "retry":
        enqueue(job_id)
    return owned(db, user.id, job_id)


@router.get("/jobs/{job_id}/audio.wav")
def playback(
    job_id: UUID, download: bool = False, user=Depends(current_user), db=Depends(get_db)
):
    job = owned(db, user.id, job_id)
    if job.status != "ready":
        raise HTTPException(409, "Audio is not ready")
    return FileResponse(
        directory(user.id) / (str(job_id) + ".wav"),
        media_type="audio/wav",
        filename=(job.kind + ".wav") if download else None,
        headers={"Cache-Control": "private, no-store"},
    )
