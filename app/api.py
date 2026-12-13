import asyncio,uuid,os,logging
from contextlib import asynccontextmanager
from datetime import datetime,timezone
from typing import Literal
from fastapi import FastAPI,Depends,HTTPException,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,Field,model_validator
from sqlalchemy import select,func,text
from app.config.settings import get_settings
from app.database.session import init_db,get_db_session,get_engine
from app.database.models import ResearchJobRow,ResearchReportRow,ResearchSourceRow,SourceRow,ReportValidationResultRow
from app.security.authentication import AuthenticatedUser,get_current_user
from app.security.regional_access import RegionalAccessController
from app.security.rate_limiter import DistributedRateLimiter
from app.cache.client import get_cache_backend
from app.research_service import run_job,regenerate_report

cfg=get_settings(); tasks={}; slot=asyncio.Semaphore(max(1, min(4, int(os.getenv("AXIO_LOCAL_JOB_CONCURRENCY", "1")))))
class Constraints(BaseModel):
    max_search_queries:int=Field(20,ge=1,le=50)
    max_sources:int=Field(24,ge=1,le=100)
    max_verification_iterations:int=Field(2,ge=1,le=4)
class Permissions(BaseModel):allow_partial_report:bool=False
class ReportGenerationRequest(BaseModel):
    report_instruction:dict=Field(default_factory=lambda:{'format':'json','detail_level':'comprehensive'})
    allow_partial_report:bool=False
    output_preferences:dict=Field(default_factory=dict)
class ResearchRequest(BaseModel):
    topic:str=Field(min_length=3,max_length=1000)
    research_objective:str|None=Field(None,max_length=1500)
    location:str|dict|None=None
    headings:list[str]=Field(default_factory=list,max_length=10)
    research_profile:str='general'
    research_depth:Literal['quick','standard','deep']='standard'
    research_constraints:Constraints=Field(default_factory=Constraints)
    report_instruction:dict=Field(default_factory=lambda:{'format':'json','detail_level':'comprehensive'})
    reporting_permissions:Permissions=Field(default_factory=Permissions)
    output_preferences:dict=Field(default_factory=dict)
    allow_partial_report:bool=False
    @model_validator(mode='before')
    @classmethod
    def depth_defaults(cls,data):
        if isinstance(data,dict) and not data.get('research_constraints'):
            defaults={'quick':{'max_search_queries':8,'max_sources':12,'max_verification_iterations':2},'deep':{'max_search_queries':40,'max_sources':80,'max_verification_iterations':4}}
            if data.get('research_depth') in defaults:data={**data,'research_constraints':defaults[data['research_depth']]}
        return data

