import asyncio, uuid, logging, time
from datetime import datetime, timezone
from sqlalchemy import select
from app.database.session import get_db_session
from app.database.models import ResearchJobRow,ResearchTopicRow,InformationRequirementRow,SearchQueryRow,VerificationRunRow
from app.phase1_planning import plan_research
from app.phase2_search import search
from app.phase3 import run_phase3
from app.schemas import Phase2Handoff,Phase3Output
from app.checkpoints import load as load_checkpoint,save as save_checkpoint
from app.phase4_knowledge import store_output
from app.phase5_verification import verify
from app.phase6_reporting import generate_report
from app.llm.gateway import OllamaGateway
from app.config.settings import get_settings
from app.pipeline_trace import emit as trace, rows as trace_rows
log=logging.getLogger(__name__)
class JobCancelled(Exception):pass

def progress(rid,phase=None,stage=None,status=None,**extra):
    with get_db_session() as db:
        job=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid).with_for_update()); phases=dict(job.phases_json or {})
        if job.status in ("cancel_requested","cancelled") and status!="cancelled":raise JobCancelled()
        if phase is not None:
            job.current_phase=phase
            phases[str(phase)]={'status':extra.pop('phase_status','running'),**extra}
            job.phases_json=phases
        if status in ('failed','cancelled') and job.current_phase is not None:
            key=str(job.current_phase); current=dict(phases.get(key) or {})
            if current.get('status')=='running':
                current.update(status=status, error=extra.get('error',stage or status));phases[key]=current;job.phases_json=phases
            for run in db.scalars(select(VerificationRunRow).where(VerificationRunRow.research_id==rid,VerificationRunRow.status=='running')):
                run.status=status;run.decision_reason=extra.get('error',stage or status);run.completed_at=datetime.now(timezone.utc)
        if stage:job.current_stage=stage
        if status:job.status=status
        if status in ('completed','partially_completed','blocked','failed','cancelled'):job.completed_at=datetime.now(timezone.utc)

def insert_queries(rid,queries,wave):
    with get_db_session() as db:
        existing=set(db.scalars(select(SearchQueryRow.query_id).where(SearchQueryRow.research_id==rid)))
        for q in queries:
            if q['query_id'] not in existing:db.add(SearchQueryRow(research_id=rid,query_id=q['query_id'],topic_id=q['subtopic_id'],requirement_id=q['requirement_id'],query_text=q['query_text'],wave_number=wave,gap_id=q.get('gap_id'),query_purpose='initial_discovery' if wave==1 else 'gap_followup'))

