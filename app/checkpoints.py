"""Durable phase boundaries. An interrupted phase can be replayed; completed boundaries are reused."""
from sqlalchemy import select
from app.database.session import get_db_session
from app.database.models import ResearchCheckpointRow


def load(rid):
    with get_db_session() as db:
        row=db.get(ResearchCheckpointRow,rid)
        return dict(row.state) if row else {}


def save(rid,state,db=None):
    if db is None:
        with get_db_session() as session:save(rid,state,session)
        return
    row=db.get(ResearchCheckpointRow,rid)
    if row:row.state=dict(state)
    else:db.add(ResearchCheckpointRow(research_id=rid,state=dict(state)))