@asynccontextmanager
async def lifespan(app):
    global slot
    if os.getenv('AXIO_SCOPE_DIAGNOSTICS') == '1' or os.getenv('AXIO_PIPELINE_TRACE') == '1':
        logging.basicConfig(level=logging.INFO)
        logging.getLogger('axio.pipeline').setLevel(logging.INFO)
        logging.getLogger('app.api').setLevel(logging.INFO)
        logging.getLogger('app.research_service').setLevel(logging.INFO)
        logging.getLogger('app.phase1_planning').setLevel(logging.INFO)
        logging.getLogger('app.phase5_verification').setLevel(logging.INFO)
        for name in ('phase5_engine', 'phase2_search', 'processors', 'llm.gateway', 'phase6_reporting'):
            logging.getLogger('app.' + name).setLevel(logging.INFO)
    slot=asyncio.Semaphore(max(1, min(4, int(os.getenv("AXIO_LOCAL_JOB_CONCURRENCY", "1")))))
    os.makedirs('data',exist_ok=True)
    if cfg.is_production:
        if not cfg.database_url.startswith('postgresql') or not cfg.valkey_url or not cfg.celery_broker_url or len(cfg.jwt_secret_key)<32 or cfg.jwt_secret_key.startswith(('dev-only','REPLACE')) or not cfg.regional_access.enabled or not cfg.rate_limit.enabled or cfg.rate_limit.fail_policy!='fail_closed' or not cfg.regional_access.geolite2_db_path:
            raise RuntimeError('Production requires PostgreSQL, Valkey, broker, strong secret, GeoIP and enabled fail-closed security.')
        if not os.path.isfile(cfg.regional_access.geolite2_db_path):raise RuntimeError('GeoIP database missing')
        from pgvector.sqlalchemy import Vector
        from sqlalchemy import text
        with get_engine().connect() as c:c.execute(text('SELECT 1 FROM pg_extension WHERE extname=\'vector\'')).one()
    if cfg.is_production:
        from sqlalchemy import inspect
        from app.database.models import Base
        if not set(Base.metadata.tables).issubset(set(inspect(get_engine()).get_table_names())):raise RuntimeError('Run database migrations before production startup')
    else:init_db()
    cache=get_cache_backend(cfg.valkey_url,cfg.is_production)
    if cfg.is_production and not await cache.ping():raise RuntimeError('Valkey unavailable')
    app.state.limiter=DistributedRateLimiter(cfg.rate_limit,cache,cfg.is_production)
    app.state.region=RegionalAccessController(cfg.regional_access,is_production=cfg.is_production)
    # Local development uses one API process; resume from durable phase boundaries.
    if not cfg.is_production:
        queued=[];queued_reports=[]
        with get_db_session() as db:
            for j in db.scalars(select(ResearchJobRow).where(ResearchJobRow.status.in_(['queued','running','cancel_requested'])).order_by(ResearchJobRow.created_at)):
                if j.status in ('queued','running') and j.constraints_json and j.constraints_json.get('topic'):
                    from app.database.models import ResearchCheckpointRow
                    if j.status=='queued' or db.get(ResearchCheckpointRow,j.research_id) is not None:
                        j.status='queued';queued.append((j.research_id,j.constraints_json));continue
                    j.status='failed';j.current_stage='legacy_interrupted_restart'
                else:j.status='cancelled' if j.status=='cancel_requested' else 'failed';j.current_stage='interrupted_restart'
            for j in db.scalars(select(ResearchJobRow).where(ResearchJobRow.status.in_(['completed','partially_completed']))):
                phases=dict(j.phases_json or {});p=dict(phases.get('6',{}))
                if p.get('status') in ('queued','running','dispatching') and p.get('request') and p.get('report_request_id'):
                    p['status']='queued';phases['6']=p;j.phases_json=phases
                    queued_reports.append((j.research_id,p['request'],p['report_request_id']))
        logging.getLogger(__name__).info('Local recovery: %d research jobs, %d reports',len(queued),len(queued_reports))
        for rid,payload in queued:
            t=asyncio.create_task(local_run(rid,payload));tasks[rid]=t;t.add_done_callback(lambda _,key=rid:tasks.pop(key,None))
        for rid,payload,request_id in queued_reports:
            t=asyncio.create_task(local_report_run(rid,payload,request_id));tasks[request_id]=t;t.add_done_callback(lambda _,key=request_id:tasks.pop(key,None))
    yield
    for t in list(tasks.values()):t.cancel()
    if tasks:await asyncio.gather(*list(tasks.values()),return_exceptions=True)

app=FastAPI(title='Axio Universal Deep Research',lifespan=lifespan,docs_url=None if cfg.is_production else '/docs',redoc_url=None if cfg.is_production else '/redoc',openapi_url=None if cfg.is_production else '/openapi.json')

from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(CORSMiddleware,allow_origins=cfg.allowed_cors_origins,allow_credentials=False,allow_methods=["GET","POST","OPTIONS"],allow_headers=["Authorization","Content-Type"])

