import io
import time
from uuid import uuid4

import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import Session
from app.ingestion import chunks, encoding
from app.main import app
from app.routers import library
from worker import ingest


def account():
    c = TestClient(app)
    c.get("/auth/csrf")
    result = c.post(
        "/auth/register",
        headers={"X-CSRF-Token": c.cookies["csrf"]},
        json={
            "email": f"{uuid4().hex}@example.org",
            "password": "private library password",
        },
    )
    c.headers["X-CSRF-Token"] = c.cookies["csrf"]
    return c, result.json()["id"]


def upload(c, filename, data):
    return c.post(
        "/documents",
        files={"file": (filename, data, library.types["." + filename.split(".")[-1]])},
    )


def ready(c, id):
    for _ in range(180):
        row = c.get("/documents/" + id).json()
        assert row["status"] != "failed", row
        if row["status"] == "needs_review":
            assert (
                c.post(
                    "/documents/" + id + "/ocr/confirm", json={"skip": True}
                ).status_code
                == 202
            )
        if row["status"] == "ready":
            return row
        time.sleep(0.5)
    pytest.fail("Ingestion timed out")


def test_library():
    c, owner = account()
    other, _ = account()
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text(
            (72, 72), "This page has enough text for the PDF extraction test."
        )
        pdf.new_page()
        pdf_bytes = pdf.tobytes()
    word = Document()
    word.add_heading("Cells", 1)
    word.add_paragraph("Notes on cell division.")
    word.add_table(1, 1).cell(0, 0).text = "Table contents"
    stream = io.BytesIO()
    word.save(stream)
    ids = []
    for filename, data, loc in [
        ("Biology.pdf", pdf_bytes, "bboxes"),
        ("Cells.docx", stream.getvalue(), "units"),
        ("Anatomy.txt", b"First line\nSecond line", "lines"),
    ]:
        r = upload(c, filename, data)
        assert r.status_code == 202, r.text
        id = r.json()["document_id"]
        ids.append(id)
        row = ready(c, id)
        path = "/documents/" + id
        preview = c.get(path + "/preview").json()
        assert preview[0]["locator"][loc]
        if loc == "bboxes":
            assert row["ocr_pages"] == [2]
        if loc == "units":
            assert (
                preview[0]["section"] == "Cells"
                and "Table contents" in preview[0]["text"]
            )
        assert c.get(path + "/file").content == data
        for suffix in ("", "/file", "/preview"):
            assert other.get(path + suffix).status_code == 404
        assert other.delete(path).status_code == 404
        with Session() as db:
            query = text("select id from chunks where version_id=:v order by ordinal")
            before = db.scalars(query, {"v": row["version_id"]}).all()
            ingest.run(owner, row["version_id"])
            assert (
                before and before == db.scalars(query, {"v": row["version_id"]}).all()
            )
    assert [r["id"] for r in c.get("/documents?sort=title&order=asc").json()] == [
        ids[2],
        ids[0],
        ids[1],
    ]
    assert [r["id"] for r in c.get("/documents?sort=date&order=asc").json()] == ids
    paged = c.get("/documents?sort=date&order=asc&limit=2&offset=1").json()
    assert [r["id"] for r in paged] == ids[1:3]
    assert c.get("/documents?limit=0").status_code == 422
    assignment = {}
    for kind, field in [
        ("folders", "folder_id"),
        ("tags", "tags"),
        ("collections", "collections"),
    ]:
        group = c.post("/" + kind, json={"name": "Reading"}).json()["id"]
        route = f"/{kind}/{group}"
        assert other.get(route).status_code == 404
        assert other.put(route, json={"name": "Edited"}).status_code == 404
        assert other.delete(route).status_code == 404
        assert other.get("/" + kind).json() == []
        assignment[field] = group if kind == "folders" else [group]
    path = "/documents/" + ids[0]
    assert c.patch(path, json=assignment).is_success
    filters = dict(
        folder_id=assignment["folder_id"],
        tag=assignment["tags"][0],
        collection_id=assignment["collections"][0],
        status="ready",
    )
    assert [r["id"] for r in c.get("/documents", params=filters).json()] == ids[:1]
    new = c.post("/collections", json={"name": "Revision"}).json()["id"]
    assert c.patch(path, json={"collections": [new]}).is_success
    assert c.get("/documents", params=filters).json() == []
    assert c.delete(path).status_code == 204
    assert c.get(path).status_code == c.get(path + "/file").status_code == 404
    assert c.get("/documents?q=Biology").json() == []
    assert upload(c, "fake.pdf", b"plain text").status_code == 415
    assert upload(c, "large.txt", b"x" * (25 * 1024**2 + 1)).status_code == 413


