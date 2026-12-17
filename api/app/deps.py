import hmac
import time
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import text

from .db import get_db
from .models.user import User
from .security import decode_claims, issue
from .settings import settings


def current_user(request: Request, response: Response, db=Depends(get_db)):
    token = request.cookies.get("session", "")
    try:
        claims = decode_claims(token)
        user = db.get(User, UUID(claims["sub"]))
        revoked = db.scalar(
            text("select 1 from revoked_sessions where jti=:j"),
            {"j": claims["jti"]},
        )
    except (jwt.InvalidTokenError, ValueError, KeyError):
        user, revoked = None, True
    if user is None or revoked:
        raise HTTPException(401, "Sign in required")
    if time.time() - claims["iat"] > settings.access_ttl_min * 30:
        flags = dict(
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=settings.access_ttl_min * 60,
            path="/",
        )
        response.set_cookie(
            "session", issue(user.id, claims["jti"]), httponly=True, **flags
        )
        csrf = request.cookies.get("csrf")
        if csrf:
            response.set_cookie("csrf", csrf, **flags)
    return user


def csrf_guard(request: Request):
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie = request.cookies.get("csrf", "")
    header = request.headers.get("x-csrf-token", "")
    if not cookie or not hmac.compare_digest(cookie.encode(), header.encode()):
        raise HTTPException(403, "CSRF check failed")
