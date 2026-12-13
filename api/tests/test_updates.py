import io
import subprocess
import sys
from unittest.mock import patch
import pytest
from docx import Document
from sqlalchemy import text
from app.db import Session
from app.settings import settings
from app.updates import rebuild_sections
from worker.packs import build
from test_library import account, upload, ready


def booklet(chapters):
    doc = Document()
    for title, body in chapters:
        doc.add_heading(title, 1)
        doc.add_paragraph(body)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def test_stale_and_quota(monkeypatch):
    assert rebuild_sections(
        {"a": {"x"}, "b": {"y"}}, {"x"}, {"a": ["overview"], "overview": ["path"]}
    ) == {"a", "overview", "path"}
    client, owner = account()
    monkeypatch.setattr(settings, "daily_uploads", 1)
    assert upload(client, "one.txt", b"First upload").status_code == 202
    assert upload(client, "two.txt", b"Another upload").status_code == 429
    assert len(client.get("/documents").json()) == 1


def test_update_approval_recovery_and_archive():
    client, owner = account()
    other, _ = account()
    chapters = [
        ("North", "Measure north every week."),
        ("South", "Measure south every day."),
        ("Retired", "The old log is blue."),
    ]
    doc = upload(client, "Study.docx", booklet(chapters)).json()["document_id"]
    ready(client, doc)
    chat = client.post("/conversations", json={"document_ids": [doc]}).json()["id"]
    with patch("app.routers.packs.queue"):
        pack = client.post("/packs", json={"conversation_id": chat}).json()["id"]
    build(owner, pack)
    api = "/packs/" + pack
    old = client.get(api + "/download/html")
    archive = old.headers["content-location"].removeprefix("/api")
    sections = client.get(api).json()["sections"]
    north = next(
        s["id"]
        for s in sections
        if s["kind"] == "chapter_summary" and "North" in s["title"]
    )
    data = booklet(
        [
            chapters[0],
            ("South", "Measure south every month."),
            ("Equipment", "The instrument is a gauge."),
        ]
    )
    version = client.post(
        "/research/documents/" + doc + "/versions",
        files={
            "file": (
                "Study.docx",
                data,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert version.status_code == 202
    ready(client, doc)
    plan = client.get(api + "/updates").json()
    assert {c["status"] for c in plan["changes"]} == {
        "changed",
        "removed",
        "new, needs generation",
    }
    assert "Short overview" in plan["rebuild"] and any(
        "North" in t for t in plan["reuse"]
    )
    assert other.get(api + "/updates").status_code == 404
    with patch("app.routers.packs.queue"):
        child = client.post(api + "/updates", json={"token": plan["token"]}).json()[
            "id"
        ]
    with (
        patch("worker.packs.generate_unit", side_effect=ValueError("forced")),
        pytest.raises(ValueError),
    ):
        build(owner, child)
    with Session() as db:
        assert (
            str(
                db.scalar(
                    text("select current_revision_id from packs where id=:p"),
                    {"p": pack},
                )
            )
            == pack
        )
    assert client.get(api + "/download/html").content == old.content
    with patch("app.routers.packs.queue"):
        assert client.post("/packs/" + child + "/retry").is_success
    # Abrupt process exit releases the advisory lock and leaves committed chapter checkpoints.
    code = """import os,sys
from worker import packs
original=packs.generate_unit
def interrupted(title,units):
    if 'Equipment' in title: os._exit(77)
    return original(title,units)
packs.generate_unit=interrupted
packs.build(sys.argv[1],sys.argv[2])
"""
    assert (
        subprocess.run(
            [sys.executable, "-c", code, str(owner), child], timeout=60
        ).returncode
        == 77
    )
    with patch(
        "worker.packs.generate_unit",
        wraps=__import__("worker.packs", fromlist=["generate_unit"]).generate_unit,
    ) as gen:
        build(owner, child)
        assert [call.args[0] for call in gen.call_args_list] == ["Study — Equipment"]
    current = client.get("/packs/" + child).json()
    assert current["status"] == "ready"
    assert north in {s["id"] for s in current["sections"]}
    assert "every month" in next(
        s["body"] for s in current["sections"] if s["kind"] == "overview_detailed"
    )
    assert (
        client.get(archive).content == old.content
        and other.get(archive).status_code == 404
    )
    with Session() as db:
        assert (
            str(
                db.scalar(
                    text("select current_revision_id from packs where id=:p"),
                    {"p": pack},
                )
            )
            == child
        )


def test_llm_quota_before_provider(monkeypatch):
    from app.ops import actor, llm_post
    from fastapi import HTTPException

    _, owner = account()
    ctx = actor.set(owner)
    try:
        monkeypatch.setattr(settings, "daily_llm_token_budget", 10)
        with (
            patch("app.ops.httpx.post") as remote,
            pytest.raises(HTTPException) as error,
        ):
            llm_post(
                "unused", json={"messages": [{"role": "user", "content": "hello"}]}
            )
        assert error.value.status_code == 429 and not remote.called
    finally:
        actor.reset(ctx)