def test_failure_retry_reconcile(monkeypatch):
    c, owner = account()
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        upload_result = upload(c, "Retry.txt", b"Reading notes").json()
    id = upload_result["document_id"]
    version = upload_result["version_id"]
    with monkeypatch.context() as patch:

        def fail():
            raise RuntimeError("Simulated embedding failure")

        patch.setattr(ingest, "embedder", fail)
        with pytest.raises(RuntimeError):
            ingest.run(owner, version)
    assert c.get("/documents/" + id).json()["status"] == "failed"
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        assert c.post(f"/documents/{id}/retry").status_code == 202
    with Session() as db:
        db.execute(
            text(
                "update document_versions set updated_at=now()-interval '3 minutes' where id=:v"
            ),
            {"v": version},
        )
        db.commit()
    ingest.reconcile()
    assert ready(c, id)["current_version_id"] == version
    assert len(c.get("/documents/" + id + "/preview").json()) == 1


def test_chunk_boundaries():
    rows = list(chunks([{"page": n, "text": " sample" * 900} for n in (1, 2)]))
    for row in rows:
        assert len(encoding().encode_ordinary(row["text"])) <= 400
    assert [r["locator"]["page"] for r in rows] == [1, 1, 1, 2, 2, 2]
    assert sum(len(encoding().encode_ordinary(r["text"])) for r in rows) > 1802


def test_b2_partial_ocr_gate(monkeypatch):
    c, owner = account()
    with pymupdf.open() as pdf:
        for i in range(3):
            pdf.new_page().insert_text(
                (72, 72),
                f"Page {i + 1} has plenty of searchable study text about algorithms.",
            )
        pdf.new_page()  # 1 of 4 pages (25% <= 30%) has no text
        pdf_bytes = pdf.tobytes()
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        res = upload(c, "Mixed.pdf", pdf_bytes).json()
    ingest.run(owner, res["version_id"])
    doc = c.get("/documents/" + res["document_id"]).json()
    assert doc["status"] == "ready"
    assert doc["ocr_pages"] == [4]
    hits = c.post(
        "/search",
        json={
            "document_ids": [res["document_id"]],
            "question": "algorithms",
            "mode": "keyword",
        },
    ).json()
    assert len(hits) == 3


def test_b1_attempts_cap_and_150_page_scan(monkeypatch):
    c, owner = account()
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        res = upload(c, "Cap.txt", b"Attempt cap test").json()
    version = res["version_id"]
    with Session() as db:
        db.execute(
            text("update document_versions set attempts=3 where id=:v"),
            {"v": version},
        )
        db.commit()
    ingest.run(owner, version)
    doc = c.get("/documents/" + res["document_id"]).json()
    assert doc["status"] == "failed"
    assert "Failed three times" in doc["error"]

    # 150-page scanned PDF finishes cleanly with per-page heartbeat
    with pymupdf.open() as pdf:
        for _ in range(150):
            pdf.new_page()
        big_pdf = pdf.tobytes()
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        big = upload(c, "Scan150.pdf", big_pdf).json()

    class FastOCR:
        def words(self, _image):
            return []

    with monkeypatch.context() as patch:
        patch.setattr(ingest, "provider", lambda: FastOCR())
        ingest.run(owner, big["version_id"])
    assert c.get("/documents/" + big["document_id"]).json()["status"] == "needs_review"
    with monkeypatch.context() as patch:
        patch.setattr("app.routers.ocr.enqueue", lambda *_: None)
        assert (
            c.post(
                f"/documents/{big['document_id']}/ocr/confirm", json={"skip": True}
            ).status_code
            == 202
        )
    ingest.run(owner, big["version_id"])
    assert c.get("/documents/" + big["document_id"]).json()["status"] == "ready"


def test_b7_text_encodings(monkeypatch):
    c, owner = account()
    cp1252_bytes = "Café notes — section 1".encode("cp1252")
    with monkeypatch.context() as patch:
        patch.setattr(library, "enqueue", lambda *_: None)
        res = upload(c, "WindowsNotes.txt", cp1252_bytes)
    assert res.status_code == 202, res.text
    ingest.run(owner, res.json()["version_id"])
    preview = c.get(f"/documents/{res.json()['document_id']}/preview").json()
    assert "Café" in preview[0]["text"]

    bad = upload(c, "Binary.txt", b"\x00\x01\x02\x03")
    assert bad.status_code == 415
    assert "binary" in bad.json()["detail"].lower() or "encoding" in bad.json()["detail"].lower()