async def execute(rid,request,gateway=None,providers=None,acquirer=None,deadline=None):
    gateway=gateway or OllamaGateway(research_id=rid); acquirer=acquirer or run_phase3
    limits=get_settings().budgets
    full_limit=gateway.token_limit if isinstance(gateway,OllamaGateway) else None
    if full_limit is not None:gateway.token_limit=int(full_limit*(1-limits.report_token_fraction))
    state=load_checkpoint(rid)
    if not state:
        progress(rid,1,'planning','running')
        package=await plan_research(rid,request,gateway)
        state={'package':package,'iteration':1,'queries':package['search_queries'],'used':[q['query_text'].strip().casefold() for q in package['search_queries']],'qcount':len(package['search_queries']),'seen':[],'warnings':[],'step':'search','recoveries':0}
        # Planning rows and checkpoint are one transaction.
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));j.objective=package['research_plan']['research_objective']
            for t in package['research_plan']['subtopics']:db.add(ResearchTopicRow(research_id=rid,topic_id=t['subtopic_id'],topic_name=t['name'],description=t['description'],scope=t['scope']))
            for r in package['information_requirements']['information_requirements']:db.add(InformationRequirementRow(research_id=rid,requirement_id=r['requirement_id'],topic_id=r['subtopic_id'],requirement_description=r['description'],required_evidence_json=r['required_evidence']))
            save_checkpoint(rid,state,db)
    package=state['package'];objective=package['research_plan']['research_objective'];topic=request['topic']
    if state['step']=='search' and state['iteration']==1:progress(rid,1,'planned','running',phase_status='completed',package=package)
    constraints=request.get('research_constraints') or {};limits=get_settings().budgets
    max_queries=min(limits.max_search_queries,constraints.get('max_search_queries',20));max_sources=min(limits.max_sources,constraints.get('max_sources',24));iterations=min(limits.max_verification_iterations,constraints.get('max_verification_iterations',2))
    def advance(step,**values):
        state.update(values,step=step);save_checkpoint(rid,state)
    while state['step']!='report':
        iteration=state['iteration'];queries=state['queries'];seen=set(state['seen'])
        if state['step']=='search':
            if queries and len(seen)<max_sources:
                insert_queries(rid,queries,iteration);progress(rid,2,'searching','running')
                source_cap=min(max_sources-len(seen),32 if request.get("research_depth")=="deep" else 16)
                if iteration==1 and iterations>1 and max_sources>1:
                    source_cap=min(source_cap,max_sources-max(1,max_sources//4))
                found=await search(rid,topic,objective,queries,max_sources=source_cap,providers=providers,excluded=seen)
                sources=found['source_collection']['sources'];seen.update(s['url'] for s in sources)
                trace('search', research_id=rid, iteration=iteration, queries=queries, sources=sources, summary=found['search_execution_summary'])
                progress(rid,2,'searched',phase_status='completed' if sources else 'completed_with_warnings',summary=found['search_execution_summary'],search_diagnostics=found['search_execution_summary'].get('attempts',[]),sources=len(seen),new_sources=len(sources))
                if sources:advance('acquisition',found=found,seen=sorted(seen))
                else:advance('verify',warnings=state['warnings']+['Search returned no new sources.'])
            else:advance('verify')
        if state['step']=='acquisition':
            progress(rid,3,'acquisition','running');out=await acquirer(Phase2Handoff.model_validate(state['found']),save=False)
            progress(rid,3,'acquired',phase_status=out.phase_status,summary=out.processing_summary.model_dump(),failures=[f.model_dump(mode="json") for f in out.failures])
            for f in out.failures:log.warning("Phase 3 %s acquisition failure: %s",rid,f.model_dump_json())
            trace_rows('acquired_chunks', out.chunks, research_id=rid, iteration=iteration)
            advance('storage',acquisition=out.model_dump(mode='json'))
        if state['step']=='storage':
            progress(rid,4,'knowledge_storage','running');out=Phase3Output.model_validate(state['acquisition'])
            warnings=state['warnings']+await store_output(out,gateway)
            progress(rid,4,'stored',phase_status='completed',warnings=warnings)
            state.pop('acquisition',None);state.pop('found',None)
            # One bounded replacement wave per verification iteration, only for acquisition failures.
            if (out.failures and (len({c.source_id for c in out.chunks})<max(2,(out.processing_summary.total_sources+1)//2)
                    or (providers is None and any(f.acquisition_status in ('failed','restricted') for f in out.failures)))
                    and state.get('replacement_iteration')!=iteration and len(state['seen'])<max_sources
                    and (deadline is None or deadline-time.monotonic()>get_settings().report_model_seconds+90)):
                state['replacement_iteration']=iteration
                warnings.append('Low chunk-bearing source yield; trying unselected search results.')
                advance('search',warnings=warnings)
                continue
            advance('verify',warnings=warnings)
        if state['step']=='verify':
            progress(rid,5,'verification','running');result=await verify(rid,package,gateway,iteration,deadline=None if deadline is None else deadline-get_settings().report_model_seconds-15,previous=state.get("previous_result"))
            advance('decision',result=result)
        if state['step']=='decision':
            result=state['result']
            with get_db_session() as db:db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid)).verification_iteration=iteration
            progress(rid,5,'verified',phase_status='completed' if result['sufficient'] else ('assessment_unavailable' if result.get('technical_failure') else 'insufficient'),summary={k:v for k,v in result.items() if k not in ('evidence','assessment_cache')})
            qcount=state['qcount'];used=set(state['used']);initial=len(package['search_queries'])
            if result.get('technical_failure') or result.get('budget_exhausted') or (deadline is not None and deadline-time.monotonic()<=get_settings().report_model_seconds+60) or result['sufficient'] or iteration>=iterations or qcount>=max_queries or len(state['seen'])>=max_sources:
                advance('report');break
            queries=[]
            for g in result['gaps']:
                if qcount>=max_queries or qcount-initial>=limits.max_follow_up_queries:break
                q=g['followup_query'][:650];key=q.casefold().strip()
                if not key or key in used:continue
                used.add(key);qcount+=1;queries.append(dict(query_id=f'Q-{qcount:03d}',query_text=q,subtopic_id=g['topic_id'],requirement_id=g['requirement_id'],gap_id=g['gap_id']))
            if not queries:advance('report');break
            state.pop('result',None);advance('search',previous_result=result,iteration=iteration+1,queries=queries,qcount=qcount,used=sorted(used))
    result=state['result']
    if full_limit is not None:gateway.token_limit=full_limit
    progress(rid,6,'report_generation','running')
    # A crash after report commit but before job status update must not generate another report.
    from app.database.models import ResearchReportRow
    with get_db_session() as db:
        existing=db.scalar(select(ResearchReportRow).where(ResearchReportRow.research_id==rid).order_by(ResearchReportRow.report_version.desc()))
        report=existing.report_content if existing else None
    if report is None:report=await generate_report(rid,package,result,request,state['warnings'],gateway)
    if report is None:
        progress(rid,6,'verification_assessment_unavailable' if result.get('technical_failure') else ('verification_budget_exhausted' if result.get('budget_exhausted') else 'partial_report_not_permitted_or_validation_failed'),'partially_completed' if result['evidence'] else 'blocked',phase_status='blocked');return None
    progress(rid,6,'done',report['report_status'],phase_status='completed',report_id=report['report_id']);return report

async def run_job(rid,request):
    budget=get_settings().budgets.max_execution_seconds
    try: return await asyncio.wait_for(execute(rid,request,deadline=time.monotonic()+budget),timeout=budget)
    except JobCancelled:progress(rid,status='cancelled',stage='cancelled');return None
    except asyncio.CancelledError:
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));
            if j.status in ('running','queued'):j.status='queued';j.current_stage='interrupted_restart';j.dispatched_at=None
        raise
    except Exception as exc:
        log.exception('Research job failed: %s',rid)
        try:progress(rid,status='failed',stage='execution_timeout' if isinstance(exc,asyncio.TimeoutError) else 'failed',error=type(exc).__name__)
        except JobCancelled:progress(rid,status='cancelled',stage='cancelled')
        return None

