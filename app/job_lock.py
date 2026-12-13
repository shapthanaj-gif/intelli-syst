"""Exclusive per-job execution across PostgreSQL workers; no lease expiry while connected."""
from contextlib import contextmanager
from sqlalchemy import text
from app.database.session import get_engine

@contextmanager
def job_lock(rid):
    engine=get_engine()
    if engine.dialect.name!='postgresql':
        # Local single-process development only; never use SQLite with multiple workers.
        yield True
        return
    with engine.connect() as conn:
        acquired=conn.execute(text('SELECT pg_try_advisory_lock(hashtextextended(:key,0))'),{'key':'axio-job:'+rid}).scalar_one()
        conn.commit()
        try:yield acquired
        finally:
            if acquired:
                conn.execute(text('SELECT pg_advisory_unlock(hashtextextended(:key,0))'),{'key':'axio-job:'+rid});conn.commit()
