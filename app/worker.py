import asyncio
from datetime import datetime,timezone
from celery import Celery
from sqlalchemy import update,select
from app.config.settings import get_settings
from app.database.models import ResearchJobRow
from app.database.session import get_db_session,reset_db_engine
from app.cache.client import reset_cache_backend
from app.research_service import run_job,regenerate_report
from app.job_lock import job_lock
cfg=get_settings()
celery=Celery('research',broker=cfg.celery_broker_url,backend=cfg.celery_result_backend)
celery.conf.update(task_acks_late=True,worker_prefetch_multiplier=1,task_serializer='json',accept_content=['json'],task_soft_time_limit=cfg.budgets.max_execution_seconds+20,task_time_limit=cfg.budgets.max_execution_seconds+40,task_reject_on_worker_lost=True,broker_transport_options={'visibility_timeout':3600})

def publish_job(rid,payload):
    research_task.apply_async(args=[rid,payload],task_id=rid)
    with get_db_session() as db:
        db.execute(update(ResearchJobRow).where(ResearchJobRow.research_id==rid).values(dispatched_at=datetime.now(timezone.utc)))

@celery.task(name='research.execute')
def research_task(rid,payload):
    reset_db_engine()
    with job_lock(rid) as acquired:
        if not acquired:return {'status':'already_active'}
        with get_db_session() as db:
            n=db.execute(update(ResearchJobRow).where(ResearchJobRow.research_id==rid,ResearchJobRow.status=='queued').values(status='running')).rowcount
        if not n:return {'status':'not_queued'}
        reset_cache_backend();asyncio.run(run_job(rid,payload));return {'research_id':rid}

@celery.task(name='research.regenerate_report')
def report_task(rid,payload,request_id):
    reset_db_engine();reset_cache_backend()
    with job_lock(rid) as acquired:
        if not acquired:return {'status':'already_active'}
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid).with_for_update());phases=dict(j.phases_json or {}) if j else {};p=phases.get('6',{})
            if not j or p.get('status')!='queued' or p.get('report_request_id')!=request_id:return {'status':'not_queued'}
            phases['6']={**p,'status':'dispatching'};j.phases_json=phases
        asyncio.run(regenerate_report(rid,payload,request_id));return {'research_id':rid}
