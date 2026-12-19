"""Run inside the Phase 3 Compose API against a disposable database."""

import json, math, time, os
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import pymupdf
from fastapi.testclient import TestClient
from app.main import app
from app.db import Session
from app.retrieval import retrieve
from app.answers import ChatProvider, answer
from worker.ingest import run
from app.settings import settings

root = Path(__file__).resolve().parent
out = root / "results"
out.mkdir(exist_ok=True)
dataset = os.getenv("EVAL_DATASET", "default")
corpus_file = "realistic_corpus.json" if dataset == "realistic" else "corpus.json"
questions_file = (
    "realistic_questions.jsonl" if dataset == "realistic" else "questions.jsonl"
)
output_file = "benchmark-realistic.json" if dataset == "realistic" else "benchmark.json"
questions = [
    json.loads(line) for line in (root / questions_file).read_text().splitlines()
]
client = TestClient(app)
client.get("/auth/csrf")
r = client.post(
    "/auth/register",
    headers={"X-CSRF-Token": client.cookies["csrf"]},
    json=dict(
        email=f"{uuid4().hex}@example.org", password="evaluation account password"
    ),
)
r.raise_for_status()
owner = r.json()["id"]
client.headers["X-CSRF-Token"] = client.cookies["csrf"]
docs = []
for title, pages in json.loads((root / corpus_file).read_text()).items():
    with pymupdf.open() as pdf:
        for passage in pages:
            pdf.new_page().insert_textbox((50, 50, 550, 350), passage)
        with patch("app.routers.library.enqueue"):
            resp = client.post(
                "/documents",
                files={"file": (title + ".pdf", pdf.tobytes(), "application/pdf")},
            )
        resp.raise_for_status()
        data = resp.json()
        run(owner, data["version_id"])
        from uuid import UUID

        docs.append(UUID(data["document_id"]))
records = []
modes = ["keyword", "vector", "hybrid", "reranked"]
with Session() as db:
    for mode in modes:
        retrieve(db, owner, docs, "warmup", mode)
        for q in questions:
            start = time.perf_counter()
            rows = retrieve(db, owner, docs, q["question"], mode, top_k=5)
            records.append((q, mode, rows, (time.perf_counter() - start) * 1000))


def score(rows):
    return rows[0]["score"] if rows else -1000


dev = [
    (q, score(rows))
    for q, m, rows, _ in records
    if m == "reranked" and q["split"] == "dev"
]


def balanced(t):
    return (
        sum(
            sum((s >= t) == a for q, s in dev if q["answerable"] == a)
            / sum(q["answerable"] == a for q, s in dev)
            for a in (True, False)
        )
        / 2
    )


candidates = sorted({s for _, s in dev} | {max(s for _, s in dev) + 0.001})
threshold = max(candidates, key=lambda t: (balanced(t), -abs(t)))
detail = []
for q, mode, rows, ms in records:
    result = answer(ChatProvider(), q["question"], rows, threshold)
    pages = [[r["title"], r["locator"]["page"]] for r in rows]
    ranks = [i for i, p in enumerate(pages, 1) if p in q["expected"]]
    detail.append(
        dict(
            **q,
            mode=mode,
            pages=pages,
            first=min(ranks, default=0),
            all_sources=all(p in pages for p in q["expected"]),
            ms=ms,
            abstained=result["abstained"],
            claims=result["claims"],
        )
    )
metrics = []
for split in ("dev", "test"):
    for mode in modes:
        subset = [d for d in detail if d["mode"] == mode and d["split"] == split]
        known = [d for d in subset if d["answerable"]]
        unknown = [d for d in subset if not d["answerable"]]
        metrics.append(
            dict(
                split=split,
                mode=mode,
                n=len(subset),
                hit_at_5=sum(bool(d["first"]) for d in known) / len(known),
                mrr=sum(1 / d["first"] for d in known if d["first"]) / len(known),
                all_sources_at_5=sum(d["all_sources"] for d in known) / len(known),
                correct_abstentions=sum(d["abstained"] for d in unknown),
                unanswerable=len(unknown),
                wrong_answers=sum(not d["abstained"] for d in unknown),
                false_abstentions=sum(d["abstained"] for d in known),
                false_refusal_rate=sum(d["abstained"] for d in known) / len(known),
                p95_ms=sorted(d["ms"] for d in subset)[
                    math.ceil(0.95 * len(subset)) - 1
                ],
            )
        )
(out / output_file).write_text(
    json.dumps(
        dict(
            dataset=dataset,
            commit=os.getenv("EVAL_COMMIT"),
            embedding=settings.embed_model,
            reranker=settings.rerank_model,
            generation=settings.llm_provider,
            threshold=threshold,
            metrics=metrics,
            details=detail,
        ),
        indent=2,
    )
)
print(json.dumps(metrics))
