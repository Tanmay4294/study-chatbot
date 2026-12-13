import hashlib
import json
from collections import defaultdict
from difflib import SequenceMatcher
from sqlalchemy import text
from app.research import diff_versions
from app.pack_generation import groups
from app.settings import settings

PROMPT = "phase4-v1"
DERIVED = {"overview_short", "overview_detailed", "paths"}


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def model_version():
    return (
        settings.llm_provider
        + "/"
        + (settings.llm_model if settings.llm_provider == "openai" else "extractive-v1")
    )


def signature(title, units, options):
    return digest(
        json.dumps(
            [
                PROMPT,
                model_version(),
                options,
                title,
                units[0].get("document_id"),
                [digest(u["text"]) for u in units],
            ],
            sort_keys=True,
        )
    )


def rebuild_sections(dependencies, changed, parents):
    stale = {sid for sid, keys in dependencies.items() if keys & changed}
    pending = list(stale)
    while pending:
        for parent in parents.get(pending.pop(), ()):
            if parent not in stale:
                stale.add(parent)
                pending.append(parent)
    return stale


def snapshot(db, owner, ids):
    rows = db.execute(
        text("""select c.id,c.text,c.chapter,c.section,c.locator,d.title as document_title,c.version_id,d.id as document_id
        from chunks c join documents d on d.id=c.document_id and d.owner_id=c.owner_id and d.current_version_id=c.version_id
        where c.owner_id=:o and d.id=any(cast(:ids as uuid[])) and d.deleted_at is null order by d.id,c.ordinal"""),
        {"o": owner, "ids": ids},
    ).mappings()
    result = []
    for row in rows:
        loc = row.locator or {}
        location = (
            "Page " + str(loc["page"])
            if loc.get("page")
            else "Lines " + "-".join(map(str, loc["lines"]))
            if loc.get("lines")
            else row.section or ""
        )
        result.append(
            {k: str(row[k]) for k in ("id", "document_id", "version_id")}
            | {k: row[k] for k in ("document_title", "text", "chapter", "section")}
            | {"location": location}
        )
    return result


def chapter_key(units):
    return (
        units[0].get("document_id"),
        units[0].get("chapter") or units[0].get("section") or "Document",
    )


def review(db, pack):
    old = pack.source_snapshot
    versions = db.execute(
        text(
            "select id,document_id from document_versions where owner_id=:o and id=any(cast(:ids as uuid[]))"
        ),
        {"o": pack.owner_id, "ids": list({u["version_id"] for u in old})},
    ).all()
    documents = {str(v): str(d) for v, d in versions}
    old = [
        u | {"document_id": u.get("document_id") or documents.get(u["version_id"])}
        for u in old
    ]
    if pack.collection_id:
        ids = db.scalars(
            text("select document_id from collection_documents where collection_id=:c"),
            {"c": pack.collection_id},
        ).all()
    else:
        ids = (
            db.scalar(
                text(
                    "select selected_document_ids from conversations where id=:id and owner_id=:o"
                ),
                {"id": pack.conversation_id, "o": pack.owner_id},
            )
            or []
        )
    new = snapshot(db, pack.owner_id, ids)

    def chapters(units):
        data = defaultdict(list)
        for u in units:
            data[chapter_key([u])].append(u)
        return data

    before, after = chapters(old), chapters(new)
    pairs = {k: k for k in before.keys() & after.keys()}
    unmatched = set(after) - set(pairs.values())
    for key in sorted(set(before) - set(pairs)):
        candidates = [k for k in unmatched if k[0] == key[0]]

        def similarity(k):
            return SequenceMatcher(
                None,
                " ".join(u["text"] for u in before[key])[:8000],
                " ".join(u["text"] for u in after[k])[:8000],
            ).ratio()

        match = max(sorted(candidates), key=similarity, default=None)
        if match and similarity(match) >= 0.8:
            pairs[key] = match
            unmatched.remove(match)
    changes = []
    changed = set()
    for k, v in before.items():
        nxt = pairs.get(k)
        current = after.get(nxt, [])
        if k == nxt and [u["text"] for u in v] == [u["text"] for u in current]:
            continue
        delta = diff_versions(v, current)
        if any(delta.values()) or nxt != k or v != current:
            changes.append(
                {
                    "chapter": k[1],
                    "document": v[0]["document_title"],
                    "heading": nxt[1] if nxt else None,
                    "status": "changed" if nxt else "removed",
                    "diff": delta,
                }
            )
            changed.update(digest(u["text"]) for u in delta["removed"])
            changed.update(digest(item["old"]["text"]) for item in delta["changed"])
    for k in sorted(unmatched):
        changes.append(
            {
                "chapter": k[1],
                "document": after[k][0]["document_title"],
                "status": "new, needs generation",
                "diff": {"added": after[k], "changed": [], "removed": []},
            }
        )
    sections = (
        db.execute(
            text("""select s.id,s.kind,s.title,s.chunk_ids,array(select chunk_fingerprint from section_deps where section_id=s.id) as deps
        from revision_sections s where pack_id=:p order by kind,ordinal"""),
            {"p": pack.id},
        )
        .mappings()
        .all()
    )
    derived = {s.id for s in sections if s.kind in DERIVED}
    stale = rebuild_sections(
        {s.id: set(s.deps) for s in sections},
        changed,
        {s.id: derived for s in sections if s.kind == "chapter_summary"},
    )

    def unit_signatures(units):
        return [
            (signature(t, us, pack.settings), tuple(u["id"] for u in us))
            for t, us in groups(units)
        ]

    old_groups, new_groups = unit_signatures(old), unit_signatures(new)
    new_keys = {key for key, _ in new_groups}
    unchanged = {ids for key, ids in old_groups if key in new_keys}
    for s in sections:
        if s.kind not in DERIVED and s.kind != "saved_answer":
            if tuple(map(str, s.chunk_ids)) in unchanged:
                stale.discard(s.id)
            else:
                stale.add(s.id)
    if [key for key, _ in old_groups] != [key for key, _ in new_groups]:
        stale.update(derived)
    if pack.model_version != model_version():
        stale.update(s.id for s in sections)
    moved = new != old or pack.model_version != model_version()
    token = digest(
        json.dumps(
            [str(pack.id), new, model_version(), PROMPT, pack.settings], sort_keys=True
        )
    )
    return new, dict(
        token=token,
        available=moved and bool(new),
        changes=changes,
        rebuild=[s.title for s in sections if s.id in stale],
        reuse=[s.title for s in sections if s.id not in stale],
    )
