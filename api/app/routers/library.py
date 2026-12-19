import hashlib
import io
import os
import zipfile
from PIL import Image, UnidentifiedImageError
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from kombu.exceptions import OperationalError
from app.db import get_db
from app.deps import current_user, csrf_guard
from app.ingestion import decode_text
from app.ratelimit import limit as rate_limit
from app.settings import settings
from worker.ingest import process_version

router = APIRouter(dependencies=[Depends(csrf_guard)])
types = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
links = {
    "tags": ("document_tags", "tag_id"),
    "collections": ("collection_documents", "collection_id"),
}
Kind = Literal["folders", "tags", "collections"]


def execute(db, sql, **params):
    return db.execute(text(sql), params)


def locked(db, user):
    execute(db, "select pg_advisory_xact_lock_shared(9081701)")
    execute(db, "select id from users where id=:o for update", o=user.id)


def require(db, kind, id, user):
    live = " and deleted_at is null" if kind == "documents" else ""
    row = (
        execute(
            db,
            f"select * from {kind} where id=:id and owner_id=:o" + live,
            id=id,
            o=user.id,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Resource unavailable")
    return row


def enqueue(owner, version):
    try:
        process_version.apply_async(args=[str(owner), str(version)], retry=False)
    except OperationalError:
        pass  # Beat will recover the committed queued version.


def validate(data, ext):
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".txt":
        try:
            return "\0" not in decode_text(data)
        except (UnicodeError, ValueError):
            return False
    if ext in (".png", ".jpg", ".jpeg"):
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > 40000000 or image.format != (
                    "PNG" if ext == ".png" else "JPEG"
                ):
                    return False
                image.verify()
                return True
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {"word/document.xml", "[Content_Types].xml"} <= set(
                archive.namelist()
            ) and sum(f.file_size for f in archive.infolist()) <= 150 * 1024**2
    except zipfile.BadZipFile:
        return False


@router.post("/documents", status_code=202)
def upload(file: UploadFile, user=Depends(current_user), db=Depends(get_db)):
    rate_limit("upload-user", str(user.id), 30, 60)
    filename = Path((file.filename or "").replace("\\", "/")).name
    ext = Path(filename).suffix.lower()
    if ext not in types or (file.content_type or "").split(";")[0] not in (
        types[ext],
        "application/octet-stream",
    ):
        raise HTTPException(415, "Unsupported file type")
    limit = settings.max_upload_mb * 1024**2
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "File too large")
    if not data or not validate(data, ext):
        msg = (
            "Text file contains invalid binary data or unsupported encoding"
            if ext == ".txt" and data
            else "File content does not match its type"
        )
        raise HTTPException(415, msg)
    sha = hashlib.sha256(data).hexdigest()
    path = Path(settings.file_root) / str(user.id) / (sha + ext)
    locked(db, user)
    from app.ops import reserve
    reserve(db,user.id,"uploads",1)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, path)
    doc = execute(
        db,
        "insert into documents(owner_id,title,filename,mime) values(:o,:t,:f,:m) returning id",
        o=user.id,
        t=Path(filename).stem,
        f=filename,
        m=types[ext],
    ).scalar_one()
    version = execute(
        db,
        "insert into document_versions(document_id,owner_id,status,sha256,storage_path) values(:d,:o,'queued',:s,:p) returning id",
        d=doc,
        o=user.id,
        s=sha,
        p=str(path),
    ).scalar_one()
    db.commit()
    enqueue(user.id, version)
    return dict(document_id=doc, version_id=version, status="queued")


base = """select d.id,d.title,d.filename,d.mime,d.folder_id,d.created_at,d.current_version_id,v.id as version_id,v.status,v.error,v.ocr_pages,
    array(select tag_id from document_tags where document_id=d.id) as tags,
    array(select collection_id from collection_documents where document_id=d.id) as collections
    from documents d join lateral (select * from document_versions where document_id=d.id and owner_id=d.owner_id
    order by version_no desc limit 1) v on true where d.owner_id=:o and d.deleted_at is null"""


