"""Atomic budget reservations. Reserve before model calls, including failed attempts."""
from sqlalchemy import update
from app.database.session import get_db_session
from app.database.models import ResearchUsageRow


def reserve(rid,scope,amount,limit):
    if amount<=0 or amount>limit:return False
    with get_db_session() as db:
        values=dict(scope_id=scope,research_id=rid,reserved_tokens=0)
        if db.bind.dialect.name=='postgresql':
            from sqlalchemy.dialects.postgresql import insert
        elif db.bind.dialect.name=='sqlite':
            from sqlalchemy.dialects.sqlite import insert
        else:raise RuntimeError('Unsupported budget database')
        db.execute(insert(ResearchUsageRow).values(**values).on_conflict_do_nothing(index_elements=['scope_id']))
        n=db.execute(update(ResearchUsageRow).where(ResearchUsageRow.scope_id==scope,ResearchUsageRow.research_id==rid,ResearchUsageRow.reserved_tokens<=limit-amount).values(reserved_tokens=ResearchUsageRow.reserved_tokens+amount)).rowcount
        return n==1


def reconcile(rid, scope, reserved, actual):
    """Settle a completed call atomically; unknown usage remains reserved.

    Actual usage may exceed the estimate; record the full charge so future
    reservations fail closed. No schema migration is required.
    """
    if type(actual) is not int or actual < 0 or reserved <= 0:
        raise ValueError('Invalid token settlement')
    with get_db_session() as db:
        n = db.execute(update(ResearchUsageRow).where(
            ResearchUsageRow.scope_id == scope,
            ResearchUsageRow.research_id == rid,
            ResearchUsageRow.reserved_tokens >= reserved
        ).values(reserved_tokens=ResearchUsageRow.reserved_tokens + actual - reserved)).rowcount
        if n != 1:
            raise RuntimeError('Token settlement failed')
