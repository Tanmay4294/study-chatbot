from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from app.research import classify_coverage, diff_versions, references, validate_actions
from app.routers.research import Comparison
from test_library import account, upload, ready


def test_research_helpers():
    old = [
        {"id": "a", "section": "Intro", "text": "The method produced a strong result."},
        {"id": "b", "section": "Old", "text": "A completely removed passage."},
    ]
    new = [
        {"id": "c", "section": "Intro", "text": "The method produced a weak result."},
        {"id": "d", "section": "New", "text": "A newly added chapter about plants."},
    ]
    diff = diff_versions(old, new)
    assert [x["old"]["id"] for x in diff["changed"]] == ["a"]
    assert [x["id"] for x in diff["removed"]] == ["b"] and [
        x["id"] for x in diff["added"]
    ] == ["d"]
    assert classify_coverage([0.8, 0.7]) == "full"
    assert classify_coverage([0.7, 0.2]) == "partial"
    assert classify_coverage([0.2]) == "missing"
    assert references({"title": "A", "authors": [], "year": None})["missing"] == [
        "authors",
        "year",
    ]
    items = [
        {
            "text": "Do it",
            "date_text": "unknown-date",
            "chunk_id": "a",
            "quote": "source quote",
        },
        {"text": "Fake", "chunk_id": "a", "quote": "invented"},
    ]
    result = validate_actions(items, {"a": "A real source quote here."})
    assert len(result) == 1 and result[0]["needs_review"]


def test_owner_research_and_frequency():
    client, _ = account()
    other, _ = account()
    collection = client.post("/collections", json={"name": "Exam"}).json()["id"]
    topic = client.post(
        "/research/collections/" + collection + "/topics", json={"name": "osmosis"}
    ).json()["id"]
    docs = []
    for year, text in [
        (2024, b"1. What is osmosis?\n2. Explain osmosis?"),
        (2025, b"1. What is osmosis?"),
    ]:
        doc = upload(client, str(year) + ".txt", text).json()["document_id"]
        ready(client, doc)
        docs.append(doc)
        paper = client.post(
            "/research/collections/" + collection + "/papers",
            json={"document_id": doc, "year": year},
        ).json()["id"]
        response = client.post("/research/papers/" + paper + "/extract", json={})
        assert response.status_code == 200, response.text
    freq = client.get("/research/collections/" + collection + "/frequency").json()[0]
    assert freq["papers"] == 2 and freq["questions"] == 3
    assert client.delete("/documents/" + docs[1]).status_code == 204
    remaining = client.get("/research/collections/" + collection + "/frequency").json()[
        0
    ]
    assert (
        remaining["papers"] == 1
        and remaining["questions"] == 2
        and remaining["total_papers"] == 1
    )
    assert (
        other.get("/research/collections/" + collection + "/frequency").status_code
        == 404
    )
    meta = client.get("/research/documents/" + docs[0] + "/metadata").json()
    assert (
        meta["references"]["needs_review"]
        and "authors" in meta["references"]["missing"]
    )
    assert other.get("/research/documents/" + docs[0] + "/metadata").status_code == 404
    note = client.post(
        "/research/notes",
        json={"target_type": "document", "target_id": docs[0], "body": "Check this"},
    ).json()
    assert other.delete("/research/notes/" + note["id"]).status_code == 404
    assert client.get("/research/notes").json()[0]["body"] == "Check this"
    item = client.post(
        "/research/collections/" + collection + "/syllabus", json={"topic": "osmosis"}
    ).json()["id"]
    assert (
        client.put(
            "/research/syllabus/" + item + "/override", json={"status": "partial"}
        ).status_code
        == 200
    )
    assert (
        client.get("/research/collections/" + collection + "/syllabus").json()[0][
            "effective_status"
        ]
        == "partial"
    )


