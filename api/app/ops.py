from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter
from functools import wraps
import json as jsonlib
import httpx
import jwt
from fastapi import Depends, HTTPException, Response
from prometheus_client import Histogram, generate_latest, CONTENT_TYPE_LATEST
from sqlalchemy import text
from app.db import Session, get_db
from app.settings import settings
from app.security import subject

actor = ContextVar("generation_owner", default=None)
requests = Histogram("http_request_seconds", "Time until response headers", ["route"])
retrieval = Histogram("retrieval_seconds", "Time to retrieve evidence", ["mode"])


def timed_retrieval(fn):
    @wraps(fn)
    def measured(*args, **kwargs):
        mode = kwargs.get("mode", args[4] if len(args) > 4 else "reranked")
        with retrieval.labels(mode).time():
            return fn(*args, **kwargs)

    return measured


def reserve(db, owner, kind, amount, day=None):
    limit = (
        settings.daily_uploads if kind == "uploads" else settings.daily_llm_token_budget
    )
    day = day or datetime.now(timezone.utc).date()
    result = db.scalar(
        text("""insert into daily_usage(owner_id,day,kind,amount)
        select :o,:d,:k,:n where :n<=:limit on conflict(owner_id,day,kind)
        do update set amount=daily_usage.amount+excluded.amount where daily_usage.amount+excluded.amount<=:limit returning amount"""),
        {"o": owner, "d": day, "k": kind, "n": amount, "limit": limit},
    )
    if result is None:
        raise HTTPException(429, "Daily " + kind + " limit reached")


def llm_post(*, json, timeout=60):
    owner = actor.get()
    if owner is None:
        raise RuntimeError("Missing generation owner")
    day = datetime.now(timezone.utc).date()
    # A UTF-8 byte per input token is a conservative upper bound for byte-pair encodings.
    output = 4096
    estimate = (
        len(jsonlib.dumps(json["messages"], ensure_ascii=False).encode()) + 128 + output
    )
    with Session() as db:
        reserve(db, owner, "llm_tokens", estimate, day)
        db.commit()
    response = httpx.post(
        settings.chat_endpoint, json=json | {"max_tokens": output}, timeout=timeout,
        headers={"Authorization": "Bearer " + settings.llm_api_key.get_secret_value()},
    )
    used = (
        response.json().get("usage", {}).get("total_tokens")
        if response.is_success
        else 0
    )
    if isinstance(used, int) and 0 <= used <= estimate:
        with Session() as db:
            db.execute(
                text(
                    "update daily_usage set amount=amount-:refund where owner_id=:o and day=:d and kind='llm_tokens'"
                ),
                {"refund": estimate - used, "o": owner, "d": day},
            )
            db.commit()
    return response


def configure(app):
    @app.middleware("http")
    async def measure(request, call_next):
        owner = None
        if token := request.cookies.get("session"):
            try:
                owner = subject(token)
            except (ValueError, jwt.InvalidTokenError):
                pass
        ctx = actor.set(owner)
        start = perf_counter()
        try:
            return await call_next(request)
        finally:
            route = request.scope.get("route")
            requests.labels(getattr(route, "path", "unmatched")).observe(
                perf_counter() - start
            )
            actor.reset(ctx)

    @app.get("/health")
    def health(db=Depends(get_db)):
        db.execute(text("select 1"))
        return {"ok": True}

    @app.get("/metrics", include_in_schema=False)
    def metrics(db=Depends(get_db)):
        lines = []
        for row in db.execute(text("select * from worker_metrics")):
            lines.append(f'failed_jobs_total{{kind="{row.kind}"}} {row.failures}')
            if row.kind == "document_versions":
                lines.extend(
                    [
                        f"indexing_seconds_count {row.runs}",
                        f"indexing_seconds_sum {row.seconds}",
                    ]
                )
        tokens = db.scalar(
            text(
                "select coalesce(sum(amount),0) from daily_usage where kind='llm_tokens'"
            )
        )
        lines.append(f"llm_tokens_accounted {tokens}")
        return Response(
            generate_latest() + ("\n".join(lines) + "\n").encode(),
            media_type=CONTENT_TYPE_LATEST,
        )
