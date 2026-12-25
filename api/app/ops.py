from contextlib import contextmanager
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
        {"uploads": settings.daily_uploads, "llm_tokens": settings.daily_llm_token_budget, "site_builds": settings.daily_site_builds}[kind]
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


def _extract_used_tokens(body: dict) -> int:
    usage = body.get("usage") or {}
    if isinstance(usage.get("total_tokens"), int):
        return usage["total_tokens"]
    if "input_tokens" in usage or "output_tokens" in usage:
        return int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
    if "prompt_tokens" in usage or "completion_tokens" in usage:
        return int(usage.get("prompt_tokens", 0)) + int(
            usage.get("completion_tokens", 0)
        )
    return 0


def _reserve_llm_tokens(json_body: dict, default_output: int = 4096):
    owner = actor.get()
    if owner is None:
        raise RuntimeError("Missing generation owner")
    day = datetime.now(timezone.utc).date()
    output = int(json_body.get("max_tokens") or default_output)
    input_text = jsonlib.dumps(
        {"system": json_body.get("system", ""), "messages": json_body.get("messages", [])},
        ensure_ascii=False,
    )
    estimate = len(input_text.encode()) + 128 + output
    with Session() as db:
        reserve(db, owner, "llm_tokens", estimate, day)
        db.commit()
    payload = json_body if "max_tokens" in json_body else (json_body | {"max_tokens": output})
    return owner, day, estimate, payload


def _refund_tokens(owner, day, refund):
    if refund <= 0:
        return
    with Session() as db:
        db.execute(
            text("update daily_usage set amount=amount-:refund where owner_id=:o and day=:d and kind='llm_tokens'"),
            {"refund": refund, "o": owner, "d": day},
        )
        db.commit()


def llm_post(url=None, *, headers=None, json, timeout=60):
    owner, day, estimate, payload = _reserve_llm_tokens(json)
    target_url = url or settings.chat_endpoint
    req_headers = (
        headers
        if headers is not None
        else {"Authorization": "Bearer " + settings.llm_api_key.get_secret_value()}
    )
    response = httpx.post(
        target_url,
        json=payload,
        timeout=timeout,
        headers=req_headers,
    )
    used = _extract_used_tokens(response.json()) if response.is_success else 0
    if isinstance(used, int) and 0 <= used <= estimate:
        _refund_tokens(owner, day, estimate - used)
    return response


@contextmanager
def llm_stream(url, *, headers=None, json, timeout=90):
    owner, day, estimate, payload = _reserve_llm_tokens(json)
    with httpx.stream("POST", url, headers=headers or {}, json=payload, timeout=timeout) as response:
        if not response.is_success:
            _refund_tokens(owner, day, estimate)
        yield response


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
