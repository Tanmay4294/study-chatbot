import redis
from fastapi import HTTPException

from app.settings import settings

r = redis.Redis.from_url(settings.redis_url)


def limit(name: str, ident: str, max_calls: int, window: int):
    key = f"rl:{name}:{ident}"
    n = r.incr(key)
    if n == 1:
        r.expire(key, window)
    if n > max_calls:
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
