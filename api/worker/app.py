from celery import Celery
from app.settings import settings

app = Celery("study", broker=settings.redis_url)