def test_action_extraction_requires_real_quote():
    client, _ = account()
    from app.db import Session
    from sqlalchemy import text

    doc = upload(client, "task.txt", b"The report deadline is 2027-03-04.").json()[
        "document_id"
    ]
    ready(client, doc)
    with Session() as db:
        chunk = str(
            db.scalar(text("select id from chunks where document_id=:d"), {"d": doc})
        )
    result = client.post("/research/chunks/" + chunk + "/extract-actions", json={})
    assert (
        result.status_code == 200
        and result.json()["items"][0]["due_date"] == "2027-03-04"
    )
    item = result.json()["items"][0]
    assert (
        client.post("/research/actions", json=item | {"quote": "invented"}).status_code
        == 422
    )
    assert client.post("/research/actions", json=item).status_code == 201


def test_version_upload_diff_and_comparison():
    client, _ = account()
    other, _ = account()
    doc = upload(
        client, "paper.txt", b"The method produced a strong result for the experiment."
    ).json()["document_id"]
    old = ready(client, doc)["version_id"]
    new = client.post(
        "/research/documents/" + doc + "/versions",
        files={
            "file": (
                "paper.txt",
                b"The method produced a weak result for the experiment.",
                "text/plain",
            )
        },
    )
    assert new.status_code == 202, new.text
    new_id = new.json()["version_id"]
    ready(client, doc)
    result = client.post(
        "/research/documents/" + doc + "/diff", json={"old": old, "new": new_id}
    )
    assert result.status_code == 200 and result.json()["changed"]
    historical = result.json()["changed"][0]["old"]["id"]
    assert client.get("/research/chunks/" + historical).status_code == 200
    assert other.get("/research/chunks/" + historical).status_code == 404
    assert (
        other.post(
            "/research/documents/" + doc + "/diff", json={"old": old, "new": new_id}
        ).status_code
        == 404
    )
    assert (
        b"strong"
        in client.get(f"/research/documents/{doc}/versions/{old}/file").content
    )
    second = upload(
        client, "second.txt", b"The method produced a strong result for the experiment."
    ).json()["document_id"]
    ready(client, second)
    from uuid import UUID

    ids = [UUID(doc), UUID(second)]
    from app.db import Session
    from sqlalchemy import text

    with Session() as db:
        chunks = [
            db.scalar(
                text(
                    "select c.id from chunks c join documents d on d.current_version_id=c.version_id where d.id=:id"
                ),
                {"id": document},
            )
            for document in ids
        ]
    dimensions = ["methods", "assumptions", "results", "limitations"]

    def fake_retrieve(db, owner, documents, question, *args, **kwargs):
        index = ids.index(documents[0])
        return [{"id": chunks[index], "text": "Evidence"}]

    rows = [
        {
            "dimension": d,
            "relation": "different_conditions",
            "explanation": "Samples differed",
            "cells": [
                {"document_id": ids[i], "finding": "Result", "chunk_ids": [chunks[i]]}
                for i in range(2)
            ],
        }
        for d in dimensions
    ]
    with (
        patch("app.routers.research.settings.llm_provider", "openai"),
        patch("app.routers.research.retrieve", side_effect=fake_retrieve),
        patch(
            "app.routers.research.structured",
            return_value=Comparison.model_validate({"rows": rows}),
        ),
    ):
        response = client.post(
            "/research/compare", json={"document_ids": [doc, second]}
        )
        assert response.status_code == 200, response.text
        assert response.json()["rows"][0]["relation"] == "different_conditions"
        for cell in response.json()["rows"][0]["cells"]:
            source = client.get("/chunks/" + cell["chunk_ids"][0]).json()
            assert source["document_id"] == cell["document_id"]
        rows[0]["cells"][0]["chunk_ids"] = [chunks[1]]
        with patch(
            "app.routers.research.structured",
            return_value=Comparison.model_validate({"rows": rows}),
        ):
            assert (
                client.post(
                    "/research/compare", json={"document_ids": [doc, second]}
                ).status_code
                == 502
            )

    assert other.get("/research/comparisons").json() == []
    assert client.get("/research/comparisons").json()[0]["out_of_date"] is False
    assert client.delete("/documents/" + second).status_code == 204
    assert client.get("/research/comparisons").json()[0]["out_of_date"] is True
