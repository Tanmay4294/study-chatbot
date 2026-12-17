import time
import uuid
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from .settings import settings

hasher = PasswordHasher()
dummy = hasher.hash(uuid.uuid4().hex)

def matches(password, stored):
    try:
        return hasher.verify(stored or dummy, password) and stored is not None
    except VerificationError:
        return False

def issue(user_id, jti=None):
    now = int(time.time())
    claims = dict(sub=str(user_id), iat=now, exp=now + 60 * settings.access_ttl_min,
                  iss=settings.jwt_issuer, aud=settings.jwt_audience, jti=str(jti or uuid.uuid4()))
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256")

def decode_claims(token):
    return jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
        audience=settings.jwt_audience, issuer=settings.jwt_issuer,
        options={"require": ["sub", "exp", "aud", "iss", "iat", "jti"]})

def subject(token):
    return uuid.UUID(decode_claims(token)["sub"])
