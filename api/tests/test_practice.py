from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from app.db import Session
from app.study import Batch, Question, generate, grade, next_review
from test_library import account, ready, upload
from worker.packs import build


def make_pack():
    client, owner = account()
    document = upload(
        client,
        "science.txt",
        b"Water freezes at zero degrees Celsius. Water boils at one hundred degrees Celsius.",
    ).json()["document_id"]
    ready(client, document)
    conversation = client.post(
        "/conversations", json={"document_ids": [document]}
    ).json()["id"]
    with patch("app.routers.packs.queue"):
        pack = client.post("/packs", json={"conversation_id": conversation}).json()[
            "id"
        ]
    build(owner, pack)
    return client, pack


def test_validation_and_scheduling():
    uid = uuid4()
    with pytest.raises(ValidationError):
        Question(
            kind="mcq",
            difficulty="easy",
            topic="T",
            prompt="Which is correct?",
            options=["A", "A", "B", "C"],
            answer="0",
            chunk_ids=[uid],
        )
    common = dict(difficulty="easy", topic="Water", prompt="Which is correct?", chunk_ids=[uid])
    assert Question(**common, kind="mcq", options=["A", "B", "C", "D"], answer=0).answer == "0"
    assert Question(**common, kind="true_false", answer=False).answer == "false"
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert next_review(now, "difficult", 10) == (now + timedelta(minutes=10), 0)
    assert next_review(now, "medium", 10) == (now + timedelta(days=1), 1)
    assert next_review(now, "easy", 0) == (now + timedelta(days=3), 3)
    assert next_review(now, "easy", 4) == (now + timedelta(days=8), 8)
    snapshot = [
        {
            "id": str(uid),
            "text": "Water freezes at zero degrees.",
            "document_title": "Water",
        }
    ]
    questions = generate(snapshot, 50, "medium")
    assert len(questions) < 50 and all(q.chunk_ids == [uid] for q in questions)
    invalid_fill = Batch(
        questions=[
            {
                "kind": "fill",
                "difficulty": "medium",
                "topic": "Water",
                "prompt": "What freezes here?",
                "answer": "mercury",
                "chunk_ids": [str(uid)],
            }
        ]
    )
    with (
        patch("app.study.settings.llm_provider", "openai"),
        patch("app.study.structured", return_value=invalid_fill),
    ):
        replacement = generate(snapshot, 10, "medium")
        assert len(replacement) == 1 and replacement[0].chunk_ids == [uid]
        assert replacement[0].kind == "true_false" and "mercury" not in replacement[0].prompt
    mcq = {
        "kind": "mcq",
        "answer_key": {"answer": "2"},
        "rubric": [],
        "excerpts": [],
        "chunk_ids": [uid],
    }
    assert grade(mcq, "2")[0] and not grade(mcq, "1")[0]
    fill = {
        "kind": "fill",
        "answer_key": {"answer": "zero", "accepted": ["0"]},
        "rubric": [],
        "excerpts": [],
        "chunk_ids": [uid],
    }
    assert (
        grade(fill, " ZERO ")[0] and grade(fill, "0")[0] and not grade(fill, "one")[0]
    )
    written = {
        "kind": "short",
        "answer_key": {"answer": "Water freezes at zero."},
        "rubric": ["water", "zero"],
        "excerpts": [],
        "chunk_ids": [uid],
    }
    correct, feedback = grade(written, "water")
    assert (
        not correct
        and feedback["accuracy"] == 50
        and feedback["missing_concepts"] == ["zero"]
    )


def test_attempts_and_card_isolation():
    client, pack = make_pack()
    other, _ = account()
    created = client.post(
        "/quizzes", json={"pack_id": pack, "count": 50, "difficulty": "easy"}
    )
    assert created.status_code == 201, created.text
    quiz = created.json()["id"]
    assert created.json()["count"] < 50 and created.json()["shortfall"]
    assert (
        other.post("/quizzes/" + quiz + "/start", json={"minutes": 5}).status_code
        == 404
    )
    start = client.post("/quizzes/" + quiz + "/start", json={"minutes": 5}).json()
    assert "answer_key" not in str(start) and "rubric" not in str(start)
    assert other.get("/questions/" + start["questions"][0]["id"]).status_code == 404
    assert (
        "answer_key" not in client.get("/questions/" + start["questions"][0]["id"]).text
    )
    attempt = start["attempt_id"]
    resumed = client.get("/attempts/" + attempt)
    assert (
        resumed.status_code == 200 and resumed.json()["questions"] == start["questions"]
    )
    assert "answer_key" not in resumed.text and "rubric" not in resumed.text
    submission = {
        "submission_id": str(uuid4()),
        "answers": [
            {"question_id": q["id"], "response": "false"} for q in start["questions"]
        ],
    }
    assert (
        other.post("/attempts/" + attempt + "/submit", json=submission).status_code
        == 404
    )
    first = client.post("/attempts/" + attempt + "/submit", json=submission)
    assert first.status_code == 200, first.text
    assert first.json()["score"] == 0 and first.json()["answers"][0]["excerpts"]
    assert (
        client.post("/attempts/" + attempt + "/submit", json=submission).json()
        == first.json()
    )
    for _ in range(2):
        extra = client.post("/quizzes/" + quiz + "/start", json={"minutes": 5}).json()
        payload = {
            "submission_id": str(uuid4()),
            "answers": [
                {"question_id": q["id"], "response": "false"}
                for q in extra["questions"]
            ],
        }
        assert (
            client.post(
                "/attempts/" + extra["attempt_id"] + "/submit", json=payload
            ).status_code
            == 200
        )
    topic = client.get("/analytics").json()["topics"][0]
    assert topic["weak"] and topic["answered"] >= 3 and topic["sources"][0]["chunk_id"]
    with Session() as db:
        assert db.scalar(
            text("select count(*) from attempt_answers where attempt_id=:id"),
            {"id": attempt},
        ) == len(start["questions"])
    later = client.post("/quizzes/" + quiz + "/start", json={"minutes": 5}).json()[
        "attempt_id"
    ]
    fixed = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with Session() as db:
        db.execute(
            text("update attempts set deadline_at=:deadline where id=:id"),
            {"deadline": fixed, "id": later},
        )
        db.commit()
    with patch(
        "app.routers.practice.clock", return_value=fixed + timedelta(seconds=11)
    ):
        assert (
            client.post(
                "/attempts/" + later + "/submit",
                json={"submission_id": str(uuid4()), "answers": []},
            ).status_code
            == 409
        )
    card = client.get("/cards/due").json()[0]["id"]
    review = {"submission_id": str(uuid4()), "rating": "difficult"}
    assert other.post("/cards/" + card + "/review", json=review).status_code == 404
    with patch("app.routers.practice.clock", return_value=fixed):
        r = client.post("/cards/" + card + "/review", json=review)
        assert r.status_code == 200 and datetime.fromisoformat(
            r.json()["due_at"].replace("Z", "+00:00")
        ) == fixed + timedelta(minutes=10)
        assert client.post("/cards/" + card + "/review", json=review).json() == r.json()
    with Session() as db:
        assert (
            db.scalar(
                text("select count(*) from review_events where submission_id=:id"),
                {"id": review["submission_id"]},
            )
            == 1
        )
    assert (
        client.get("/packs/" + pack + "/download/html").text.count("Show answer") >= 1
    )
    assert client.get("/analytics").json()["topics"][0]["accuracy"] == 0
