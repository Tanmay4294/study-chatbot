import json
import logging
import os
import wave
from pathlib import Path
from uuid import uuid4

from kombu.exceptions import OperationalError
from sqlalchemy import text

from app.audio import audio_key, directory
from app.db import Session, engine
from app.providers.speech import RATE, SpeechError, synthesizer, wav
from app.settings import settings
from worker.app import app


class BudgetExceeded(ValueError):
    pass


def check_budget(db, owner, turns, model):
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:owner,8))"),
        {"owner": str(owner)},
    )
    required = {
        audio_key(owner, t["text"], t["speaker"], model): len(t["text"]) for t in turns
    }
    cached = db.scalars(
        text("select key from audio_segments where owner_id=:owner and key=any(:keys)"),
        {"owner": owner, "keys": list(required)},
    ).all()
    for key in cached:
        if (directory(owner) / (key + ".wav")).is_file():
            required.pop(key)
    used = db.scalar(
        text(
            "select coalesce(sum(chars),0) from audio_segments where owner_id=:owner and day=(now() at time zone 'UTC')::date"
        ),
        {"owner": owner},
    )
    if used + sum(required.values()) > settings.daily_tts_chars:
        raise BudgetExceeded(
            "Daily audio character budget reached. Try again after midnight UTC."
        )
    return required


def atomic_write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def segment(db, owner, turn, provider):
    required = check_budget(db, owner, [turn], provider.model)
    key = audio_key(owner, turn["text"], turn["speaker"], provider.model)
    path = directory(owner) / (key + ".wav")
    if key in required:
        data = provider.synthesize(turn["text"], turn["speaker"])
        atomic_write(path, data)
        db.execute(
            text("""insert into audio_segments(key,owner_id,chars,day)
            values(:key,:o,:chars,(now() at time zone 'UTC')::date)
            on conflict(key) do update set day=excluded.day,chars=excluded.chars"""),
            {"key": key, "o": owner, "chars": len(turn["text"])},
        )
    with wave.open(str(path), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (
            1,
            2,
            RATE,
        ):
            raise SpeechError("Unexpected audio format")
        return stream.readframes(stream.getnframes())


@app.task(acks_late=True)
def render(job_id):
    args = {"id": str(job_id)}
    with engine.begin() as lock, Session() as db:
        if not lock.scalar(
            text("select pg_try_advisory_xact_lock(hashtextextended(:id,9))"), args
        ):
            return
        job = (
            db.execute(
                text("""update audio_jobs set status='running',error=null
            where id=:id and status in ('queued','running') returning *"""),
                args,
            )
            .mappings()
            .first()
        )
        db.commit()
        if not job:
            return
        try:
            provider = synthesizer()
            check_budget(db, job.owner_id, job.script, provider.model)
            db.commit()
            frames = bytearray()
            ends = []
            for turn in job.script:
                if (
                    db.scalar(text("select status from audio_jobs where id=:id"), args)
                    != "running"
                ):
                    return
                pcm = segment(db, job.owner_id, turn, provider)
                db.commit()
                if len(frames) + len(pcm) > settings.audio_max_seconds * RATE * 2:
                    raise SpeechError("Audio duration limit exceeded")
                frames.extend(pcm)
                ends.append(len(frames) / (RATE * 2))
                db.execute(
                    text(
                        "update audio_jobs set segments_done=:n where id=:id and status='running'"
                    ),
                    args | {"n": len(ends)},
                )
                db.commit()
            published = db.execute(
                text("""update audio_jobs set status='ready',ends=cast(:ends as jsonb)
                where id=:id and status='running'"""),
                args | {"ends": json.dumps(ends)},
            )
            if published.rowcount:
                atomic_write(
                    directory(job.owner_id) / (str(job.id) + ".wav"), wav(frames)
                )
            db.commit()
        except Exception as exc:
            db.rollback()
            logging.exception("Audio rendering failed for %s", job_id)
            message = (
                str(exc)
                if isinstance(exc, (SpeechError, BudgetExceeded))
                else "Audio generation failed. Retry to resume from saved segments."
            )
            db.execute(
                text(
                    "update audio_jobs set status='failed',error=:e where id=:id and status='running'"
                ),
                args | {"e": message},
            )
            db.commit()


def enqueue(job_id):
    try:
        render.apply_async(args=[str(job_id)], retry=False)
    except OperationalError:
        pass


@app.task
def reconcile():
    with Session() as db:
        for job_id in db.scalars(
            text("select id from audio_jobs where status in ('queued','running')")
        ):
            enqueue(job_id)
