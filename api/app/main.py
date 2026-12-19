import secrets
from uuid import UUID
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from .access import owned_workspace
from .db import get_db
from .deps import current_user, csrf_guard
from .models.user import User, Workspace
from .ratelimit import limit
from .security import decode_claims, hasher, issue, matches
from .settings import settings

from app.ops import configure
app = FastAPI(title="Study Chatbot")
configure(app)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)


def identity(user):
    return {"id": user.id, "email": user.email}


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def session_response(response, user):
    flags = dict(
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_ttl_min * 60,
        path="/",
    )
    response.set_cookie("session", issue(user.id), httponly=True, **flags)
    response.set_cookie("csrf", secrets.token_urlsafe(32), **flags)
    return identity(user)


@app.get("/auth/csrf")
def csrf(response: Response):
    response.set_cookie(
        "csrf",
        secrets.token_urlsafe(32),
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_ttl_min * 60,
        path="/",
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {"ok": True}


@app.post("/auth/register", status_code=201)
def register(
    body: Credentials,
    request: Request,
    response: Response,
    csrf=Depends(csrf_guard),
    db=Depends(get_db),
):
    limit("register-ip", client_ip(request), 5, 3600)
    user = User(email=body.email.lower(), password_hash=hasher.hash(body.password))
    try:
        db.add(user)
        db.flush()
        db.add(Workspace(owner_id=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
    return session_response(response, user)


@app.post("/auth/login")
def login(
    body: Credentials,
    request: Request,
    response: Response,
    csrf=Depends(csrf_guard),
    db=Depends(get_db),
):
    limit("login-ip", client_ip(request), 20, 60)
    limit("login-email", body.email.lower(), 10, 300)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not matches(body.password, user.password_hash if user else None):
        raise HTTPException(401, "Invalid email or password")
    return session_response(response, user)


@app.get("/auth/me")
def me(user=Depends(current_user)):
    return identity(user)


@app.post("/auth/logout")
def logout(
    request: Request,
    response: Response,
    user=Depends(current_user),
    csrf=Depends(csrf_guard),
    db=Depends(get_db),
):
    try:
        claims = decode_claims(request.cookies.get("session", ""))
        db.execute(
            text(
                """insert into revoked_sessions(jti,expires_at)
                values(:j,to_timestamp(:e)) on conflict(jti) do nothing"""
            ),
            {"j": claims["jti"], "e": claims["exp"]},
        )
        db.commit()
    except (jwt.InvalidTokenError, ValueError, KeyError):
        db.rollback()
    for key in ("session", "csrf"):
        response.delete_cookie(key, path="/", secure=settings.cookie_secure)
    return {"ok": True}


@app.get("/me/dashboard")
def dashboard(user=Depends(current_user), db=Depends(get_db)):
    return dict(
        workspace_id=owned_workspace(db, user).id,
        recent_uploads=library.listing(user=user, db=db)[:5],
        saved_content=packs.list_packs(user=user, db=db)[:5]
        + research.notes(user=user, db=db)[:5]
        + research.bookmarks(user=user, db=db)[:5],
        study_activity=practice.attempts(user=user, db=db)[:5],
    )


@app.get("/workspaces/{workspace_id}")
def workspace(workspace_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return {"id": owned_workspace(db, user, workspace_id).id}


from app.routers import chat, library, ocr, packs, practice, research, visual, voice, sites

app.include_router(chat.router)
app.include_router(packs.router)
app.include_router(practice.router)
app.include_router(research.router)
app.include_router(ocr.router)
app.include_router(visual.router)
app.include_router(voice.router)
app.include_router(sites.router)
app.include_router(library.router)
