import json
from uuid import UUID
from sqlalchemy import text
from app.db import engine, Session
from app.pack_generation import (
    Generated,
    fingerprint,
    generate_unit,
    groups,
    notes_for_unit,
    validated_section,
)
from app.pack_schemas import Flashcard
from app.updates import digest, signature, model_version
from app.ops import actor
from worker.app import app


def build(owner, pack_id):
    actor.set(owner)
    args = {"o": owner, "p": pack_id}
    with engine.connect() as conn:
        if not conn.scalar(
            text("select pg_try_advisory_lock(hashtextextended(:p,1))"), args
        ):
            return
        conn.commit()
        try:
            with Session(bind=conn) as db:
                pack = (
                    db.execute(
                        text("select * from packs where owner_id=:o and id=:p"), args
                    )
                    .mappings()
                    .first()
                )
                if not pack or pack.status not in ("queued", "running"):
                    return
                snapshot = pack.source_snapshot
                db.execute(
                    text(
                        "update packs set status='running',updated_at=now(),error=null where owner_id=:o and id=:p"
                    ),
                    args,
                )
                db.execute(
                    text("delete from flashcards where owner_id=:o and pack_id=:p"),
                    args,
                )
                db.execute(text("delete from pack_sections where pack_id=:p"), args)
                db.execute(text("delete from section_refs where pack_id=:p"), args)
                db.commit()
                try:
                    generated = []
                    ordinals = {}

                    previous = (
                        db.execute(
                            text(
                                "select * from revision_sections where pack_id=:parent"
                            ),
                            {"parent": pack.parent_id},
                        )
                        .mappings()
                        .all()
                        if pack.parent_id
                        else []
                    )
                    parent_snapshot = (
                        db.scalar(
                            text("select source_snapshot from packs where id=:id"),
                            {"id": pack.parent_id},
                        )
                        or []
                    )
                    prior_units = {
                        signature(t, us, pack.settings): [UUID(u["id"]) for u in us]
                        for t, us in groups(parent_snapshot)
                    }
                    reused_units = {}

                    def save(kind, title, body, units, notes=None):
                        record = validated_section(title, body, units)
                        n = ordinals.get(kind, 0)
                        ordinals[kind] = n + 1
                        excerpts = [
                            u["document_title"]
                            + " — "
                            + u.get("location", "")
                            + "\n"
                            + u["text"]
                            for u in units
                        ]
                        parent_ids = reused_units.get(tuple(u["id"] for u in units))
                        prior = next(
                            (
                                s
                                for s in previous
                                if s.kind == kind
                                and s.title == title
                                and s.body == record.body
                                and s.chunk_ids == parent_ids
                                and s.id not in used_refs
                            ),
                            None,
                        )
                        if prior:
                            used_refs.add(prior.id)
                            db.execute(
                                text(
                                    "insert into section_refs values(:p,:s,:n,:ids,cast(:e as jsonb))"
                                ),
                                {
                                    "p": pack_id,
                                    "s": prior.id,
                                    "n": n,
                                    "ids": record.chunk_ids,
                                    "e": json.dumps(excerpts),
                                },
                            )
                            return str(prior.id)
                        section_id = db.execute(
                            text("""insert into pack_sections(pack_id,kind,ordinal,title,body,chunk_ids,source_fingerprint,prompt_version,excerpts,notes)
                            values(:p,:kind,:n,:title,:body,:ids,:fingerprint,'phase4-v1',cast(:excerpts as jsonb),cast(:notes as jsonb)) returning id"""),
                            {
                                "p": pack_id,
                                "kind": kind,
                                "n": n,
                                "title": record.title,
                                "body": record.body,
                                "ids": record.chunk_ids,
                                "fingerprint": fingerprint(units),
                                "excerpts": json.dumps(excerpts),
                                "notes": json.dumps(notes, default=str)
                                if notes is not None
                                else None,
                            },
                        ).scalar_one()
                        db.execute(
                            text(
                                "update pack_sections set model_version=:m,generation_settings=cast(:opts as jsonb) where id=:s"
                            ),
                            {
                                "m": model_version(),
                                "opts": json.dumps(pack.settings),
                                "s": section_id,
                            },
                        )
                        db.execute(
                            text(
                                "insert into section_deps select :s,unnest(cast(:hashes as text[])) on conflict do nothing"
                            ),
                            {
                                "s": section_id,
                                "hashes": [digest(u["text"]) for u in units],
                            },
                        )
                        return str(section_id)

                    used_refs = set()
                    measured = (
                        db.execute(
                            text("""select t.name,count(distinct q.paper_id) as papers,
                            (select count(*) from papers p join documents d on d.id=p.document_id and d.owner_id=p.owner_id and d.deleted_at is null where p.owner_id=t.owner_id and p.collection_id=t.collection_id) as total
                            from topics t left join paper_questions q on q.topic_id=t.id and q.owner_id=t.owner_id
                            where t.owner_id=:o and t.collection_id=:c group by t.id"""),
                            {"o": owner, "c": pack.collection_id},
                        )
                        .mappings()
                        .all()
                        if pack.collection_id
                        else []
                    )
                    paper_freq = {
                        r["name"]: (int(r["papers"]), int(r["total"]))
                        for r in measured
                        if r["total"]
                    }
                    for title, units in groups(snapshot):
                        sig = signature(title, units, pack.settings)
                        cached = db.scalar(
                            text(
                                "select result from chapter_outputs where signature=:sig and pack_id in (:p,:parent) limit 1"
                            ),
                            args | {"sig": sig, "parent": pack.parent_id},
                        )
                        if cached:
                            result = Generated.model_validate(cached)
                            if sig in prior_units:
                                reused_units[tuple(u["id"] for u in units)] = (
                                    prior_units[sig]
                                )
                        else:
                            result = generate_unit(title, units)
                        db.execute(
                            text(
                                "insert into chapter_outputs values(:p,:sig,cast(:r as jsonb)) on conflict do nothing"
                            ),
                            args | {"sig": sig, "r": result.model_dump_json()},
                        )
                        chapter_notes = notes_for_unit(
                            title, units, paper_freq=paper_freq
                        )
                        section_id = save(
                            "chapter_summary",
                            title,
                            result.summary,
                            units,
                            notes=chapter_notes,
                        )
                        generated.append((title, units, result, section_id))
                        db.commit()
                    if not generated:
                        raise ValueError("No indexed source passages")
                    # Reduce chapter summaries in bounded groups, with the original citations retained.
                    all_units = [u for _, units, _, _ in generated for u in units]
                    ordered = [
                        tuple(u["id"] for u in units) for _, units, _, _ in generated
                    ]
                    if all(key in reused_units for key in ordered):
                        reused_units[tuple(u["id"] for u in all_units)] = [
                            i for key in ordered for i in reused_units[key]
                        ]
                    summaries = "\n\n".join(
                        title + ": " + result.summary
                        for title, _, result, _ in generated
                    )
                    save(
                        "overview_short",
                        "Short overview",
                        "\n".join(result.summary for _, _, result, _ in generated[:5]),
                        all_units,
                    )
                    save("overview_detailed", "Detailed overview", summaries, all_units)
                    db.commit()
                    for field in (
                        "definitions",
                        "formulas",
                        "examples",
                        "derivations",
                        "concepts",
                        "takeaways",
                        "notes",
                    ):
                        for title, units, result, _ in generated:
                            values = getattr(result, field)
                            if values:
                                save(
                                    field,
                                    title + " — " + field.title(),
                                    "\n".join(values),
                                    units,
                                )
                        db.commit()
                    seen = set()
                    for title, units, result, _ in generated:
                        for raw in result.flashcards:
                            try:
                                card = Flashcard.model_validate(
                                    raw | {"chunk_ids": [UUID(u["id"]) for u in units]}
                                )
                            except Exception:
                                continue
                            key = " ".join(card.question.lower().split())
                            if key in seen:
                                continue
                            seen.add(key)
                            db.execute(
                                text("""insert into flashcards(owner_id,pack_id,question,answer,chunk_ids,difficulty,excerpts)
                                values(:o,:p,:q,:a,:ids,:difficulty,cast(:excerpts as jsonb))"""),
                                args
                                | {
                                    "q": card.question,
                                    "a": card.answer,
                                    "ids": card.chunk_ids,
                                    "difficulty": card.difficulty,
                                    "excerpts": json.dumps([u["text"] for u in units]),
                                },
                            )
                    db.commit()
                    priorities = []
                    measured = []
                    if pack.collection_id:
                        measured = (
                            db.execute(
                                text("""select t.name,count(distinct q.paper_id) as papers,
                            (select count(*) from papers p join documents d on d.id=p.document_id and d.owner_id=p.owner_id and d.deleted_at is null where p.owner_id=t.owner_id and p.collection_id=t.collection_id) as total
                            from topics t left join paper_questions q on q.topic_id=t.id and q.owner_id=t.owner_id
                            where t.owner_id=:o and t.collection_id=:c group by t.id"""),
                                {"o": owner, "c": pack.collection_id},
                            )
                            .mappings()
                            .all()
                        )
                    for title, units, result, section_id in generated:
                        matched = [
                            m
                            for m in measured
                            if m["name"].casefold() in title.casefold()
                        ]
                        explicit = any(
                            u.get("chapter") or u.get("section") for u in units
                        )
                        if matched and matched[0]["total"]:
                            count, total = matched[0]["papers"], matched[0]["total"]
                            level = (
                                "High"
                                if count >= 3 and count / total >= 0.75
                                else "Medium"
                                if count >= 2
                                else "Low"
                            )
                            reason = f"This topic appeared in {count} of {total} recorded papers."
                        elif len(units) >= 3:
                            level, reason = (
                                "High",
                                "This topic spans at least three source passages.",
                            )
                        elif explicit:
                            level, reason = (
                                "Medium",
                                "The source gives this topic its own heading.",
                            )
                        else:
                            level, reason = (
                                "Low",
                                "The source contains a short passage without a distinct topic heading.",
                            )
                        priority_id = save(
                            "priorities", title, level + " — " + reason, units
                        )
                        priorities.append((title, section_id, priority_id, level))
                    priorities.sort(
                        key=lambda item: {"High": 0, "Medium": 1, "Low": 2}[item[3]]
                    )
                    db.commit()
                    for minutes, entries in (
                        (5, priorities[:3]),
                        (15, priorities[:8]),
                        (30, priorities),
                    ):
                        body = "\n".join(
                            str(i + 1) + ". " + title + " (section " + sid + ")"
                            for i, (title, sid, _, _) in enumerate(entries)
                        )
                        if minutes == 15:
                            body += (
                                "\nReview any definitions, formulas and examples below."
                            )
                        if minutes == 30:
                            body += "\nReview flashcards and practise recalling the source material."
                        # Paths refer to sections and therefore carry the same evidence.
                        save(
                            "paths",
                            str(minutes) + " minute revision path",
                            body,
                            all_units,
                        )
                    if pack.parent_id:
                        copy_annotations(db, pack, previous)
                        flipped = db.execute(
                            text(
                                "update packs set current_revision_id=:p where id=:root and current_revision_id=:parent"
                            ),
                            args | {"root": pack.root_id, "parent": pack.parent_id},
                        )
                        if not flipped.rowcount:
                            raise ValueError("Another revision was published first")
                    db.execute(
                        text(
                            "update packs set current_revision_id=:p,status='ready',updated_at=now() where id=:p and owner_id=:o"
                        ),
                        args,
                    )
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    db.execute(
                        text(
                            "update packs set status='failed',error=:e,updated_at=now() where id=:p and owner_id=:o"
                        ),
                        args | {"e": str(exc)[:300]},
                    )
                    db.commit()
                    raise
        finally:
            conn.execute(
                text("select pg_advisory_unlock(hashtextextended(:p,1))"), args
            )
            conn.commit()