async def regenerate_report(rid,request,request_id,gateway=None):
    """Regenerate from the latest persisted verified evidence, not from new search results."""
    from app.database.models import ResearchEvidenceRow,ContentChunkRow,ResearchReportRow
    gateway=gateway or OllamaGateway(research_id=rid,budget_scope=request_id)
    def state(status,report_id=None):
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid).with_for_update());phases=dict(j.phases_json or {})
            p=dict(phases.get('6') or {})
            if p.get('report_request_id')!=request_id or p.get('status')=='completed':return False
            p.update(status=status)
            if report_id:p['report_id']=report_id
            phases['6']=p;j.phases_json=phases
            if status=='completed' and j.status!='cancelled':
                r=db.scalar(select(ResearchReportRow).where(ResearchReportRow.report_id==report_id))
                if r:j.status=r.report_status
            return True
    if not state('running'):return None
    try:
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));phases=j.phases_json or {}
            package=phases['1']['package']; verification=dict(phases['5']['summary']);vid=verification['verification_id']
            ev=[]
            for e,c in db.execute(select(ResearchEvidenceRow,ContentChunkRow).join(ContentChunkRow,ResearchEvidenceRow.chunk_id==ContentChunkRow.chunk_id).where(ResearchEvidenceRow.research_id==rid,ResearchEvidenceRow.verification_id==vid,ContentChunkRow.research_id==rid)):
                ev.append(dict(evidence_id=e.evidence_id,topic_id=e.topic_id,requirement_id=e.requirement_id,chunk_id=e.chunk_id,source_id=c.source_id,document_id=c.document_id,document_version=c.document_version,quote=e.claim_text,metadata=(c.metadata_json or {}).get('metadata',{})))
            verification['evidence']=ev
            original=dict(j.constraints_json or {});original.update(request)
        report=await asyncio.wait_for(generate_report(rid,package,verification,original,[],gateway,request_id=request_id),timeout=get_settings().budgets.max_execution_seconds)
        state('completed' if report else 'blocked',report['report_id'] if report else None)
        return report
    except Exception:
        log.exception('Report regeneration failed: %s',rid);state('failed');return None