def error(code,message,status,headers=None):return JSONResponse(status_code=status,content={'error':{'code':code,'message':message}},headers=headers)
@app.middleware('http')
async def security(request,call_next):
    peer=request.client.host if request.client else ''
    # Only trust a single overwritten X-Real-IP from a production proxy; Uvicorn proxy headers must be disabled.
    forwarded=request.headers.get('x-real-ip') if cfg.is_production else None
    decision=app.state.region.evaluate(peer,forwarded)
    from starlette.routing import Match
    endpoint=next((getattr(r,"path","unknown") for r in app.routes if r.matches(request.scope)[0]==Match.FULL),"unknown")
    lim=await app.state.limiter.check_public_request(decision.client_ip,request.method+":"+endpoint)
    if not lim.allowed:return error('RATE_LIMIT','Request limit reached',503 if lim.reason=='rate_limiter_unavailable' else 429,{'Retry-After':str(lim.retry_after)})
    if not decision.allowed:return error('REGION_NOT_ALLOWED','Access is unavailable from this region',403)
    if request.method in ('POST','PUT','PATCH'):
        # Read bounded stream before forwarding (Starlette caches the body).
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>cfg.rate_limit.max_request_body_bytes:return error('BODY_TOO_LARGE','Request exceeds size limit',413)
        request._body=bytes(data)
    response=await call_next(request)
    from app.monitoring.metrics import API_REQUESTS
    API_REQUESTS.labels(method=request.method,endpoint=endpoint,status=str(response.status_code)).inc()
    return response

@app.exception_handler(HTTPException)
async def http_error(request,exc):return error('HTTP_'+str(exc.status_code),str(exc.detail) if isinstance(exc.detail,str) else 'Request rejected',exc.status_code,exc.headers)
from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def validation_error(request,exc):return error('INVALID_INPUT','JSON input failed validation',422)

async def user(request:Request,u:AuthenticatedUser=Depends(get_current_user)):
    if not set(u.roles).intersection({"researcher","admin","tenant_admin"}):raise HTTPException(403,"Insufficient role")
    q=await app.state.limiter.check_user_quota(u.user_id,u.tenant_id,request.method=='POST' and request.url.path=='/research')
    if not q.allowed:raise HTTPException(503 if q.reason=='rate_limiter_unavailable' else 429,'User or tenant quota exceeded',headers={'Retry-After':str(q.retry_after)})
    return u

def owned(db,rid,u):
    j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid,ResearchJobRow.user_id==u.user_id,ResearchJobRow.tenant_id==u.tenant_id))
    if not j:raise HTTPException(404,'Research not found')
    return j

async def local_run(rid,payload):
    logger=logging.getLogger(__name__)
    logger.info("Job %s waiting for local execution slot",rid)
    async with slot:
        with get_db_session() as db:
            j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid))
            if j is None or j.status not in ('queued','running'):
                return
        logger.info("Job %s acquired local execution slot",rid)
        try:
            await run_job(rid,payload)
        finally:
            logger.info("Job %s released local execution slot",rid)

async def local_report_run(rid,payload,request_id):
    async with slot:await regenerate_report(rid,payload,request_id)

@app.post('/research',status_code=202)
async def submit(req:ResearchRequest,u=Depends(user)):
    if req.report_instruction.get('format','json')!='json':raise HTTPException(422,'Only JSON reports supported')
    payload=req.model_dump();rid='RES-'+uuid.uuid4().hex
    with get_db_session() as db:
        if db.bind.dialect.name=='postgresql':
            db.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'axio-research-admission'})
        total=db.scalar(select(func.count()).select_from(ResearchJobRow).where(ResearchJobRow.status.in_(['queued','running','cancel_requested'])))
        if total>=int(os.getenv('AXIO_MAX_PENDING_JOBS','2000')):raise HTTPException(503,'Research queue is at capacity',headers={'Retry-After':'30'})
        count=db.scalar(select(func.count()).select_from(ResearchJobRow).where(ResearchJobRow.user_id==u.user_id,ResearchJobRow.tenant_id==u.tenant_id,ResearchJobRow.status.in_(['queued','running','cancel_requested'])))
        if count>=cfg.rate_limit.max_concurrent_jobs_per_user:raise HTTPException(429,'Concurrent job limit reached')
        db.add(ResearchJobRow(research_id=rid,user_id=u.user_id,tenant_id=u.tenant_id,input=req.topic,research_profile=req.research_profile,research_depth=req.research_depth,location_json=req.location,constraints_json=payload,report_instruction_json=req.report_instruction,status='queued',phases_json={str(i):{'status':'pending'} for i in range(1,7)}))
    if cfg.is_production:
        try:
            from app.worker import publish_job
            await asyncio.to_thread(publish_job,rid,payload)
        except Exception:
            logging.getLogger(__name__).warning('Durable queued job %s awaits dispatcher',rid)
    else:
        t=asyncio.create_task(local_run(rid,payload));tasks[rid]=t;t.add_done_callback(lambda _:tasks.pop(rid,None))
    return {'research_id':rid,'status':'queued'}

