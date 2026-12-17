import logging

from sqlalchemy import text

from app.db import Session
from worker.app import app


@app.task
def prune():
    try:
        with Session() as db:
            db.execute(text("delete from revoked_sessions where expires_at < now()"))
            db.commit()
    except Exception:
        logging.getLogger(__name__).exception("Could not prune revoked sessions")
