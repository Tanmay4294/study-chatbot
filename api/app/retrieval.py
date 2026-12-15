import json
import re
from collections import Counter
from functools import lru_cache
from typing import Literal
from fastapi import HTTPException
from sqlalchemy import text
from .providers.embed import FakeEmbedder
from .settings import settings

Mode = Literal["keyword", "vector", "hybrid", "reranked"]
BASE = """ from chunks c join documents d on d.id=c.document_id and d.owner_id=c.owner_id
 and d.current_version_id=c.version_id join document_versions v on v.id=c.version_id and v.owner_id=d.owner_id
 where c.owner_id=:owner and d.deleted_at is null and v.status='ready' """
FIELDS = "select c.id,c.document_id,c.version_id,c.text,c.chapter,c.section,c.locator,d.title,d.mime"


def fuse(*rankings):
    scores = Counter()
    for ranking in rankings:
        for n, id in enumerate(dict.fromkeys(ranking), 1):
            scores[id] += 1 / (60 + n)
    return sorted(scores, key=lambda id: (-scores[id], str(id)))


@lru_cache(maxsize=2)
def model(name):
    if name == "fake":
        return FakeEmbedder()
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=name, cache_dir="/data/models", threads=2)


@lru_cache
def cross_encoder():
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    return TextCrossEncoder(
        model_name=settings.rerank_model.replace(
            "cross-encoder/ms-marco-", "Xenova/ms-marco-"
        ),
        cache_dir="/data/models",
        threads=2,
    )


def check_docs(db, owner, ids):
    found = db.scalars(
        text(
            "select id from documents where owner_id=:owner and deleted_at is null and id=any(cast(:ids as uuid[]))"
        ),
        dict(owner=owner, ids=ids),
    ).all()
    if set(found) != set(ids):
        raise HTTPException(404, "Document unavailable")


from app.ops import timed_retrieval

def or_query(question: str) -> str:
    words = list(dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", question)))
    return " | ".join(words[:12])


@timed_retrieval
def retrieve(
    db,
    owner,
    ids,
    question,
    mode="reranked",
    page=None,
    chunk_ids=None,
    top_k=6,
    bbox=None,
    page_end=None,
):
    check_docs(db, owner, ids)
    base = BASE + " and d.id=any(cast(:ids as uuid[]))"
    args = dict(owner=owner, ids=ids, q=question)
    if page is not None:
        base += " and cast(c.locator->>'page' as int) between :page and :page_end"
        args["page"] = page
        args["page_end"] = page_end or page
    if chunk_ids is not None:
        base += " and c.id=any(cast(:chunks as uuid[]))"
        args["chunks"] = chunk_ids
    if bbox is not None:
        base += """ and exists (select 1 from jsonb_array_elements(coalesce(c.locator->'bboxes','[]'::jsonb)) b
            where (b->>0)::float < :x1 and (b->>2)::float > :x0 and (b->>1)::float < :y1 and (b->>3)::float > :y0)"""
        args.update(dict(zip(("x0", "y0", "x1", "y1"), bbox)))
    rows = {}

    def query(sql, extra=None):
        return [dict(r) for r in db.execute(text(sql), args | (extra or {})).mappings()]

    kw, vec = [], []
    if mode != "vector":
        tsq = or_query(question)
        if tsq:
            ts = "to_tsquery('english',:tsq)"
            kw = query(
                FIELDS
                + base
                + f" and c.tsv @@ {ts} order by ts_rank_cd(c.tsv,{ts}) desc,c.id limit 30",
                {"tsq": tsq},
            )
    if mode != "keyword":
        for m in query(
            "select distinct v.embedding_model as name,v.embedding_dim as dim" + base
        ):
            if m["dim"] != 384:
                raise ValueError("Unsupported embedding dimension")
            emb = model(m["name"])
            vector = next(
                iter(
                    emb.query_embed(question)
                    if hasattr(emb, "query_embed")
                    else emb.embed([question])
                )
            )
            dist = "c.embedding <=> cast(:vector as vector)"
            vec.extend(
                query(
                    FIELDS
                    + f",{dist} as distance"
                    + base
                    + " and v.embedding_model=:name order by distance,c.id limit 30",
                    dict(name=m["name"], vector=json.dumps(list(map(float, vector)))),
                )
            )
        vec = sorted(vec, key=lambda r: (r["distance"], str(r["id"])))[:30]
    rows.update((r["id"], r) for r in kw + vec)
    rankings = [[r["id"] for r in seq] for seq in (kw, vec)]
    ordered = (
        rankings[0]
        if mode == "keyword"
        else rankings[1]
        if mode == "vector"
        else fuse(*rankings)
    )
    candidates = [rows[id] for id in ordered[:20]]
    if candidates:
        to_score = candidates if mode == "reranked" else candidates[:top_k]
        for r, score in zip(
            to_score,
            cross_encoder().rerank(question, [r["text"] for r in to_score]),
            strict=True,
        ):
            r["score"] = float(score)
        if mode == "reranked":
            candidates.sort(key=lambda r: -r["score"])
    return candidates[:top_k]
