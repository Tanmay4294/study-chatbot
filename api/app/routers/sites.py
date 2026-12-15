import base64
import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from app.db import get_db
from app.deps import current_user, csrf_guard
from app.ops import reserve
from app.sites import SiteSpec, build_site, CSP
from app.routers.visual import render_diagram

router = APIRouter(prefix="/sites", dependencies=[Depends(csrf_guard)])
FIELDS = "c.id,c.document_id,c.text,c.chapter,c.section,d.title"


@router.post("/answers/{message_id}/diagram")
def diagram(message_id: int, user=Depends(current_user), db=Depends(get_db)):
    msg = (
        db.execute(
            text(
                "select content,claims,notes from messages where id=:m and owner_id=:o and role='assistant'"
            ),
            {"m": message_id, "o": user.id},
        )
        .mappings()
        .first()
    )
    if not msg:
        raise HTTPException(404, "Answer unavailable")
    blocks = list(msg.claims)
    for value in (msg.notes or {}).values():
        if isinstance(value, list):
            blocks.extend(value)
        elif isinstance(value, dict):
            blocks.append(value)
    ids = list(
        dict.fromkeys(
            UUID(i)
            for b in blocks
            if isinstance(b, dict)
            for i in b.get("chunk_ids", [])
        )
    )[:20]
    chunks = (
        db.execute(
            text(f"""select {FIELDS} from chunks c join documents d on d.id=c.document_id and d.owner_id=c.owner_id
        where c.owner_id=:o and d.deleted_at is null and c.id=any(cast(:ids as uuid[])) order by c.document_id,c.ordinal"""),
            {"o": user.id, "ids": ids},
        )
        .mappings()
        .all()
    )
    if not chunks:
        raise HTTPException(422, "This answer needs cited passages to build a diagram.")
    db.commit()
    graph, svg, outline = render_diagram(chunks, "mindmap", msg.content[:500])
    return {
        "svg": base64.b64encode(svg.encode()).decode(),
        "outline": outline,
        "edges": graph.model_dump(mode="json")["edges"],
    }


@router.post("", status_code=201)
def create(spec: SiteSpec, user=Depends(current_user), db=Depends(get_db)):
    owner = user.id
    chunks = (
        db.execute(
            text(f"""select {FIELDS},c.version_id from chunks c join documents d on d.current_version_id=c.version_id and d.owner_id=c.owner_id
        where c.owner_id=:o and d.id=:d and d.deleted_at is null order by c.ordinal limit 12"""),
            {"o": owner, "d": spec.document_id},
        )
        .mappings()
        .all()
    )
    if not chunks:
        raise HTTPException(404, "Indexed document unavailable")
    reserve(db, owner, "site_builds", 1)
    job = db.scalar(
        text("""insert into site_builds(owner_id,document_id,version_id,spec,status)
        values(:o,:d,:v,cast(:s as jsonb),'building') returning id"""),
        {
            "o": owner,
            "d": spec.document_id,
            "v": chunks[0].version_id,
            "s": spec.model_dump_json(),
        },
    )
    db.commit()
    try:
        html = build_site(spec, chunks[0].title, chunks)
        db.execute(
            text("update site_builds set status='ready',html=:h where id=:id"),
            {"id": job, "h": html},
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        message = (
            exc.detail
            if isinstance(exc, HTTPException)
            else "Study website generation failed."
        )
        if isinstance(exc, ValueError) and "external URL" in str(exc):
            message = "Study website contains an external URL."
        db.execute(
            text("update site_builds set status='failed',error=:e where id=:id"),
            {"id": job, "e": message},
        )
        db.commit()
        raise HTTPException(
            exc.status_code if isinstance(exc, HTTPException) else 422, message
        ) from exc
    return {"id": job}


@router.get("")
def history(user=Depends(current_user), db=Depends(get_db)):
    db.execute(
        text(
            """update site_builds set status='failed',error='Build interrupted' where owner_id=:o and status='building' and created_at<now()-interval '20 minutes'"""
        ),
        {"o": user.id},
    )
    db.commit()
    return (
        db.execute(
            text("""select b.id,b.spec,b.status,b.error,d.title,b.created_at from site_builds b join documents d on d.id=b.document_id
        where b.owner_id=:o order by b.created_at desc"""),
            {"o": user.id},
        )
        .mappings()
        .all()
    )


@router.get("/{id}/html")
def html_file(
    id: UUID, download: bool = False, user=Depends(current_user), db=Depends(get_db)
):
    html = db.scalar(
        text(
            "select html from site_builds where id=:id and owner_id=:o and status='ready'"
        ),
        {"id": id, "o": user.id},
    )
    if html is None:
        raise HTTPException(404, "Website unavailable")
    return Response(
        html,
        media_type="text/html",
        headers={
            "Content-Security-Policy": "sandbox allow-scripts; " + CSP,
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": ("attachment" if download else "inline")
            + f'; filename="study-{id}.html"',
        },
    )
