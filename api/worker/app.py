from celery import Celery
from app.settings import settings

app = Celery("study", broker=settings.redis_url)
app.conf.imports = ("worker.ingest", "worker.packs", "worker.audio", "worker.sessions")
app.conf.task_routes = {"worker.ingest.process_version": {"queue": "ingest"}}
app.conf.beat_schedule = {
    "recover-audio": {"task": "worker.audio.reconcile", "schedule": 60.0},
    "recover-ingestion": {"task": "worker.ingest.reconcile", "schedule": 60.0},
    "recover-packs": {"task": "worker.packs.reconcile_packs", "schedule": 60.0},
    "prune-revoked-sessions": {"task": "worker.sessions.prune", "schedule": 86400.0},
}
