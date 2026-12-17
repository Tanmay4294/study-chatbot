import pytest
import redis

from app.settings import settings


@pytest.fixture(autouse=True)
def clear_rate_limits():
    client = redis.Redis.from_url(settings.redis_url)

    def clear():
        keys = list(client.scan_iter("rl:*"))
        if keys:
            client.delete(*keys)

    try:
        clear()
    except redis.RedisError:
        pass
    yield
    try:
        clear()
    except redis.RedisError:
        pass
