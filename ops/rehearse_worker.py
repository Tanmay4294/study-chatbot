"""Disposable CI only. The workflow restarts the worker while an update is rendering."""

import io
import time
from pathlib import Path
from uuid import uuid4
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.db import engine
from app.main import app


def wait(probe):
    for _ in range(180):
        value = probe()
        if value:
            return value
        time.sleep(1)
    raise RuntimeError("Timed out waiting for worker rehearsal")


def document(chapters):
    doc = Document()
    for title, body in chapters:
        doc.add_heading(title, 1)
        doc.add_paragraph(body)
    stream = io.BytesIO()
    doc.save(stream)
    return (
        "recovery.docx",
        stream.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


with TestClient(app, base_url="https://localhost") as client:
    client.get("/auth/csrf")
    registered = client.post(
        "/auth/register",
        headers={"X-CSRF-Token": client.cookies["csrf"]},
        json={
            "email": f"{uuid4().hex}@example.org",
            "password": "disposable test password",
        },
    )
    registered.raise_for_status()
    client.headers["X-CSRF-Token"] = client.cookies["csrf"]
    original = [
        ("Stable", "Keep this evidence."),
        ("Revised", "Originally measured weekly."),
    ]
    doc = client.post("/documents", files={"file": document(original)}).json()[
        "document_id"
    ]
    wait(lambda: client.get("/documents/" + doc).json()["status"] == "ready")
    convo = client.post("/conversations", json={"document_ids": [doc]}).json()["id"]
    root = client.post("/packs", json={"conversation_id": convo}).json()["id"]
    wait(lambda: client.get("/packs/" + root).json()["status"] == "ready")
    revised = [
        original[0],
        ("Revised", "Now measured monthly."),
        ("Added", "Restart rehearsal checkpoint."),
    ]
    resp = client.post(
        f"/research/documents/{doc}/versions", files={"file": document(revised)}
    )
    resp.raise_for_status()
    wait(lambda: client.get("/documents/" + doc).json()["status"] == "ready")
    plan = client.get("/packs/" + root + "/updates").json()
    with engine.connect() as guard:
        guard.execute(text("select pg_advisory_lock(19091701)"))
        guard.execute(
            text("""create function rehearse_pause() returns trigger language plpgsql as $$
            begin if new.result->>'summary' like '%Restart rehearsal checkpoint%' then perform pg_advisory_xact_lock(19091701); end if; return new; end $$""")
        )
        guard.execute(
            text(
                "create trigger rehearse_checkpoint before insert on chapter_outputs for each row execute function rehearse_pause()"
            )
        )
        guard.commit()
        try:
            child = client.post(
                "/packs/" + root + "/updates", json={"token": plan["token"]}
            ).json()["id"]
            wait(
                lambda: guard.scalar(
                    text(
                        "select exists(select from pg_locks where locktype='advisory' and objid=19091701 and not granted)"
                    )
                )
            )
            assert (
                guard.scalar(
                    text("select count(*) from chapter_outputs where pack_id=:id"),
                    {"id": child},
                )
                >= 2
            )
            assert guard.scalar(
                text("select current_revision_id=id from packs where id=:id"),
                {"id": root},
            )
            Path("/tmp/rehearsal-blocked").touch()
            wait(lambda: Path("/tmp/rehearsal-restarted").exists())
        finally:
            guard.execute(text("select pg_advisory_unlock(19091701)"))
            guard.execute(text("drop function rehearse_pause() cascade"))
            guard.commit()
    wait(lambda: client.get("/packs/" + child).json()["status"] == "ready")
    with engine.connect() as db:
        assert (
            str(
                db.scalar(
                    text("select current_revision_id from packs where id=:id"),
                    {"id": root},
                )
            )
            == child
        )
    print(
        "Published the approved revision after the worker container was killed and restarted."
    )
