import io
from unittest.mock import patch
from uuid import UUID, uuid4

import pymupdf
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import text

from app.db import Session
from app.ocr import render_page
from app.providers.ocr import FakeOCR, TesseractOCR
from app.visual import (
    Edge,
    Graph,
    Node,
    normalize,
    supported_edges,
    text_outline,
    to_svg,
)
from test_library import account, upload, ready
from worker.ingest import run
from worker.packs import build


def test_real_tesseract():
    image = Image.new("RGB", (500, 120), "white")
    ImageDraw.Draw(image).text(
        (20, 20), "Study notes", font=ImageFont.load_default(size=50), fill="black"
    )
    assert (
        "study" in " ".join(w["text"] for w in TesseractOCR().words(image)).casefold()
    )


def test_ocr_coordinates(tmp_path):
    path = tmp_path / "page.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page(width=72, height=72)
        pdf.save(path)
    fake = FakeOCR([{"text": "word", "confidence": 0.4, "bbox": [25, 50, 100, 150]}])
    _, width, height, words = render_page(path, 1, fake)
    assert width == height == 250
    assert abs(words[0]["bbox"][0] - 7.2) < 0.01
    assert abs(words[0]["bbox"][1] - 14.4) < 0.01
    assert words[0]["confidence"] < 0.6


def test_corrected_ocr_becomes_searchable():
    client, owner = account()
    other, _ = account()
    image = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(image, "PNG")
    with patch("app.routers.library.enqueue"):
        response = client.post(
            "/documents", files={"file": ("notes.png", image.getvalue(), "image/png")}
        )
    assert response.status_code == 202, response.text
    doc = response.json()["document_id"]
    version = response.json()["version_id"]
    fake = FakeOCR([{"text": "watre", "confidence": 0.4, "bbox": [20, 20, 120, 50]}])
    with patch("worker.ingest.provider", return_value=fake):
        run(owner, version)
    assert client.get("/documents/" + doc).json()["status"] == "needs_review"
    review = client.get("/documents/" + doc + "/ocr").json()
    word = review["pages"][0]["words"][0]
    assert (
        word["uncertain"] and word["confidence"] < 0.6 and word["original"] == "watre"
    )
    assert other.get("/documents/" + doc + "/ocr").status_code == 404
    assert (
        client.post(
            "/search",
            json={"document_ids": [doc], "question": "water", "mode": "keyword"},
        ).json()
        == []
    )
    with patch("app.routers.ocr.enqueue"):
        response = client.post(
            "/documents/" + doc + "/ocr/confirm",
            json={"corrections": [{"id": word["id"], "text": "water"}]},
        )
    assert response.status_code == 202, response.text
    run(owner, version)
    assert client.get("/documents/" + doc).json()["status"] == "ready"
    hits = client.post(
        "/search", json={"document_ids": [doc], "question": "water", "mode": "keyword"}
    ).json()
    assert (
        len(hits) == 1
        and "water" in hits[0]["text"]
        and hits[0]["locator"]["bboxes"] == [[20, 20, 120, 50]]
    )
    assert client.get("/chunks/" + hits[0]["id"] + "/highlight").content.startswith(
        b"\x89PNG"
    )
    assert client.post("/documents/" + doc + "/ocr/confirm", json={}).status_code == 409


def test_pdf_ocr_corrected_highlight_uses_pdf_points():
    client, owner = account()
    with pymupdf.open() as pdf:
        pdf.new_page(width=72, height=72)
        data = pdf.tobytes()
    with patch("app.routers.library.enqueue"):
        result = upload(client, "scan.pdf", data).json()
    doc, version = result["document_id"], result["version_id"]
    fake = FakeOCR([{"text": "watre", "confidence": 0.4, "bbox": [25, 50, 100, 150]}])
    with patch("worker.ingest.provider", return_value=fake):
        run(owner, version)
    page = client.get("/documents/" + doc + "/ocr").json()["pages"][0]
    assert page["words"][0]["uncertain"]
    with patch("app.routers.ocr.enqueue"):
        assert (
            client.post(
                "/documents/" + doc + "/ocr/confirm",
                json={"corrections": [{"id": page["words"][0]["id"], "text": "water"}]},
            ).status_code
            == 202
        )
    run(owner, version)
    result = client.post(
        "/search", json={"document_ids": [doc], "question": "water", "mode": "keyword"}
    ).json()[0]
    assert abs(result["locator"]["bboxes"][0][0] - 7.2) < 0.01
    image = Image.open(
        io.BytesIO(client.get("/chunks/" + result["id"] + "/highlight").content)
    ).convert("RGB")
    assert image.getpixel((20, 30))[2] < image.getpixel((0, 0))[2]


