from celery import Celery
from app.settings import settings

app = Celery("study", broker=settings.redis_url)
app.conf.imports = ("worker.ingest",)
app.conf.beat_schedule = {"recover-ingestion": {"task": "worker.ingest.reconcile", "schedule": 60.0}}