@app.get('/research')
async def active_research(u=Depends(user)):
    with get_db_session() as db:
        jobs=db.scalars(select(ResearchJobRow).where(
            ResearchJobRow.user_id==u.user_id,ResearchJobRow.tenant_id==u.tenant_id,
            ResearchJobRow.status.in_(['queued','running','cancel_requested'])
        ).order_by(ResearchJobRow.created_at)).all()
        return {'jobs':[dict(research_id=j.research_id,topic=j.input,status=j.status,
                             current_stage=j.current_stage) for j in jobs]}

@app.get('/research/{rid}')
async def status(rid:str,u=Depends(user)):
    with get_db_session() as db:
        j=owned(db,rid,u);return dict(research_id=rid,topic=j.input,status=j.status,current_phase=j.current_phase,current_stage=j.current_stage,verification_iteration=j.verification_iteration,phases={k:{a:b for a,b in v.items() if a not in ("package","summary")} for k,v in (j.phases_json or {}).items()},submitted_at=j.created_at,finished_at=j.completed_at)

@app.get('/research/{rid}/results')
async def results(rid:str,u=Depends(user)):
    with get_db_session() as db:
        j=owned(db,rid,u);r=db.scalar(select(ResearchReportRow).where(ResearchReportRow.research_id==rid).order_by(ResearchReportRow.report_version.desc()))
        if r and j.status in ('completed','partially_completed'):return r.report_content
        if j.status in ('blocked','failed','cancelled','partially_completed'):return {'research_id':rid,'status':j.status,'stage':j.current_stage,'report':None,'verification':(j.phases_json or {}).get('5')}
        raise HTTPException(409,'Research not completed')

@app.get('/research/{rid}/sources')
async def sources(rid:str,u=Depends(user)):
    with get_db_session() as db:
        owned(db,rid,u);return {'research_id':rid,'sources':[dict(source_id=s.source_id,url=s.canonical_url,title=s.title,status=a.acquisition_status) for s,a in db.execute(select(SourceRow,ResearchSourceRow).join(ResearchSourceRow,SourceRow.source_id==ResearchSourceRow.source_id).where(ResearchSourceRow.research_id==rid))]}

@app.post('/research/{rid}/cancel')
async def cancel(rid:str,u=Depends(user)):
    with get_db_session() as db:j=owned(db,rid,u);state=j.status
    if state not in ('queued','running'):raise HTTPException(409,'Job is not active')
    if cfg.is_production:
        with get_db_session() as db:
            j=owned(db,rid,u);j.status='cancelled' if j.status=='queued' else 'cancel_requested';new_status=j.status
        return {'research_id':rid,'status':new_status}
    from app.research_service import progress
    progress(rid,status='cancelled',stage='cancelled');
    if rid in tasks:tasks[rid].cancel()
    return {'research_id':rid,'status':'cancelled'}

@app.get('/research/{rid}/report/status')
async def report_status(rid:str,u=Depends(user)):
    with get_db_session() as db:
        j=owned(db,rid,u);return {'research_id':rid,'research_status':j.status,'report_generation':(j.phases_json or {}).get('6',{'status':'pending'})}