def test_graph_validation_and_rendering():
    good = uuid4()
    bad = uuid4()
    graph = Graph(
        kind="mindmap",
        nodes=[Node(id="a", label="Alpha"), Node(id="b", label="Beta")],
        edges=[
            Edge(source="a", target="b", label="uses", chunk_id=good),
            Edge(source="a", target="a", chunk_id=good),
            Edge(source="a", target="missing", chunk_id=good),
            Edge(source="a", target="b", chunk_id=bad),
        ],
    )
    graph.edges = supported_edges(graph.nodes, graph.edges, {good})
    assert len(graph.edges) == 1
    assert "Alpha" in to_svg(graph) and "Beta" in to_svg(graph)
    assert "Alpha → Beta (uses)" in text_outline(graph)
    assert normalize("Databases!") == "database"
    unsafe = Graph(
        kind="flowchart",
        nodes=[
            Node(id="a", label="<script>alert(1)</script>"),
            Node(id="b", label="Beta"),
        ],
        edges=[Edge(source="a", target="b", chunk_id=good)],
    )
    svg = to_svg(unsafe)
    assert "<script>alert(1)</script>" not in svg and "&lt;script&gt;" in svg


def test_collection_graph_covers_all_chunks_and_is_idempotent():
    client, _ = account()
    text = (
        "Database index performance changes with selective queries and storage design. "
        * 600
    ).encode()
    doc = upload(client, "large.txt", text).json()["document_id"]
    ready(client, doc)
    collection = client.post("/collections", json={"name": "All passages"}).json()["id"]
    assert (
        client.put(
            "/collections/" + collection + "/documents", json={"document_ids": [doc]}
        ).status_code
        == 200
    )
    first = client.post(
        "/visual/collections/" + collection + "/extract", json={"document_ids": [doc]}
    )
    assert first.status_code == 200, first.text
    assert first.json()["passages_processed"] > 4
    second = client.post(
        "/visual/collections/" + collection + "/extract", json={"document_ids": [doc]}
    )
    assert second.status_code == 200 and second.json()["relationships_added"] == 0


def test_diagram_graph_merge_and_offline_export():
    client, owner = account()
    other, _ = account()
    docs = []
    for name, body in [
        ("Storage.txt", b"Indexes improve query performance."),
        ("Queries.txt", b"Queries use indexes to find records."),
    ]:
        doc = upload(client, name, body).json()["document_id"]
        ready(client, doc)
        docs.append(doc)
    collection = client.post("/collections", json={"name": "Database"}).json()["id"]
    assert (
        client.put(
            "/collections/" + collection + "/documents", json={"document_ids": docs}
        ).status_code
        == 200
    )
    with patch("app.routers.packs.queue"):
        pack = client.post("/packs", json={"collection_id": collection}).json()["id"]
    build(owner, pack)
    response = client.post(
        "/visual/diagrams",
        json={
            "collection_id": collection,
            "document_ids": docs,
            "kind": "mindmap",
            "title": "Database systems",
            "pack_id": pack,
        },
    )
    assert response.status_code == 201, response.text
    diagram = response.json()
    assert diagram["graph"]["edges"]
    assert other.get("/visual/diagrams/" + diagram["id"] + "/svg").status_code == 404
    assert "<svg" in client.get("/visual/diagrams/" + diagram["id"] + "/svg").text
    exported = client.get("/packs/" + pack + "/download/html").text
    assert "data:image/svg+xml;base64," in exported and "Database systems" in exported
    assert "http://" not in exported and "https://" not in exported
    graph = client.get("/visual/collections/" + collection + "/graph").json()
    assert len({e["document_id"] for e in graph["edges"]}) == 2
    assert any(
        len({e["document_id"] for e in graph["edges"] if e["target_id"] == n["id"]})
        == 2
        for n in graph["nodes"]
    )
    edge = graph["edges"][0]
    keep, drop = edge["source_id"], edge["target_id"]
    drop_label = next(n["label"] for n in graph["nodes"] if n["id"] == drop)
    merged = client.post(
        "/visual/collections/" + collection + "/merge",
        json={"keep_id": keep, "drop_id": drop},
    )
    assert merged.status_code == 200, merged.text
    after = client.get("/visual/collections/" + collection + "/graph").json()
    assert all(e["source_id"] != e["target_id"] for e in after["edges"])
    assert drop_label in next(n for n in after["nodes"] if n["id"] == keep)["aliases"]
    assert (
        client.post(
            "/visual/collections/"
            + collection
            + "/merges/"
            + merged.json()["merge_id"]
            + "/undo",
            json={},
        ).status_code
        == 200
    )
    restored = client.get("/visual/collections/" + collection + "/graph").json()
    assert len(restored["edges"]) == len(graph["edges"]) and len(
        restored["nodes"]
    ) == len(graph["nodes"])
