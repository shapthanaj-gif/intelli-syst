"""Republishes durably accepted jobs that were not sent to the broker.
Atomic worker claim makes duplicate broker deliveries harmless. Interrupted running
jobs with checkpoints are retried at most twice, under the same advisory lock.
"""
import time,logging
from datetime import datetime,timedelta,timezone
from sqlalchemy import select,or_
from app.database.session import get_db_session
from app.database.models import ResearchJobRow,ResearchCheckpointRow
from app.job_lock import job_lock
from app.config.settings import get_settings
from app.worker import publish_job,report_task
log=logging.getLogger('dispatcher')

def dispatch_once():
    now=datetime.now(timezone.utc);cfg=get_settings()
    with get_db_session() as db:
        # Repair the DB/broker handoff if a publisher crashed before recording dispatch.
        jobs=[(j.research_id,j.constraints_json) for j in db.scalars(select(ResearchJobRow).where(ResearchJobRow.status=='queued',or_(ResearchJobRow.dispatched_at.is_(None),ResearchJobRow.dispatched_at<now-timedelta(minutes=30))).limit(100)) if j.constraints_json and j.constraints_json.get('topic')]
        stale=list(db.scalars(select(ResearchJobRow.research_id).where(ResearchJobRow.status.in_(['running','cancel_requested']),ResearchJobRow.updated_at<now-timedelta(seconds=cfg.budgets.max_execution_seconds+300))))
    for rid in stale:
        with job_lock(rid) as acquired:
            if not acquired:continue
            with get_db_session() as db:
                j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid).with_for_update())
                if not j or j.status not in ('running','cancel_requested'):continue
                cp=db.get(ResearchCheckpointRow,rid)
                state=dict(cp.state) if cp else {}
                if j.status=='running' and state and state.get('recoveries',0)<2:
                    state['recoveries']=state.get('recoveries',0)+1;cp.state=state
                    j.status='queued';j.current_stage='checkpoint_recovery';j.dispatched_at=None
                    jobs.append((rid,j.constraints_json))
                else:
                    j.status='cancelled' if j.status=='cancel_requested' else 'failed';j.current_stage='worker_interrupted';j.completed_at=now
    # Regeneration requests have their own durable request identity. A report
    # commit and its request-completed marker are atomic.
    with get_db_session() as db:
        candidates=list(db.scalars(select(ResearchJobRow.research_id).where(ResearchJobRow.status.in_(['completed','partially_completed']),ResearchJobRow.phases_json['6']['status'].as_string().in_(['queued','running','dispatching'])).order_by(ResearchJobRow.updated_at).limit(100)))
    for rid in candidates:
        with job_lock(rid) as acquired:
            if not acquired:continue
            with get_db_session() as db:
                j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid).with_for_update());phases=dict(j.phases_json or {});p=dict(phases.get('6',{}))
                if not p.get('report_request_id') or not p.get('request'):continue
                updated=j.updated_at
                if updated.tzinfo is None:updated=updated.replace(tzinfo=timezone.utc)
                if p.get('status') in ('running','dispatching') and updated<now-timedelta(seconds=cfg.budgets.max_execution_seconds+300):
                    p['status']='queued' if p.get('recoveries',0)<2 else 'failed';p.pop('last_dispatch_at',None);p['recoveries']=p.get('recoveries',0)+1;phases['6']=p;j.phases_json=phases
                if p.get('status')!='queued':continue
                last=p.get('last_dispatch_at')
                if last and datetime.fromisoformat(last)>now-timedelta(minutes=30):continue
                p['last_dispatch_at']=now.isoformat();phases['6']=p;j.phases_json=phases
                payload=p['request'];request_id=p['report_request_id']
            try:report_task.apply_async(args=[rid,payload,request_id],task_id=request_id)
            except Exception:
                log.exception('Durable report dispatch failed')
                with get_db_session() as db:
                    j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));phases=dict(j.phases_json or {});p=dict(phases.get('6',{}))
                    if p.get('report_request_id')==request_id and p.get('status')=='queued':p.pop('last_dispatch_at',None);phases['6']=p;j.phases_json=phases
    for rid,payload in jobs:
        try:publish_job(rid,payload)
        except Exception:log.exception('Dispatch failed; durable request remains queued');break

def main():
    logging.basicConfig(level=logging.INFO)
    if not get_settings().is_production:raise RuntimeError('Dispatcher is for production only')
    while True:
        try:dispatch_once()
        except Exception:log.exception('Dispatcher iteration failed')
        time.sleep(30)
if __name__=='__main__':main()