@app.post('/research/{rid}/report',status_code=202)
async def report_request(rid:str,req:ReportGenerationRequest,u=Depends(user)):
    if req.report_instruction.get('format','json')!='json':raise HTTPException(422,'Only JSON reports supported')
    request_id='RGEN-'+uuid.uuid4().hex;payload=req.model_dump();payload['reporting_permissions']={'allow_partial_report':req.allow_partial_report}
    with get_db_session() as db:
        j=owned(db,rid,u);db.refresh(j,with_for_update=True);phases=dict(j.phases_json or {})
        if j.status not in ('completed','partially_completed') or 'summary' not in phases.get('5',{}):raise HTTPException(409,'Research has no eligible verification result')
        if not phases['5']['summary'].get('sufficient') and not req.allow_partial_report:raise HTTPException(409,'Partial report requires explicit permission')
        if phases.get('6',{}).get('status') in ('queued','running','dispatching'):raise HTTPException(409,'Report generation already active')
        phases['6']={'status':'queued','report_request_id':request_id,'request':payload};j.phases_json=phases
    if cfg.is_production:
        try:
            from app.worker import report_task
            await asyncio.to_thread(report_task.apply_async,args=[rid,payload,request_id],task_id=request_id)
        except Exception:
            logging.getLogger(__name__).warning('Durable report request %s awaits dispatcher',request_id)
    else:
        t=asyncio.create_task(local_report_run(rid,payload,request_id));tasks[request_id]=t;t.add_done_callback(lambda _:tasks.pop(request_id,None))
    return {'research_id':rid,'report_request_id':request_id,'status':'queued'}

@app.get('/research/{rid}/documents')
async def documents(rid:str,offset:int=0,limit:int=20,u=Depends(user)):
    from app.database.models import DocumentVersionRow
    if offset<0 or not 1<=limit<=100:raise HTTPException(422,'Invalid pagination')
    with get_db_session() as db:
        owned(db,rid,u)
        rows=db.scalars(select(DocumentVersionRow).where(DocumentVersionRow.research_id==rid).order_by(DocumentVersionRow.document_id).offset(offset).limit(limit)).all()
        return {'research_id':rid,'offset':offset,'limit':limit,'documents':[dict(document_id=d.document_id,source_id=d.source_id,document_version=d.version_number,title=d.title,author=d.author,published_date=d.published_at,content_hash=d.content_hash,sections=d.sections_json) for d in rows]}

@app.get('/research/{rid}/chunks')
async def chunks(rid:str,offset:int=0,limit:int=50,u=Depends(user)):
    from app.database.models import ContentChunkRow
    if offset<0 or not 1<=limit<=100:raise HTTPException(422,'Invalid pagination')
    with get_db_session() as db:
        owned(db,rid,u)
        rows=db.scalars(select(ContentChunkRow).where(ContentChunkRow.research_id==rid).order_by(ContentChunkRow.chunk_id).offset(offset).limit(limit)).all()
        return {'research_id':rid,'offset':offset,'limit':limit,'chunks':[{**(c.metadata_json or {}),'text':c.content} for c in rows]}

def owned_report(db,report_id,u):
    r=db.scalar(select(ResearchReportRow).where(ResearchReportRow.report_id==report_id))
    if not r:raise HTTPException(404,'Report not found')
    owned(db,r.research_id,u);return r
@app.get('/reports/{report_id}')
async def report(report_id:str,u=Depends(user)):
    with get_db_session() as db:return owned_report(db,report_id,u).report_content
@app.get('/reports/{report_id}/versions')
async def versions(report_id:str,u=Depends(user)):
    with get_db_session() as db:
        r=owned_report(db,report_id,u);return {'versions':[dict(report_id=x.report_id,version=x.report_version,status=x.report_status) for x in db.scalars(select(ResearchReportRow).where(ResearchReportRow.research_id==r.research_id))]}
@app.get('/reports/{report_id}/validation')
async def report_validation(report_id:str,u=Depends(user)):
    with get_db_session() as db:return owned_report(db,report_id,u).report_content['validation']
@app.get('/health')
async def health():return {'status':'ok'}
@app.get('/ready')
async def ready():
    from sqlalchemy import text
    with get_engine().connect() as conn:conn.execute(text('SELECT 1'))
    return {'status':'ready','scope':'database and API; model/search availability checked per job'}

@app.get('/metrics',include_in_schema=False)
async def metrics(u=Depends(user)):
    from fastapi.responses import Response
    from app.monitoring.metrics import render_prometheus_metrics
    if 'admin' not in u.roles:raise HTTPException(403,'Admin role required')
    body,ctype=render_prometheus_metrics();return Response(body,headers={'Content-Type':ctype})
