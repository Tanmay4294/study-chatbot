import hmac
import jwt
from fastapi import Depends, HTTPException, Request
from .db import get_db
from .models.user import User
from .security import subject

def current_user(request: Request, db=Depends(get_db)):
    try:
        user = db.get(User, subject(request.cookies.get("session", "")))
    except (jwt.InvalidTokenError, ValueError):
        user = None
    if user is None:
        raise HTTPException(401, "Sign in required")
    return user

def csrf_guard(request: Request):
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie = request.cookies.get("csrf", "")
    header = request.headers.get("x-csrf-token", "")
    if not cookie or not hmac.compare_digest(cookie.encode(), header.encode()):
        raise HTTPException(403, "CSRF check failed")

