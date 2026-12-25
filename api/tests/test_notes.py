import time
import json

import pymupdf

from app.notes import NoteDoc, Point, Step, Table, Term, Tip, generate_notes, resolve
from app.providers.llm import FakeLLM
from test_library import account, ready, upload


def test_resolve_drops_invalid_blocks_and_applies_paper_freq():
    evidence = [
        dict(
            id="chunk-real-1",
            title="Concurrency",
            locator={"page": 1},
            text="Two-phase locking (2PL) guarantees conflict serializability.",
        )
    ]
    note = NoteDoc(
        title="Two-Phase Locking",
        one_line=Point(text="2PL ensures serializability.", evidence=[1]),
        key_points=[
            Point(text="Valid point backed by E1.", evidence=[1]),
            Point(text="Invalid point referencing missing E9.", evidence=[9]),
        ],
        tables=[
            Table(
                title="Valid Table",
                columns=["Phase", "Action"],
                rows=[["Growing", "Acquire locks"]],
                evidence=[1],
            ),
            Table(
                title="Invalid Table",
                columns=["A", "B"],
                rows=[["1", "2"]],
                evidence=[42],
            ),
        ],
        terms=[Term(term="2PL", meaning="Two-phase locking protocol.", evidence=[1])],
        steps=[Step(text="Acquire locks before releasing any.", evidence=[1])],
        formulas=[Point(text="T = O(n)", evidence=[1])],
        mnemonic=Point(text="Bad mnemonic", evidence=[99]),
        exam_tips=[
            Tip(
                text="Expect questions on Two-Phase Locking.",
                priority="Low",
                evidence=[1],
            )
        ],
    )
    resolved = resolve(note, evidence, paper_freq={"Two-Phase Locking": (3, 4)})
    assert len(resolved["key_points"]) == 1
    assert resolved["key_points"][0]["chunk_ids"] == ["chunk-real-1"]
    assert len(resolved["tables"]) == 1
    assert resolved["tables"][0]["title"] == "Valid Table"
    assert resolved["mnemonic"] is None
    assert resolved["exam_tips"][0]["priority"] == "High"


def test_notes_prompt_lists_schema_fields():
    class Capture:
        def complete(self, system, user, *, max_tokens=1500, json_mode=False):
            assert "one_line" in system and "key_points" in system and "exam_tips" in system
            return json.dumps(
                {
                    "title": "T",
                    "one_line": {"text": "Fact.", "evidence": [1]},
                    "key_points": [],
                    "tables": [],
                    "terms": [],
                    "steps": [],
                    "formulas": [],
                    "mnemonic": None,
                    "exam_tips": [],
                }
            )

    evidence = [
        dict(id="c1", title="Doc", locator={}, text="Flux is transfer per unit area.")
    ]
    notes = generate_notes(Capture(), "T", evidence)
    assert notes["one_line"]["text"] == "Fact."
    assert notes["one_line"]["chunk_ids"] == ["c1"]


def test_notes_chat_reload_and_pack_exports(monkeypatch):
    c, _ = account()
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text(
            (72, 72),
            "Chapter 1: Two-Phase Locking\n"
            "Two-phase locking is a concurrency control protocol that guarantees serializability.\n"
            "In the growing phase, a transaction acquires locks before releasing any.\n"
            "Strict 2PL holds exclusive locks until commit.",
        )
        data = pdf.tobytes()
    doc = upload(c, "Concurrency.pdf", data).json()["document_id"]
    ready(c, doc)
    convo = c.post("/conversations", json={"document_ids": [doc]}).json()["id"]

    fake_note_json = json.dumps(
        {
            "title": "Two-Phase Locking",
            "one_line": {"text": "2PL guarantees serializability.", "evidence": [1]},
            "key_points": [
                {"text": "Growing phase acquires locks.", "evidence": [1]},
                {"text": "Dropped hallucinated point.", "evidence": [99]},
            ],
            "tables": [
                {
                    "title": "2PL Comparison",
                    "columns": ["Variant", "Behavior"],
                    "rows": [["Strict 2PL", "Holds exclusive locks until commit"]],
                    "evidence": [1],
                }
            ],
            "terms": [
                {
                    "term": "2PL",
                    "meaning": "Concurrency control protocol",
                    "evidence": [1],
                }
            ],
            "steps": [{"text": "Acquire locks, then release.", "evidence": [1]}],
            "formulas": [],
            "mnemonic": None,
            "exam_tips": [
                {
                    "text": "Know growing vs shrinking phase.",
                    "priority": "High",
                    "evidence": [1],
                }
            ],
        }
    )

    with monkeypatch.context() as m:
        m.setattr("app.routers.chat.get_llm", lambda: FakeLLM({"": fake_note_json}))
        resp = c.post(
            "/chat/ask",
            json={
                "document_ids": [doc],
                "conversation_id": convo,
                "question": "Explain two-phase locking",
                "mode": "keyword",
                "answer_format": "notes",
            },
        )
    events = [
        (p[0][7:], json.loads(p[1][6:]))
        for block in resp.text.strip().split("\n\n")
        if (p := block.splitlines())
    ]
    final = events[-1][1]
    assert final["abstained"] is False
    notes = final["notes"]
    assert len(notes["key_points"]) == 1
    assert len(notes["tables"]) == 1
    assert len(notes["terms"]) == 1
    assert len(notes["exam_tips"]) == 1

    # Every block opens a real source passage
    chunk_id = notes["tables"][0]["chunk_ids"][0]
    assert c.get(f"/chunks/{chunk_id}").status_code == 200

    # Reloading conversation preserves notes
    history = c.get(f"/conversations/{convo}").json()["messages"]
    assert history[-1]["notes"]["title"] == "Two-Phase Locking"

    # Revision pack reuses notes in sections and exports
    pack_id = c.post("/packs", json={"conversation_id": convo, "settings": {}}).json()["id"]
    deadline = time.monotonic() + 60
    while True:
        pack = c.get(f"/packs/{pack_id}").json()
        if pack["status"] in ("ready", "failed") or time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    assert pack["status"] == "ready", pack.get("error")
    chapter = next(s for s in pack["sections"] if s["kind"] == "chapter_summary")
    assert chapter["notes"] is not None
    assert "### Key Points" in c.get(f"/packs/{pack_id}/download/md").text
    assert "Exam Tips" in c.get(f"/packs/{pack_id}/download/html").text
