import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from app.db import Session
from app.pack_export import html_export
from app.pack_schemas import Definition, Flashcard
from app.providers.llm import FakeLLM, GenerationError, generate_validated
from test_library import account, upload, ready
from worker.packs import build


def test_validation_and_escaping():
    with pytest.raises(ValidationError):
        Flashcard(question="What is it?", answer="A thing", chunk_ids=[])
    with pytest.raises(ValidationError):
        Definition(term="Thing", meaning="A thing", chunk_ids=[])
    with pytest.raises(GenerationError):
        generate_validated(FakeLLM(), Definition, "", "")
    output = html_export(
        {"title": "Title"},
        [{"title": "Topic", "body": "<script>alert(1)</script>", "excerpts": []}],
        [],
    )
    assert "&lt;script&gt;" in output and "<script>alert(1)</script>" not in output
    assert "http://" not in output and "https://" not in output


def test_pack_generation():
    client, owner = account()
    other, _ = account()
    doc = upload(
        client,
        "study.txt",
        b"A cell is the basic unit of life. Cells contain genetic material.",
    ).json()["document_id"]
    ready(client, doc)
    conversation = client.post("/conversations", json={"document_ids": [doc]}).json()[
        "id"
    ]
    request = {"conversation_id": conversation, "settings": {}}
    with patch("app.routers.packs.queue"):
        first = client.post("/packs", json=request)
        second = client.post("/packs", json=request)
        changed = client.post("/packs", json=request | {"settings": {"depth": "short"}})
    assert first.status_code == second.status_code == 202
    pack = first.json()["id"]
    assert second.json()["id"] == pack and changed.json()["id"] != pack
    assert other.get("/packs/" + pack).status_code == 404
    build(owner, pack)
    detail = client.get("/packs/" + pack).json()
    assert detail["status"] == "ready" and detail["cards"]
    assert {
        "chapter_summary",
        "overview_short",
        "overview_detailed",
        "priorities",
        "paths",
    } <= {s["kind"] for s in detail["sections"]}
    assert len([s for s in detail["sections"] if s["kind"] == "paths"]) == 3
    assert all(s["chunk_ids"] and s["excerpts"] for s in detail["sections"])
    for fmt in ("html", "md"):
        assert client.get("/packs/" + pack + "/download/" + fmt).status_code == 200
        assert other.get("/packs/" + pack + "/download/" + fmt).status_code == 404
    card = detail["cards"][0]["id"]
    assert (
        other.post(f"/packs/{pack}/cards/{card}", json={"state": "saved"}).status_code
        == 404
    )
    assert (
        client.post(
            f"/packs/{pack}/cards/{card}", json={"state": "difficult"}
        ).status_code
        == 200
    )
    with Session() as db:
        db.execute(
            text(
                "insert into messages(owner_id,conversation_id,role,content) values(:o,:c,'user','new question')"
            ),
            {"o": owner, "c": conversation},
        )
        db.commit()
    with patch("app.routers.packs.queue"):
        newer = client.post("/packs", json=request).json()["id"]
    assert newer != pack and client.get("/packs/" + pack).json()["status"] == "ready"
