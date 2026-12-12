import json
from uuid import UUID
from sqlalchemy import text
from app.db import engine, Session
from app.pack_generation import fingerprint, generate_unit, groups, validated_section
from app.pack_schemas import Flashcard
from worker.app import app


def build(owner, pack_id):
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
                db.commit()
                try:
                    generated = []
                    ordinals = {}

                    def save(kind, title, body, units):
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
                        section_id = db.execute(
                            text("""insert into pack_sections(pack_id,kind,ordinal,title,body,chunk_ids,source_fingerprint,prompt_version,excerpts)
                            values(:p,:kind,:n,:title,:body,:ids,:fingerprint,'phase4-v1',cast(:excerpts as jsonb)) returning id"""),
                            {
                                "p": pack_id,
                                "kind": kind,
                                "n": n,
                                "title": record.title,
                                "body": record.body,
                                "ids": record.chunk_ids,
                                "fingerprint": fingerprint(units),
                                "excerpts": json.dumps(excerpts),
                            },
                        ).scalar_one()
                        return str(section_id)

                    for title, units in groups(snapshot):
                        result = generate_unit(title, units)
                        section_id = save(
                            "chapter_summary", title, result.summary, units
                        )
                        generated.append((title, units, result, section_id))
                        db.commit()
                    if not generated:
                        raise ValueError("No indexed source passages")
                    # Reduce chapter summaries in bounded groups, with the original citations retained.
                    all_units = [u for _, units, _, _ in generated for u in units]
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
                    db.execute(
                        text(
                            "update packs set status='ready',updated_at=now() where id=:p and owner_id=:o"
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


@app.task(acks_late=True)
def build_pack(owner, pack_id):
    build(owner, pack_id)


@app.task
def reconcile_packs():
    with Session() as db:
        rows = db.execute(
            text(
                "select owner_id,id from packs where (status='queued' and updated_at<now()-interval '2 minutes') or (status='running' and updated_at<now()-interval '15 minutes')"
            )
        )
        for owner, pack_id in rows:
            build_pack.delay(str(owner), str(pack_id))