def copy_annotations(db, pack, previous):
    parent = db.execute(
        text("select source_snapshot from packs where id=:id"), {"id": pack.parent_id}
    ).scalar_one()
    by_text = {
        (u.get("document_id") or u["document_title"], u["text"]): u
        for u in pack.source_snapshot
    }
    mapped = {
        u["id"]: by_text.get((u.get("document_id") or u["document_title"], u["text"]))
        for u in parent
    }

    def remap(ids):
        units = [mapped.get(str(i)) for i in ids]
        return [UUID(u["id"]) for u in units] if all(units) else []

    for s in previous:
        if s.kind == "saved_answer" and (ids := remap(s.chunk_ids)):
            db.execute(
                text(
                    "insert into section_refs values(:p,:s,:n,:ids,cast(:e as jsonb))"
                ),
                {
                    "p": pack.id,
                    "s": s.id,
                    "n": s.ordinal,
                    "ids": ids,
                    "e": json.dumps(s.excerpts),
                },
            )
    for c in db.execute(
        text("select * from flashcards where pack_id=:p and owner_id=:o"),
        {"p": pack.parent_id, "o": pack.owner_id},
    ).mappings():
        ids = remap(c.chunk_ids)
        if ids:
            params = dict(
                p=pack.id,
                o=pack.owner_id,
                q=c.question,
                a=c.answer,
                ids=ids,
                state=c.state,
                d=c.difficulty,
                e=json.dumps(c.excerpts),
            )
            updated = db.execute(
                text(
                    "update flashcards set state=:state where pack_id=:p and owner_id=:o and question=:q and answer=:a and chunk_ids=:ids"
                ),
                params,
            )
            if not updated.rowcount:
                db.execute(
                    text(
                        "insert into flashcards(pack_id,owner_id,question,answer,chunk_ids,state,difficulty,excerpts) values(:p,:o,:q,:a,:ids,:state,:d,cast(:e as jsonb))"
                    ),
                    params,
                )


@app.task(acks_late=True)
def build_pack(owner, pack_id):
    build(owner, pack_id)


@app.task
def reconcile_packs():
    with Session() as db:
        rows = db.execute(
            text("""select owner_id,id from packs where
            (status='queued' and updated_at < now()-interval '1 minute' or status='running')
            and pg_try_advisory_xact_lock(hashtextextended(id::text,1))""")
        ).all()
    for owner, pack_id in rows:
        build_pack.delay(str(owner), str(pack_id))