@router.get("/documents")
def listing(
    q: str = "",
    sort: Literal["title", "date"] = "date",
    order: Literal["asc", "desc"] = "desc",
    folder_id: UUID | None = None,
    tag: UUID | None = None,
    collection_id: UUID | None = None,
    status: Literal["queued", "processing", "ready", "failed", "needs_review"]
    | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    user=Depends(current_user),
    db=Depends(get_db),
):
    sql = base
    params = {"o": user.id}
    for value, key, clause in [
        (q, "q", "d.title ilike '%' || :q || '%'"),
        (folder_id, "f", "d.folder_id=:f"),
        (status, "s", "v.status=:s"),
        (
            tag,
            "t",
            "exists(select 1 from document_tags where document_id=d.id and tag_id=:t)",
        ),
        (
            collection_id,
            "c",
            "exists(select 1 from collection_documents where document_id=d.id and collection_id=:c)",
        ),
    ]:
        if value:
            sql += " and " + clause
            params[key] = value
    column = "d.title" if sort == "title" else "d.created_at"
    params.update(limit=limit, offset=offset)
    return (
        execute(
            db,
            sql + f" order by {column} {order},d.id limit :limit offset :offset",
            **params,
        )
        .mappings()
        .all()
    )


@router.get("/documents/{id}")
def metadata(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    require(db, "documents", id, user)
    return execute(db, base + " and d.id=:id", id=id, o=user.id).mappings().one()


@router.get("/documents/{id}/file")
def download(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    doc = require(db, "documents", id, user)
    path = execute(
        db,
        "select storage_path from document_versions where document_id=:d and owner_id=:o order by (id=:current) desc, version_no desc limit 1",
        d=id,
        o=user.id,
        current=doc.current_version_id,
    ).scalar_one()
    return FileResponse(
        path,
        media_type=doc.mime,
        filename=doc.filename,
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.get("/documents/{id}/preview")
def preview(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    doc = require(db, "documents", id, user)
    return (
        execute(
            db,
            "select text,locator,chapter,section from chunks where owner_id=:o and document_id=:d and version_id=:v order by ordinal limit 30",
            o=user.id,
            d=id,
            v=doc.current_version_id,
        )
        .mappings()
        .all()
    )


@router.post("/documents/{id}/retry", status_code=202)
def retry(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    require(db, "documents", id, user)
    version = execute(
        db,
        "update document_versions set status='queued',updated_at=now(),error=null where document_id=:d and owner_id=:o and status='failed' returning id",
        d=id,
        o=user.id,
    ).scalar_one_or_none()
    if not version:
        raise HTTPException(409, "Only failed uploads can be retried")
    db.commit()
    enqueue(user.id, version)
    return {"version_id": version, "status": "queued"}


@router.delete("/documents/{id}", status_code=204)
def remove(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    require(db, "documents", id, user)
    execute(
        db,
        "update documents set deleted_at=now(),current_version_id=null where id=:d and owner_id=:o",
        d=id,
        o=user.id,
    )
    execute(
        db, "delete from chunks where document_id=:d and owner_id=:o", d=id, o=user.id
    )
    execute(
        db,
        "delete from ocr_pages where owner_id=:o and version_id in (select id from document_versions where document_id=:d and owner_id=:o)",
        o=user.id,
        d=id,
    )
    paths = (
        execute(
            db,
            "select storage_path from document_versions where document_id=:d and owner_id=:o",
            d=id,
            o=user.id,
        )
        .scalars()
        .all()
    )
    db.commit()
    # Serialize blob cleanup with uploads of the same content.
    locked(db, user)
    for path in paths:
        shared = execute(
            db,
            "select 1 from document_versions v join documents d on v.document_id=d.id where v.storage_path=:p and d.owner_id=:o and d.deleted_at is null limit 1",
            p=path,
            o=user.id,
        ).first()
        if not shared:
            Path(path).unlink(missing_ok=True)
    db.commit()


class Assignment(BaseModel):
    folder_id: UUID | None = None
    tags: list[UUID] | None = None
    collections: list[UUID] | None = None


@router.patch("/documents/{id}")
def assign(id: UUID, body: Assignment, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    require(db, "documents", id, user)
    if "folder_id" in body.model_fields_set:
        if body.folder_id:
            require(db, "folders", body.folder_id, user)
        execute(
            db,
            "update documents set folder_id=:f where id=:d and owner_id=:o",
            d=id,
            f=body.folder_id,
            o=user.id,
        )
    for kind, (table, field) in links.items():
        ids = getattr(body, kind)
        if ids is not None:
            execute(db, f"delete from {table} where document_id=:d", d=id)
            for item in set(ids):
                require(db, kind, item, user)
                execute(
                    db,
                    f"insert into {table}(document_id,{field}) values(:d,:i)",
                    d=id,
                    i=item,
                )
    db.commit()
    return {"ok": True}


class Group(BaseModel):
    name: str = Field(min_length=1, max_length=160, pattern=r"\S")
    parent_id: UUID | None = None


class Members(BaseModel):
    document_ids: list[UUID]


@router.put("/collections/{id}/documents")
def members(id: UUID, body: Members, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    require(db, "collections", id, user)
    execute(db, "delete from collection_documents where collection_id=:i", i=id)
    for doc in set(body.document_ids):
        require(db, "documents", doc, user)
        execute(db, "insert into collection_documents values(:d,:i)", d=doc, i=id)
    db.commit()
    return {"ok": True}


@router.get("/{kind}")
def groups(kind: Kind, user=Depends(current_user), db=Depends(get_db)):
    return (
        execute(
            db, f"select * from {kind} where owner_id=:o order by name,id", o=user.id
        )
        .mappings()
        .all()
    )


@router.get("/{kind}/{id}")
def group(kind: Kind, id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return require(db, kind, id, user)


@router.post("/{kind}", status_code=201)
def create(kind: Kind, body: Group, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    if body.parent_id:
        if kind != "folders":
            raise HTTPException(422, "Only folders have parents")
        require(db, "folders", body.parent_id, user)
    columns, values = (",parent_id", ",:parent") if kind == "folders" else ("", "")
    row = (
        execute(
            db,
            f"insert into {kind}(owner_id,name{columns}) values(:o,:n{values}) returning *",
            o=user.id,
            n=body.name.strip(),
            parent=body.parent_id,
        )
        .mappings()
        .one()
    )
    db.commit()
    return row


@router.put("/{kind}/{id}")
def rename(
    kind: Kind, id: UUID, body: Group, user=Depends(current_user), db=Depends(get_db)
):
    locked(db, user)
    require(db, kind, id, user)
    if "parent_id" in body.model_fields_set:
        if kind != "folders":
            raise HTTPException(422, "Only folders have parents")
        parent = body.parent_id
        while parent:
            if parent == id:
                raise HTTPException(422, "Folder cycle")
            parent = require(db, "folders", parent, user).parent_id
        execute(
            db,
            "update folders set parent_id=:p where id=:i and owner_id=:o",
            p=body.parent_id,
            i=id,
            o=user.id,
        )
    execute(
        db,
        f"update {kind} set name=:n where id=:i and owner_id=:o",
        n=body.name.strip(),
        i=id,
        o=user.id,
    )
    db.commit()
    return {"ok": True}


@router.delete("/{kind}/{id}", status_code=204)
def delete_group(kind: Kind, id: UUID, user=Depends(current_user), db=Depends(get_db)):
    locked(db, user)
    require(db, kind, id, user)
    execute(db, f"delete from {kind} where id=:i and owner_id=:o", i=id, o=user.id)
    db.commit()
