import asyncio,io,json
from pathlib import Path
import pytest
from sqlalchemy import select,func
from app.database.session import init_db,reset_db_engine,get_db_session
from app.config.settings import get_settings
from app.database.models import ResearchJobRow,ResearchReportRow,ReportCitationRow,VerificationRunRow,ContentChunkRow,ResearchEvidenceRow
from app.phase1_planning import PlanDraft
from app.phase5_verification import Assessment
from app.phase5_engine import Decision as FinalDecision, CriterionReview, QualityReview
from app.phase5_integrated import Classification
from app.research_service import execute
from app.content import clean_sections,build_output,content_hash
from app.processors import process_html,process_csv,process_xml,process_excel
from app.detector import detect_source_type
from app.manager import create_batch
from app.fetcher import RawResponse,_is_safe_sync
from app.security.regional_access import RegionalAccessController
from app.config.settings import RegionalAccessPolicy,RateLimitConfig
from app.security.rate_limiter import DistributedRateLimiter
from app.cache.client import InMemoryCacheBackend,reset_cache_backend
from app.phase2_search import canonical
from openpyxl import Workbook

@pytest.fixture(autouse=True)
def db(tmp_path,monkeypatch):
    reset_db_engine();reset_cache_backend();get_settings.cache_clear();monkeypatch.setenv('DATABASE_URL',f'sqlite:///{tmp_path}/knowledge.db');init_db()
    yield
    reset_db_engine();reset_cache_backend();get_settings.cache_clear()

from app.phase1_planning import CompactPlan

class FixtureModel:
    def __init__(self):self.calls=0
    async def embed(self,texts):return [[1.0]+[0.0]*767 for _ in texts]
    async def generate_json(self,system,user,schema,**kw):
        if schema is CompactPlan:
            return schema.model_validate({
                'items': [{
                    'dimension': 'Housing',
                    'question': 'Housing supply in fixture area',
                    'evidence': 'Published housing supply statistics',
                    'query': 'fixture area housing supply statistics'
                }]
            })
        if schema is PlanDraft:return schema.model_validate({'objective':'Analyze fixture market','topics':[{'name':'Housing','description':'Housing supply','scope':'Fixture area','requirements':['Housing supply in fixture area']}]})
        data=json.loads(user)
        from app.phase6_reporting import SectionDraft,SupportCheck
        if schema is SectionDraft:
            return schema.model_validate({'claims':[{'text':e['quote'],'evidence_ids':[eid]} for eid,e in data['evidence'].items()]})
        if schema is SupportCheck:return schema.model_validate({'all_supported':True,'reason':'Fixture validation only'})
        if schema is Classification:
            self.calls+=1
            return schema(decisions=[{'span_id':x['id'],'role':'direct'} for x in data['spans']])
        from app.phase5_engine import Decision

        if schema is Decision:
            self.calls += 1
            chosen = {}

            for e in data['evidence']:
                if e['role'] == 'direct' and (
                    'First source' in e['text']
                    or 'Second source' in e['text']
                ):
                    chosen.setdefault(e['source'], e['id'])

            for e in data['evidence']:
                if e['role'] == 'direct':
                    chosen.setdefault(e['source'], e['id'])

            ids = list(chosen.values())[:6]
            covered = len(ids) >= 2

            return schema.model_validate({
                'coverage': [
                    {
                        'criterion_id': cid,
                        'covered': covered,
                        'direct_ids': ids
                    }
                    for cid in data['criteria']
                ],
                'direct_ids': ids,
                'context_ids': [],
                'dimensions': {
                    k: 'adequate' for k in (
                        'relevance',
                        'evidence_strength',
                        'source_authority',
                        'freshness',
                        'agreement',
                        'directness'
                    )
                },
                'sufficient': covered,
                'reason': 'Fixture assessment only',
                'comparison': 'not_applicable',
                'conflict_ids': []
            })

        if schema is CriterionReview:
            self.calls+=1
            chosen={}
            for e in data['evidence']:
                if e['role']=='direct' and ('First source' in e['text'] or 'Second source' in e['text']): chosen.setdefault(e['source'],e['id'])
            for e in data['evidence']:
                if e['role']=='direct': chosen.setdefault(e['source'],e['id'])
            return schema(covered=len(chosen)>=2,direct_ids=list(chosen.values()))
        if schema is QualityReview:
            self.calls+=1
            return schema(**{k:'adequate' for k in ['relevance','evidence_strength','source_authority','freshness','agreement','directness']},sufficient=True,reason='Fixture assessment only',comparison='not_applicable',conflict_ids=[])

        c=data['candidates'];self.calls+=1
        return schema.model_validate({'sufficient':len(c)>=2,'dimensions':{k:'adequate' for k in ['relevance','evidence_strength','source_authority','freshness','agreement','directness']},'reason':'Fixture assessment only','passages':[{'chunk_id':x['chunk_id'],'quote':x['text'][:100]} for x in c],'followup_query':'fixture additional housing supply data'})

async def provider(query):
    urls=['https://example.org/one'] if 'additional' not in query else ['https://example.net/two']
    hits=[dict(url=u,title='Housing supply fixture',snippet='Fixture housing supply statistics') for u in urls]
    return hits,hits
async def acquisition(handoff,save=False):
    batch=create_batch(handoff); results={}
    for s in handoff.sources:
        text='Housing supply in fixture area. '+('First source provides fixture housing statistics. ' if 'one' in s.url else 'Second source documents fixture housing construction. ')*8
        body=('<html><body><article><h2>Supply</h2><p>'+text+'</p></article></body></html>').encode()
        results[s.source_id]={'status':'success','raw':RawResponse(s.url,s.url,200,'text/html',body,'success'),'extraction':process_html(body,s.url)}
    return build_output(handoff,batch,results)

def test_six_phase_fixture_with_followup():
    rid='RES-FIXTURE'
    with get_db_session() as s:s.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    report=asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':2}},gateway=FixtureModel(),providers=[('fixture',provider)],acquirer=acquisition))
    assert report['report_status']=='completed';assert report['research_id']==rid
    assert report['validation']['citation_validation']=='passed'
    assert report['report']['chapters'][0]['sections'][0]['claims']
    with get_db_session() as db:
        assert db.scalar(select(func.count()).select_from(VerificationRunRow))==2
        assert db.scalar(select(func.count()).select_from(ResearchReportRow))==1
        assert db.scalar(select(func.count()).select_from(ReportCitationRow))>=2
        assert db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid)).status=='completed'
    assert isinstance(json.loads(json.dumps(report)),dict)

def test_insufficient_evidence_blocked():
    async def empty(q):return [],[]
    rid='RES-BLOCKED'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    result=asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':1}},gateway=FixtureModel(),providers=[('fixture',empty)],acquirer=acquisition))
    assert result is None
    with get_db_session() as db:assert db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid)).status=='blocked'

def test_partial_explicitly_allowed():
    rid='RES-PARTIAL'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    report=asyncio.run(execute(rid,{'topic':'Fixture housing','allow_partial_report':True,'research_constraints':{'max_verification_iterations':1}},gateway=FixtureModel(),providers=[('fixture',provider)],acquirer=acquisition))
    assert report['report_status']=='partially_completed' and report['report']['limitations']

def test_html_and_metadata():
    html=b'<html><head><meta name="author" content="Authority control databases"><meta property="article:published_time" content="2025-01-02"></head><body><main><h2>Data</h2><p>Population 2025 <sup class="reference">[1]</sup> was 3.5%.</p><p>Formula <math alttext="a+b"><mi>a</mi></math></p><h2>References</h2><p>REFERENCE NOISE</p><h3>Notes</h3><p>MORE NOISE</p><h2>Findings</h2><p>Next result.</p></main></body></html>'
    x=process_html(html,'https://example.com')
    assert 'REFERENCE NOISE' not in x['text'] and 'MORE NOISE' not in x['text']
    assert '3.5%' in x['text'] and 'a+b' in x['text'] and '[1]' not in x['text']
    assert x['author'] is None and x['published_date']=='2025-01-02'
    assert 'Next result' in x['text']

def test_structured_formats():
    assert detect_source_type(b'name,value\na,1','text/csv','https://example.com/a.csv')['detected_source_type']=='csv'
    assert 'name: a | value: 1' in process_csv(b'name,value\na,1')['text']
    assert process_xml(b'<root><value>42</value></root>')['status']=='success'
    assert process_xml(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>')['status']=='failed'
    w=Workbook();w.active.append(['Region','Count']);w.active.append(['Example',42]);b=io.BytesIO();w.save(b)
    assert detect_source_type(b.getvalue(),'application/octet-stream','https://example.com/a.xlsx')['detected_source_type']=='excel'
    assert 'Region: Example | Count: 42' in process_excel(b.getvalue())['text']

def test_security_basics():
    assert not _is_safe_sync('http://127.0.0.1/')
    assert not _is_safe_sync('http://169.254.169.254/')
    assert not _is_safe_sync('http://100.64.0.1/')
    p=RegionalAccessPolicy(allowed_countries=['AU'],developer_ip_allowlist=[{'cidr':'203.0.113.5/32'}],trusted_proxies=['127.0.0.1/32'])
    c=RegionalAccessController(p,is_production=True,country_lookup=lambda ip:'AU' if ip=='198.51.100.4' else 'LK')
    assert c.evaluate('198.51.100.4').allowed
    assert c.evaluate('203.0.113.5').bypassed_via_allowlist
    assert not c.evaluate('198.51.100.5','198.51.100.4').allowed
    async def rates():
        lim=DistributedRateLimiter(RateLimitConfig(public_per_ip_per_minute=2,public_burst=2),InMemoryCacheBackend())
        assert (await lim.check_public_request('203.0.113.5','GET')).allowed
        assert (await lim.check_public_request('203.0.113.5','GET')).allowed
        assert not (await lim.check_public_request('203.0.113.5','GET')).allowed
    asyncio.run(rates())

def test_canonical():assert canonical('https://EXAMPLE.org/x?a=5&utm_source=test#foo')=='https://example.org/x?a=5'

def test_api_json_and_tenant_isolation(monkeypatch):
    from fastapi.testclient import TestClient
    import app.api as api
    from app.security.authentication import create_access_token
    monkeypatch.setattr(api,'cfg',get_settings())
    async def local(rid,payload):return None
    monkeypatch.setattr(api,'local_run',local)
    with TestClient(api.app,client=('127.0.0.1',50000)) as c:
        auth={'Authorization':'Bearer '+create_access_token('alice','tenant-a')}
        other={'Authorization':'Bearer '+create_access_token('bob','tenant-b')}
        res=c.post('/research',json={'topic':'Fixture housing'},headers=auth)
        assert res.status_code==202,res.text
        rid=res.json()['research_id']
        assert c.get('/research/'+rid,headers=auth).status_code==200
        assert c.get('/research/'+rid,headers=other).status_code==404
        assert c.get('/research/'+rid+'/results',headers=auth).status_code==409
        assert c.post('/research',json={'topic':'x'},headers=auth).status_code==422
        assert c.post('/research',json={'topic':'Fixture housing','report_instruction':{'format':'pdf'}},headers=auth).status_code==422
        assert c.get('/health').json()=={'status':'ok'}

def test_report_version_regeneration():
    from app.research_service import regenerate_report
    rid='RES-VERSION'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing',constraints_json={'topic':'Fixture housing'}))
    report=asyncio.run(execute(rid,{'topic':'Fixture housing'},gateway=FixtureModel(),providers=[('fixture',provider)],acquirer=acquisition))
    with get_db_session() as db:
        j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid));p=dict(j.phases_json);p['6']={'status':'queued','report_request_id':'REGEN-FIXTURE'};j.phases_json=p
    newer=asyncio.run(regenerate_report(rid,{},'REGEN-FIXTURE',FixtureModel()))
    assert newer['report']['metadata']['report_version']==2
    assert newer['report_id']!=report['report_id']
    with get_db_session() as db:assert db.scalar(select(func.count()).select_from(ResearchReportRow))==2

def test_model_rejected_claim_never_completed():
    from app.phase6_reporting import SupportCheck
    class RejectionModel(FixtureModel):
        async def generate_json(self,system,user,schema,**kw):
            if schema is SupportCheck:return schema.model_validate({'all_supported':False,'reason':'Fixture rejection'})
            return await super().generate_json(system,user,schema,**kw)
    rid='RES-UNSUPPORTED'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    r=asyncio.run(execute(rid,{'topic':'Fixture housing'},gateway=RejectionModel(),providers=[('fixture',provider)],acquirer=acquisition))
    assert r is None
    with get_db_session() as db:assert db.scalar(select(func.count()).select_from(ResearchReportRow))==0

def test_phase3_document_version_and_chunk_limit():
    from app.content import split_text
    from app.schemas import Phase2Handoff
    h=Phase2Handoff(research_id='RES-FIX',research_topic='Fixture',sources=[{'source_id':'SOURCE-001','url':'https://example.org/one'}])
    result=asyncio.run(acquisition(h));assert result.documents[0].document_version==1
    assert all(c.document_version==1 and c.document_id==result.documents[0].document_id for c in result.chunks)
    assert all(len(x)<=1500 for x in split_text('a'*1200+'\n'+'b'*1450+'\n'+'c'*1400))

def test_production_configuration_fail_closed(monkeypatch):
    from fastapi.testclient import TestClient
    import app.api as api
    from app.config.settings import Settings
    monkeypatch.setattr(api,'cfg',Settings(environment='production',database_url='sqlite:///tmp.db'))
    with pytest.raises(RuntimeError,match='Production requires'):
        with TestClient(api.app,client=('127.0.0.1',50000)):pass


def test_recovery_after_acquisition_checkpoint(monkeypatch):
    import app.research_service as svc
    from app.checkpoints import load
    from app.database.models import ResearchTopicRow,SearchQueryRow,DocumentVersionRow
    rid='RES-RESUME';request={'topic':'Fixture housing','research_constraints':{'max_verification_iterations':2}}
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input=request['topic'],constraints_json=request))
    calls={'search':0,'acquisition':0}
    async def counted_provider(q):calls['search']+=1;return await provider(q)
    async def counted_acquisition(h,save=False):calls['acquisition']+=1;return await acquisition(h,save)
    real_store=svc.store_output
    async def interrupted(out,gateway):
        await real_store(out,gateway)
        raise RuntimeError('Simulated interruption after storage commit')
    monkeypatch.setattr(svc,'store_output',interrupted)
    with pytest.raises(RuntimeError,match='Simulated interruption'):
        asyncio.run(execute(rid,request,gateway=FixtureModel(),providers=[('fixture',counted_provider)],acquirer=counted_acquisition))
    assert load(rid)['step']=='storage'
    assert calls=={'search':1,'acquisition':1}
    monkeypatch.setattr(svc,'store_output',real_store)
    report=asyncio.run(execute(rid,request,gateway=FixtureModel(),providers=[('fixture',counted_provider)],acquirer=counted_acquisition))
    assert report['report_status']=='completed' and calls=={'search':2,'acquisition':2}
    with get_db_session() as db:
        assert db.scalar(select(func.count()).select_from(ResearchTopicRow))==1
        assert db.scalar(select(func.count()).select_from(SearchQueryRow))==2
        assert db.scalar(select(func.count()).select_from(DocumentVersionRow))==2
        assert db.scalar(select(func.count()).select_from(ResearchReportRow))==1


def test_recovery_after_report_commit(monkeypatch):
    import app.research_service as svc
    rid='RES-REPORT-RECOVER';request={'topic':'Fixture housing'}
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input=request['topic'],constraints_json=request))
    real=svc.progress
    def fail_after_report(rid,*args,**kw):
        if len(args)>1 and args[1]=='done':raise RuntimeError('interrupted after report commit')
        return real(rid,*args,**kw)
    monkeypatch.setattr(svc,'progress',fail_after_report)
    with pytest.raises(RuntimeError,match='interrupted'):
        asyncio.run(execute(rid,request,gateway=FixtureModel(),providers=[('fixture',provider)],acquirer=acquisition))
    monkeypatch.setattr(svc,'progress',real)
    async def fail_provider(q):raise AssertionError('Completed search must not rerun')
    report=asyncio.run(execute(rid,request,gateway=FixtureModel(),providers=[('fixture',fail_provider)],acquirer=acquisition))
    assert report['report_status']=='completed'
    with get_db_session() as db:assert db.scalar(select(func.count()).select_from(ResearchReportRow))==1


def test_public_cache_permissions_and_timestamp(monkeypatch):
    from app.public_cache import permitted,ttl,read,write
    from datetime import datetime,timezone
    url='https://example.org/report'
    assert not permitted(url)
    monkeypatch.setenv('AXIO_PUBLIC_CACHE_HOSTS','["example.org"]')
    assert permitted(url) and not permitted(url+'?private=abc') and not permitted('https://example.org.evil.test/report')
    assert ttl({'cache-control':'public, max-age=60'})==60
    assert ttl({'cache-control':'public, max-age=60, no-store'})==0
    assert ttl({'cache-control':'public, max-age=60','set-cookie':'a=b'})==0
    assert ttl({'cache-control':'private, max-age=60'})==0
    async def check():
        stamp=datetime.now(timezone.utc).isoformat()
        raw=RawResponse(url,url,200,'text/html',b'public content','success',retrieved_at=stamp,cache_ttl=60)
        await write(raw);hit=await read(url)
        assert hit['body']==b'public content' and hit['retrieved_at']==stamp
        # A redirect cannot write into the original public cache entry.
        other='https://example.org/redirect'
        await write(RawResponse(other,'https://example.net/private',200,'text/html',b'private','success',retrieved_at=stamp,cache_ttl=60))
        assert await read(other) is None
        monkeypatch.setenv('AXIO_PUBLIC_CACHE_HOSTS','[]');assert await read(url) is None
    asyncio.run(check())


def test_production_browser_requires_socket(monkeypatch):
    from app.browser import BrowserPool
    from app.config.settings import Settings
    import app.browser as browser
    monkeypatch.setattr(browser,'get_settings',lambda:Settings(environment='production'))
    monkeypatch.setenv('BROWSER_EGRESS_ISOLATED','true')
    monkeypatch.delenv('AXIO_RENDER_SOCKET',raising=False)
    r=asyncio.run(BrowserPool().render('https://example.org'))
    assert not r['ok'] and r['error']=='isolated_browser_socket_not_configured'


def test_browser_broker_denies_private_destinations():
    from fastapi.testclient import TestClient
    from app.browser_broker import app
    with TestClient(app) as client:
        for url in ('http://127.0.0.1/','http://169.254.169.254/','http://[::1]/','file:///etc/passwd'):
            r=client.post('/fetch',json={'url':url})
            assert r.status_code==200 and not r.json()['ok']


def test_embedding_reuse_same_tenant_only():
    from app.phase4_knowledge import store_output
    from app.database.models import SourceRow,ResearchSourceRow
    from app.schemas import Phase2Handoff
    class CountingModel(FixtureModel):
        def __init__(self):self.total=0
        async def embed(self,texts):self.total+=len(texts);return await super().embed(texts)
    gateway=CountingModel()
    with get_db_session() as db:
        db.add(SourceRow(source_id='SRC-SHARED',canonical_url='https://example.org/one',domain='example.org',source_type='other'))
        for rid,tenant in [('RES-A','tenant-a'),('RES-B','tenant-a'),('RES-C','tenant-b')]:db.add(ResearchJobRow(research_id=rid,input='Fixture housing',tenant_id=tenant))
    async def process(rid):
        h=Phase2Handoff(research_id=rid,research_topic='Fixture housing',sources=[{'source_id':'SRC-SHARED','url':'https://example.org/one'}])
        out=await acquisition(h);assert not await store_output(out,gateway)
        return out
    first=asyncio.run(process('RES-A'));assert gateway.total>0
    n=gateway.total
    asyncio.run(process('RES-B'));assert gateway.total==n
    asyncio.run(process('RES-C'));assert gateway.total>n


def test_model_budget_persists_across_gateway_instances():
    from app.usage import reserve
    from app.database.models import ResearchUsageRow
    with get_db_session() as db:db.add(ResearchJobRow(research_id='RES-BUDGET',input='Fixture'))
    assert reserve('RES-BUDGET','RES-BUDGET',70,100)
    assert not reserve('RES-BUDGET','RES-BUDGET',40,100)
    assert reserve('RES-BUDGET','RES-BUDGET',30,100)
    assert not reserve('RES-BUDGET','RES-BUDGET',1,100)
    with get_db_session() as db:assert db.get(ResearchUsageRow,'RES-BUDGET').reserved_tokens==100


def test_browser_broker_public_fixture_and_redirect(monkeypatch):
    from fastapi.testclient import TestClient
    import app.browser_broker as broker
    import httpx,base64
    async def allowed(*args):return True
    async def pinned(client,url):
        if url.endswith('redirect'):return httpx.Response(302,headers={'Location':'http://127.0.0.1/'})
        return httpx.Response(200,headers={'content-type':'text/html','set-cookie':'secret=1'},content=b'<p>Fixture</p>')
    monkeypatch.setattr(broker,'is_safe_url',allowed);monkeypatch.setattr(broker,'robots_allowed',allowed);monkeypatch.setattr(broker,'domain_allowed',allowed);monkeypatch.setattr(broker,'_pinned',pinned)
    with TestClient(broker.app) as client:
        r=client.post('/fetch',json={'url':'https://example.org/content'}).json()
        assert r['ok'] and base64.b64decode(r['body'])==b'<p>Fixture</p>'
        assert 'set-cookie' not in r['headers']
        assert not client.post('/fetch',json={'url':'https://example.org/redirect'}).json()['ok']


def test_renderer_refuses_network_enabled_namespace(monkeypatch):
    import app.browser_service as service
    from fastapi.testclient import TestClient
    monkeypatch.setattr(service.socket,'if_nameindex',lambda:[(1,'lo'),(2,'eth0')])
    with pytest.raises(RuntimeError,match='no-network'):
        with TestClient(service.app):pass

def test_diverse_retrieval_preserves_exact_chunks():
    from types import SimpleNamespace
    from app.phase4_knowledge import diverse_ranked
    rows=[SimpleNamespace(chunk_id=str(i),source_id=s,content_hash=h,rank=r) for i,(s,h,r) in enumerate([('a','x',9),('a','y',8),('b','x',7),('b','z',6)])]
    chosen=diverse_ranked(rows,lambda c:c.rank,2)
    assert [c.chunk_id for c in chosen]==['0','3']


def test_verification_timeout_is_gap_not_success(monkeypatch):
    from app.phase5_verification import verify
    import app.phase5_verification as v
    from app.phase1_planning import plan_research
    class Slow(FixtureModel):
        async def generate_json(self,system,user,schema,**kw):
            if schema is Classification:await asyncio.sleep(2)
            return await super().generate_json(system,user,schema,**kw)
    async def candidates(*args,**kwargs):return [{'chunk_id':'C','text':'Example evidence for fixture housing','source_id':'S','document_id':'D','document_version':1,'metadata':{}}]
    monkeypatch.setattr(v,'retrieve',candidates)
    get_settings().verification_requirement_seconds=1
    rid='RES-SLOW'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    async def go():
        package=await plan_research(rid,{'topic':'Fixture housing'},Slow())
        # No accepted evidence is persisted; requirements must exist for FK integrity.
        from app.database.models import ResearchTopicRow,InformationRequirementRow
        with get_db_session() as db:
            for t in package['research_plan']['subtopics']:db.add(ResearchTopicRow(research_id=rid,topic_id=t['subtopic_id'],topic_name=t['name'],description=t['description'],scope=t['scope']))
            for r in package['information_requirements']['information_requirements']:db.add(InformationRequirementRow(research_id=rid,requirement_id=r['requirement_id'],topic_id=r['subtopic_id'],requirement_description=r['description'],required_evidence_json=r['required_evidence']))
        return await verify(rid,package,Slow(),1)
    result=asyncio.run(go())
    assert not result['sufficient'] and 'TimeoutError' in result['gaps'][0]['description']
    assert result['technical_failure']
    assert result['gaps'][0]['gap_type']=='assessment_unavailable'
    assert all(not g['followup_query'] for g in result['gaps'])


def test_global_timeout_marks_phase_failed(monkeypatch):
    import app.research_service as svc
    rid='RES-TIMEOUT'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    async def fail(rid,request,**kwargs):
        svc.progress(rid,5,'verification','running')
        raise asyncio.TimeoutError()
    monkeypatch.setattr(svc,'execute',fail)
    assert asyncio.run(svc.run_job(rid,{})) is None
    with get_db_session() as db:
        j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid))
        assert j.status=='failed' and j.current_stage=='execution_timeout' and j.phases_json['5']['status']=='failed'


def test_explicit_headings_are_authoritative():
    from app.phase1_planning import plan_research
    class NoModel:
        async def generate_json(self,*args,**kwargs):raise AssertionError('Explicit headings need no model planning')
    p=asyncio.run(plan_research('RES-PLAN',{'topic':'Local market','location':'Example','headings':['Median prices','Recent sales'],'research_constraints':{'max_sources':8,'max_search_queries':6}},NoModel()))
    assert [r['description'] for r in p['information_requirements']['information_requirements']]==['Median prices','Recent sales']
    assert len(p['search_queries'])==2
    assert all('Example' in q['query_text'] for q in p['search_queries'])


def test_structured_html_and_leaf_values():
    html=b'''<html><head><script type="application/ld+json">{"@type":"Dataset","name":"Example series","observation":[{"value":42}]}</script></head><body><main><header>Navigation noise</header><h2>Statistics</h2><div>Median price <span>$950,000</span></div><dl><dt>Year</dt><dd>2026</dd></dl></main></body></html>'''
    x=process_html(html,'https://example.org')
    assert '$950,000' in x['text'] and '2026' in x['text'] and '42' in x['text']
    assert 'Navigation noise' not in x['text']


def test_retrieval_cross_requirement_within_job():
    from app.phase4_knowledge import retrieve
    rid='RES-CROSS'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    asyncio.run(execute(rid,{'topic':'Fixture housing'},gateway=FixtureModel(),providers=[('fixture',provider)],acquirer=acquisition))
    candidates=asyncio.run(retrieve(rid,{'requirement_id':'IR-UNASSOCIATED','description':'Housing supply in fixture area'},FixtureModel()))
    assert candidates and all('fixture' in c['text'].lower() for c in candidates)
    assert asyncio.run(retrieve('RES-OTHER',{'requirement_id':'IR-UNASSOCIATED','description':'Housing supply in fixture area'},FixtureModel()))==[]


def test_planning_respects_source_budget():
    from app.phase1_planning import plan_research
    class Broad:
        async def generate_json(self,*args,**kwargs):
            schema = args[2] if len(args) > 2 else kwargs.get('schema')

            if schema is CompactPlan:
                return schema.model_validate({
                    'items': [
                        {
                            'dimension': f'Dimension {i}',
                            'question': f'Research question {i}',
                            'evidence': f'Published findings for question {i}',
                            'query': f'Research findings {i}'
                        }
                        for i in range(1, 5)
                    ]
                })

            return PlanDraft.model_validate({'objective':'Research','topics':[{'name':str(i),'description':'Topic','scope':'Scope','requirements':['One','Two','Three']} for i in range(4)]})
    p=asyncio.run(plan_research('RES-BUDGET',{'topic':'Research','research_constraints':{'max_sources':4,'max_search_queries':20}},Broad()))
    assert len(p['search_queries'])==2


def test_registry_does_not_suppress_general_discovery(monkeypatch):
    import app.phase2_search as p
    rid='RES-UNIVERSAL'
    with get_db_session() as db: db.add(ResearchJobRow(research_id=rid,input='Australian housing'))
    calls=[]
    async def web(q):
        calls.append(q)
        url='https://abs.gov.au/housing' if 'site:' in q else 'https://example.org/housing'
        return {},[{'url':url,'title':'Australian housing supply','snippet':'Housing supply data'}]
    async def empty(q): return {},[]
    monkeypatch.setattr(p,'ddgs',web)
    monkeypatch.setattr(p,'australian_open_data',empty)
    monkeypatch.setattr(p,'crossref',empty)
    monkeypatch.setattr(p,'openalex',empty)
    monkeypatch.setenv('AXIO_APPROVED_SOURCE_DOMAINS','abs.gov.au')
    monkeypatch.setattr(p.get_settings(),'searxng_url',None)
    asyncio.run(execute(rid,{'topic':'Australian housing','research_constraints':{'max_verification_iterations':1}},gateway=FixtureModel(),acquirer=acquisition))
    assert any('site:abs.gov.au' in q for q in calls)
    assert any('site:' not in q for q in calls)


def test_v5_settles_actual_usage_and_retains_unknown():
    from app.usage import reserve
    from app.llm.gateway import OllamaGateway
    from app.database.models import ResearchUsageRow
    rid='RES-SETTLE'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture'))
    g=OllamaGateway(research_id=rid)
    assert reserve(rid,rid,4000,6000)
    g._settle(4000,{'prompt_eval_count':1000,'eval_count':500})
    assert reserve(rid,rid,4000,6000)
    g._settle(4000,{})
    with get_db_session() as db:assert db.get(ResearchUsageRow,rid).reserved_tokens==5500
    assert not reserve(rid,rid,501,6000)


def test_v5_budget_exhaustion_stops_followup():
    from app.llm.gateway import BudgetExceeded
    class Exhausted(FixtureModel):
        async def generate_json(self,system,user,schema,**kw):
            if schema is Classification:
                self.calls+=1
                raise BudgetExceeded('fixture')
            return await super().generate_json(system,user,schema,**kw)
    rid='RES-EXHAUSTED';g=Exhausted()
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    result=asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':4}},gateway=g,providers=[('fixture',provider)],acquirer=acquisition))
    assert result is None and g.calls==1
    with get_db_session() as db:
        j=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid))
        assert j.current_stage=='verification_budget_exhausted'
        assert j.verification_iteration==1
        summary=j.phases_json['5']['summary']
        assert summary['budget_exhausted'] and summary['gaps'][0]['gap_type']=='budget_exhausted'
        assert summary['gaps'][0]['followup_query']==''


def test_v5_reuses_unchanged_assessment():
    from app.checkpoints import load
    from app.phase5_verification import verify
    rid='RES-UNCHANGED';g=FixtureModel()
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':1}},gateway=g,providers=[('fixture',provider)],acquirer=acquisition))
    state=load(rid);n=g.calls
    result=asyncio.run(verify(rid,state['package'],g,2,previous=state['result']))
    assert g.calls==n and result['evidence']
    assert result['verification_id']!=state['result']['verification_id']


def test_v5_configurable_budget(monkeypatch):
    from app.config.settings import ResearchBudgetConfig
    monkeypatch.setenv('AXIO_MAX_TOKEN_BUDGET','80000')
    monkeypatch.setenv('AXIO_REPORT_TOKEN_FRACTION','0.3')
    cfg=ResearchBudgetConfig()
    assert cfg.max_token_budget==80000 and cfg.report_token_fraction==0.3


def test_v8_bounded_acquisition_replacement():
    from app.schemas import Phase3Output, ProcessingSummary, FailureRecord
    rid='RES-REPLACE'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    calls=[]
    async def many(query):
        hits=[dict(url=f'https://example.org/{i}',title='Housing supply fixture',snippet='Fixture housing supply statistics') for i in range(8)]
        return hits,hits
    async def fail(handoff,save=False):
        ids={s.source_id for s in handoff.sources};calls.append(ids)
        return Phase3Output(research_id=rid,phase_status='completed_with_warnings',processing_summary=ProcessingSummary(total_sources=len(ids),failed=len(ids)),failures=[FailureRecord(source_id=i,acquisition_status='failed',http_status=404,error_type='not_found') for i in ids])
    asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':1,'max_sources':4}},gateway=FixtureModel(),providers=[('fixture',many)],acquirer=fail))
    # With no remaining source budget, no replacement can occur.
    assert len(calls)==1 and len(calls[0])==4
    rid='RES-REPLACE-2'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    calls.clear()
    asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':2,'max_sources':4}},gateway=FixtureModel(),providers=[('fixture',many)],acquirer=fail))
    assert len(calls)==2 and not calls[0]&calls[1] and sum(map(len,calls))==4


def test_v9_query_alternative_recovers_empty_search(monkeypatch):
    import app.phase2_search as p
    rid='RES-QUERY-ALT'
    with get_db_session() as db:db.add(ResearchJobRow(research_id=rid,input='Fixture housing'))
    calls=[]
    async def web(q):
        calls.append(q)
        if q=='Fixture housing supply':return {},[]
        return {},[{'url':'https://example.org/housing','title':'Fixture housing supply','snippet':'Housing supply evidence'}]
    async def empty(q):return {},[]
    monkeypatch.setattr(p,'ddgs',web)
    monkeypatch.setattr(p,'select_domains',lambda *a:[])
    monkeypatch.setattr(p,'crossref',empty)
    monkeypatch.setattr(p,'openalex',empty)
    monkeypatch.setattr(p.get_settings(),'searxng_url',None)
    q={'query_id':'Q-001','query_text':'Fixture housing supply','query_alternatives':['Fixture housing supply','Fixture housing statistics'],'subtopic_id':'SUB-001','requirement_id':'IR-001'}
    # Persist the plan through the normal service, with the query fixture injected.
    import app.research_service as svc
    original=svc.plan_research
    async def plan(*a,**kw):
        out=await original(*a,**kw);out['search_queries']=[q];return out
    monkeypatch.setattr(svc,'plan_research',plan)
    asyncio.run(execute(rid,{'topic':'Fixture housing','research_constraints':{'max_verification_iterations':1}},gateway=FixtureModel(),acquirer=acquisition))
    assert calls[:2]==['Fixture housing supply','Fixture housing statistics']

import asyncio

from sqlalchemy import select
from app.database.models import (
    SourceRow,
    ResearchSourceRow,
    DocumentVersionRow,
    ChunkEmbeddingRow
)
from app.phase4_knowledge import store_output, retrieve
from app.schemas import Phase2Handoff


def test_phase4_secondary_source_registration():

    rid = "RES-SECONDARY-INTEGRATION"

    parent_id = "SRC-PARENT"
    child_id = "RESRC-SECONDARY"

    parent_url = "https://example.org/one"
    child_url = "https://example.org/prices.csv"

    with get_db_session() as db:

        db.add(
            ResearchJobRow(
                research_id=rid,
                input="Residential property prices"
            )
        )

        db.add(
            SourceRow(
                source_id=parent_id,
                canonical_url=parent_url,
                domain="example.org",
                source_type="other"
            )
        )

        db.flush()

        db.add(
            ResearchSourceRow(
                research_id=rid,
                source_id=parent_id
            )
        )

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Residential property prices",
        sources=[
            {
                "source_id": parent_id,
                "url": parent_url,
                "associated_requirements": ["IR-001"]
            },
            {
                "source_id": child_id,
                "url": child_url,
                "associated_requirements": ["IR-001"],
                "parent_source_id": parent_id,
                "parent_url": parent_url,
                "resource_kind": "dataset",
                "discovery_depth": 1
            }
        ]
    )

    batch = create_batch(handoff)

    results = {}

    parent_body = (
        "<html><main>"
        "<h1>Residential property research</h1>"
        + "<p>Residential housing market statistics.</p>" * 30
        + "</main></html>"
    ).encode()

    child_body = (
        b"Year,MedianPrice\n"
        b"2024,745900\n"
        b"2025,810000\n"
    )

    results[parent_id] = {
        "status": "success",
        "raw": RawResponse(
            parent_url,
            parent_url,
            200,
            "text/html",
            parent_body,
            "success"
        ),
        "extraction": process_html(
            parent_body,
            parent_url
        )
    }

    results[child_id] = {
        "status": "success",
        "raw": RawResponse(
            child_url,
            child_url,
            200,
            "text/csv",
            child_body,
            "success"
        ),
        "extraction": process_csv(child_body)
    }

    output = build_output(
        handoff,
        batch,
        results
    )

    assert len(output.documents) == 2

    gateway = FixtureModel()

    warnings = asyncio.run(
        store_output(output, gateway)
    )

    assert not warnings

    with get_db_session() as db:

        child = db.scalar(
            select(SourceRow).where(
                SourceRow.canonical_url == child_url
            )
        )

        assert child is not None

        association = db.scalar(
            select(ResearchSourceRow).where(
                ResearchSourceRow.research_id == rid,
                ResearchSourceRow.source_id == child.source_id
            )
        )

        assert association is not None

        documents = db.scalars(
            select(DocumentVersionRow).where(
                DocumentVersionRow.research_id == rid
            )
        ).all()

        assert len(documents) == 2

    candidates = asyncio.run(
        retrieve(
            rid,
            {
                "requirement_id": "IR-001",
                "description": "2025 MedianPrice 810000"
            },
            gateway,
            k=10
        )
    )

    assert any(
        "810000" in c["text"]
        for c in candidates
    )

    assert asyncio.run(
        retrieve(
            "RES-UNRELATED",
            {
                "requirement_id": "IR-001",
                "description": "MedianPrice 810000"
            },
            gateway
        )
    ) == []

    print("Secondary source registration: PASSED")
    print("Main database persistence: PASSED")
    print("Numerical retrieval: PASSED")
    print("Research isolation: PASSED")


import pytest


@pytest.mark.parametrize(
    "status,http_status,error_type",
    [
        ("restricted", 403, "access_forbidden"),
        ("failed", 404, "not_found"),
        ("failed", None, "timeout"),
        ("failed", 429, "rate_limited"),
        ("unsupported", 200, "unsupported_format"),
        ("failed", 200, "empty_content"),
    ]
)
def test_phase4_failed_secondary_tracking(
    status, http_status, error_type
):
    import asyncio

    from sqlalchemy import select

    from app.database.session import get_db_session
    from app.database.models import (
        ResearchJobRow,
        SourceRow,
        ResearchSourceRow,
        DocumentVersionRow,
        ContentChunkRow
    )

    from app.schemas import (
        Phase2Handoff,
        Phase3Output
    )

    from app.phase2_search import canonical, source_id
    from app.manager import create_batch
    from app.content import build_output
    from app.phase4_knowledge import store_output

    from types import SimpleNamespace

    rid = "RES-FAILURE-TRACKING"

    url = "https://example.org/secondary.csv"
    sid = source_id(canonical(url))

    with get_db_session() as db:
        db.add(ResearchJobRow(
            research_id=rid,
            input="Secondary failure tracking"
        ))

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Fixture research",
        sources=[
            {
                "source_id": sid,
                "url": url,
                "parent_source_id": "SRC-PARENT",
                "parent_url": "https://example.org/research",
                "resource_kind": "dataset",
                "discovery_depth": 1,
                "associated_queries": ["Q-001"],
                "associated_subtopics": ["SUB-001"],
                "associated_requirements": ["IR-001"]
            }
        ]
    )

    batch = create_batch(handoff)

    results = {
        sid: {
            "status": status,
            "error_type": error_type,
            "raw": SimpleNamespace(
                http_status=http_status
            ),
            "retryable": error_type in (
                "timeout", "rate_limited"
            ),
            "retry_attempts": 2
        }
    }

    output = build_output(
        handoff, batch, results
    )

    assert len(output.failures) == 1
    assert not output.documents
    assert not output.chunks

    failure = output.failures[0]

    assert failure.source_url == url
    assert failure.parent_source_id == "SRC-PARENT"
    assert failure.resource_kind == "dataset"
    assert failure.discovery_depth == 1
    assert failure.query_ids == ["Q-001"]
    assert failure.subtopic_ids == ["SUB-001"]
    assert failure.requirement_ids == ["IR-001"]
    assert failure.http_status == http_status
    assert failure.retry_attempts == 2

    # Simulate checkpoint serialization and recovery.
    output = Phase3Output.model_validate_json(
        output.model_dump_json()
    )

    assert output.failures[0].source_url == url

    class NoEmbeddingGateway:
        async def embed(self, texts):
            raise AssertionError(
                "Failed sources must not be embedded"
            )

    gateway = NoEmbeddingGateway()

    # Store twice to verify replay safety.
    for _ in range(2):
        warnings = asyncio.run(
            store_output(output, gateway)
        )
        assert not warnings

    with get_db_session() as db:

        source = db.get(SourceRow, sid)

        assert source is not None
        assert source.canonical_url == canonical(url)

        associations = db.scalars(
            select(ResearchSourceRow).where(
                ResearchSourceRow.research_id == rid,
                ResearchSourceRow.source_id == sid
            )
        ).all()

        assert len(associations) == 1
        assert associations[0].acquisition_status == status
        assert associations[0].error_type == error_type

        documents = db.scalars(
            select(DocumentVersionRow).where(
                DocumentVersionRow.research_id == rid
            )
        ).all()

        chunks = db.scalars(
            select(ContentChunkRow).where(
                ContentChunkRow.research_id == rid
            )
        ).all()

        assert not documents
        assert not chunks


import pytest
import asyncio

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


@pytest.mark.parametrize("workers", [2, 5, 10, 20])
def test_phase4_concurrent_source_registration(workers):

    from sqlalchemy import select

    from app.database.session import get_db_session
    from app.database.models import (
        ResearchJobRow,
        SourceRow,
        ResearchSourceRow,
        DocumentVersionRow,
        ContentChunkRow
    )

    from app.phase2_search import canonical, source_id
    from app.phase4_knowledge import store_output
    from app.schemas import Phase3Output

    url = "https://example.org/shared.csv"
    sid = source_id(canonical(url))

    research_ids = [
        "RES-CONCURRENT-" + str(i)
        for i in range(workers)
    ]

    with get_db_session(write=True) as db:
        for rid in research_ids:
            db.add(ResearchJobRow(
                research_id=rid,
                input="Independent research " + rid
            ))

    barrier = Barrier(workers, timeout=30)

    class NoEmbeddingGateway:
        async def embed(self, texts):
            raise AssertionError(
                "Failed resources cannot produce embeddings"
            )

    def worker(rid):

        from app.schemas import Phase2Handoff
        from app.manager import create_batch
        from app.content import build_output
        from types import SimpleNamespace

        handoff = Phase2Handoff(
            research_id=rid,
            research_topic="Independent research " + rid,
            sources=[
                {
                    "source_id": sid,
                    "url": url,
                    "associated_requirements": ["IR-001"]
                }
            ]
        )

        batch = create_batch(handoff)

        output = build_output(
            handoff,
            batch,
            {
                sid: {
                    "status": "restricted",
                    "error_type": "access_forbidden",
                    "raw": SimpleNamespace(
                        http_status=403
                    ),
                    "retryable": False,
                    "retry_attempts": 0
                }
            }
        )

        output = Phase3Output.model_validate_json(
            output.model_dump_json()
        )

        barrier.wait()

        warnings = asyncio.run(
            store_output(output, NoEmbeddingGateway())
        )

        assert not warnings

        return rid

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        completed = list(
            executor.map(worker, research_ids)
        )

    assert len(completed) == workers

    with get_db_session() as db:

        sources = db.scalars(
            select(SourceRow).where(
                SourceRow.canonical_url == canonical(url)
            )
        ).all()

        assert len(sources) == 1

        associations = db.scalars(
            select(ResearchSourceRow).where(
                ResearchSourceRow.source_id == sid
            )
        ).all()

        assert len(associations) == workers

        assert {
            a.research_id for a in associations
        } == set(research_ids)

        assert all(
            a.acquisition_status == "restricted"
            for a in associations
        )

        assert all(
            a.error_type == "access_forbidden"
            for a in associations
        )

        assert not db.scalars(
            select(DocumentVersionRow).where(
                DocumentVersionRow.source_id == sid
            )
        ).all()

        assert not db.scalars(
            select(ContentChunkRow).where(
                ContentChunkRow.source_id == sid
            )
        ).all()

    print(
        f"{workers} concurrent research registrations: PASSED"
    )


@pytest.mark.parametrize("workers", [2, 5, 10, 20])
def test_phase4_concurrent_successful_storage(workers):

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.phase2_search import canonical, source_id
    from app.schemas import Phase3Output

    url = "https://example.org/shared-prices.csv"
    sid = source_id(canonical(url))

    research_ids = [
        "RES-SUCCESS-" + str(i)
        for i in range(workers)
    ]

    with get_db_session(write=True) as db:
        for i, rid in enumerate(research_ids):
            db.add(ResearchJobRow(
                research_id=rid,
                input="Residential property prices",
                tenant_id="tenant-" + str(i % 2)
            ))

    barrier = Barrier(workers, timeout=60)

    def worker(rid):

        handoff = Phase2Handoff(
            research_id=rid,
            research_topic="Residential property prices",
            sources=[{
                "source_id": sid,
                "url": url,
                "associated_requirements": ["IR-001"]
            }]
        )

        body = (
            b"Year,MedianPrice\n"
            b"2024,745900\n"
            b"2025,810000\n"
        )

        output = build_output(
            handoff,
            create_batch(handoff),
            {
                sid: {
                    "status": "success",
                    "raw": RawResponse(
                        url, url, 200,
                        "text/csv", body, "success"
                    ),
                    "extraction": process_csv(body)
                }
            }
        )

        assert len(output.documents) == 1
        assert output.chunks

        output = Phase3Output.model_validate_json(
            output.model_dump_json()
        )

        barrier.wait()

        warnings = asyncio.run(
            store_output(output, FixtureModel())
        )

        assert not warnings

        return output

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:
        outputs = list(
            executor.map(worker, research_ids)
        )

    expected_chunks = {
        c.chunk_id
        for output in outputs
        for c in output.chunks
    }

    with get_db_session() as db:

        sources = db.scalars(
            select(SourceRow).where(
                SourceRow.canonical_url == url
            )
        ).all()

        assert len(sources) == 1

        associations = db.scalars(
            select(ResearchSourceRow).where(
                ResearchSourceRow.source_id == sid
            )
        ).all()

        assert len(associations) == workers

        assert {
            a.research_id for a in associations
        } == set(research_ids)

        assert all(
            a.acquisition_status == "success"
            for a in associations
        )

        documents = db.scalars(
            select(DocumentVersionRow).where(
                DocumentVersionRow.source_id == sid
            )
        ).all()

        assert len(documents) == workers

        assert {
            d.version_number for d in documents
        } == {1}

        assert {
            d.research_id for d in documents
        } == set(research_ids)

        for d in documents:
            job = db.scalar(
                select(ResearchJobRow).where(
                    ResearchJobRow.research_id == d.research_id
                )
            )
            assert job is not None, d.research_id
            assert d.tenant_id == job.tenant_id

        chunks = db.scalars(
            select(ContentChunkRow).where(
                ContentChunkRow.source_id == sid
            )
        ).all()

        assert len(chunks) == len(expected_chunks)

        assert {
            c.chunk_id for c in chunks
        } == expected_chunks

        embeddings = db.scalars(
            select(ChunkEmbeddingRow).where(
                ChunkEmbeddingRow.chunk_id.in_(
                    expected_chunks
                )
            )
        ).all()

        assert len(embeddings) == len(expected_chunks)

        assert all(
            e.embedding_dimensions == 768
            for e in embeddings
        )

    for rid in research_ids:

        candidates = asyncio.run(
            retrieve(
                rid,
                {
                    "requirement_id": "IR-001",
                    "description": "2025 MedianPrice 810000"
                },
                FixtureModel(),
                k=10
            )
        )

        assert any(
            "810000" in c["text"]
            for c in candidates
        )

        own_chunks = {
            c.chunk_id
            for output in outputs
            if output.research_id == rid
            for c in output.chunks
        }

        assert all(
            c["chunk_id"] in own_chunks
            for c in candidates
        )

    print(
        f"{workers} concurrent successful jobs: PASSED"
    )


@pytest.mark.parametrize("workers", [5, 10])
def test_phase4_concurrent_checkpoint_replay(workers):

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.phase2_search import canonical, source_id
    from app.schemas import Phase3Output

    rid = "RES-CONCURRENT-REPLAY"
    url = "https://example.org/one"
    sid = source_id(canonical(url))

    with get_db_session(write=True) as db:
        db.add(ResearchJobRow(
            research_id=rid,
            input="Fixture housing",
            tenant_id="tenant-replay"
        ))

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Fixture housing",
        sources=[{
            "source_id": sid,
            "url": url,
            "associated_requirements": ["IR-001"]
        }]
    )

    original = asyncio.run(acquisition(handoff))

    assert original.documents
    assert original.chunks

    checkpoint = original.model_dump_json()

    barrier = Barrier(workers, timeout=60)
    embedding_barrier = Barrier(workers, timeout=60)

    class ConcurrentModel(FixtureModel):

        async def embed(self, texts):

            embedding_barrier.wait()

            return await super().embed(texts)

    def worker(index):

        output = Phase3Output.model_validate_json(
            checkpoint
        )

        barrier.wait()

        warnings = asyncio.run(
            store_output(output, ConcurrentModel())
        )

        assert not warnings

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        list(executor.map(worker, range(workers)))

    with get_db_session() as db:

        documents = db.scalars(
            select(DocumentVersionRow).where(
                DocumentVersionRow.research_id == rid
            )
        ).all()

        assert len(documents) == len(
            original.documents
        )

        chunks = db.scalars(
            select(ContentChunkRow).where(
                ContentChunkRow.research_id == rid
            )
        ).all()

        assert len(chunks) == len(original.chunks)

        chunk_ids = [c.chunk_id for c in chunks]

        embeddings = db.scalars(
            select(ChunkEmbeddingRow).where(
                ChunkEmbeddingRow.chunk_id.in_(
                    chunk_ids
                )
            )
        ).all()

        assert len(embeddings) == len(chunk_ids)

        assert len({
            (e.chunk_id, e.embedding_model)
            for e in embeddings
        }) == len(embeddings)

        associations = db.scalars(
            select(ResearchSourceRow).where(
                ResearchSourceRow.research_id == rid
            )
        ).all()

        assert len(associations) == 1

    print(
        f"{workers} concurrent checkpoint replays: PASSED"
    )


@pytest.mark.parametrize(
    "metadata_kind",
    [
        "embedded_data",
        "chart_data",
        "svg_data",
        "image_ocr",
        "completeness",
        "quality",
        "original_hash",
        "parent_source_id"
    ]
)
def test_phase4_permanent_metadata(metadata_kind):

    from app.database.models import AcquisitionMetadataRow
    from app.schemas import Phase3Output
    from app.phase2_search import canonical, source_id

    rid = "RES-METADATA-" + metadata_kind
    url = "https://example.org/one"
    sid = source_id(canonical(url))

    with get_db_session(write=True) as db:
        db.add(ResearchJobRow(
            research_id=rid,
            input="Fixture housing metadata"
        ))

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Fixture housing metadata",
        sources=[{
            "source_id": sid,
            "url": url,
            "associated_queries": ["Q-001"],
            "associated_subtopics": ["SUB-001"],
            "associated_requirements": ["IR-001"]
        }]
    )

    output = asyncio.run(acquisition(handoff))

    assert output.documents

    values = {
        "embedded_data": [{
            "data": {"price": 810000},
            "verification_status": "unverified"
        }],
        "chart_data": [{
            "points": [
                {"label": "2025", "value": 810000}
            ],
            "verification_status": "unverified"
        }],
        "svg_data": [{
            "labels": ["2025", "810000"],
            "numeric_relationships_verified": False
        }],
        "image_ocr": {
            "text": "Median price 810000",
            "verification_status": "unverified"
        },
        "completeness": {
            "completeness_verified": False,
            "unresolved_resources": 2
        },
        "quality": {
            "classification": "substantial",
            "score": 0.95
        },
        "original_hash": "sha256:" + "a" * 64,
        "parent_source_id": "SRC-PARENT"
    }

    expected = values[metadata_kind]

    setattr(
        output.documents[0].extraction_metadata,
        metadata_kind,
        expected
    )

    checkpoint = output.model_dump_json()

    for _ in range(2):

        restored = Phase3Output.model_validate_json(
            checkpoint
        )

        warnings = asyncio.run(
            store_output(restored, FixtureModel())
        )

        assert not warnings

    with get_db_session() as db:

        rows = db.scalars(
            select(AcquisitionMetadataRow).where(
                AcquisitionMetadataRow.research_id == rid,
                AcquisitionMetadataRow.record_type == "document"
            )
        ).all()

        assert len(rows) == len(output.documents)

        row = next(
            r for r in rows
            if r.document_id == output.documents[0].document_id
        )

        payload = row.metadata_json

        assert payload["extraction_metadata"][
            metadata_kind
        ] == expected

        assert payload["source_metadata"][
            "source_url"
        ] == url

        assert payload["requirement_ids"] == ["IR-001"]

        assert payload["query_ids"] == ["Q-001"]

        assert payload["subtopic_ids"] == ["SUB-001"]

        assert "document_content" not in payload


def test_phase4_permanent_failure_metadata():

    from app.database.models import AcquisitionMetadataRow
    from app.schemas import Phase3Output
    from app.phase2_search import canonical, source_id
    from types import SimpleNamespace

    rid = "RES-FAILURE-METADATA"
    url = "https://example.org/restricted.csv"
    sid = source_id(canonical(url))

    with get_db_session(write=True) as db:
        db.add(ResearchJobRow(
            research_id=rid,
            input="Failure metadata test"
        ))

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Failure metadata test",
        sources=[{
            "source_id": sid,
            "url": url,
            "parent_source_id": "SRC-PARENT",
            "parent_url": "https://example.org/research",
            "resource_kind": "dataset",
            "discovery_depth": 1,
            "associated_requirements": ["IR-001"]
        }]
    )

    output = build_output(
        handoff,
        create_batch(handoff),
        {
            sid: {
                "status": "restricted",
                "error_type": "access_forbidden",
                "raw": SimpleNamespace(http_status=403),
                "retryable": False,
                "retry_attempts": 0
            }
        }
    )

    checkpoint = output.model_dump_json()

    for _ in range(2):

        restored = Phase3Output.model_validate_json(
            checkpoint
        )

        warnings = asyncio.run(
            store_output(restored, FixtureModel())
        )

        assert not warnings

    with get_db_session() as db:

        rows = db.scalars(
            select(AcquisitionMetadataRow).where(
                AcquisitionMetadataRow.research_id == rid
            )
        ).all()

        assert len(rows) == 1

        row = rows[0]
        payload = row.metadata_json

        assert row.record_type == "failure"
        assert row.document_id is None
        assert row.acquisition_status == "restricted"
        assert row.parent_source_id == "SRC-PARENT"

        assert payload["source_url"] == url
        assert payload["http_status"] == 403
        assert payload["error_type"] == "access_forbidden"
        assert payload["retry_attempts"] == 0
        assert payload["retryable"] is False
        assert payload["resource_kind"] == "dataset"
        assert payload["discovery_depth"] == 1
        assert payload["requirement_ids"] == ["IR-001"]


@pytest.mark.parametrize(
    "kind",
    ["chart_point", "embedded_json", "svg_label", "image_ocr"]
)
def test_phase4_structured_index(kind):

    from app.database.models import StructuredRecordRow
    from app.structured_index import retrieve_structured
    from app.schemas import Phase3Output
    from app.phase2_search import canonical, source_id

    rid = "RES-STRUCTURED-" + kind
    url = "https://example.org/one"
    sid = source_id(canonical(url))

    with get_db_session(write=True) as db:
        db.add(ResearchJobRow(
            research_id=rid,
            input="Structured property research"
        ))

    handoff = Phase2Handoff(
        research_id=rid,
        research_topic="Structured property research",
        sources=[{
            "source_id": sid,
            "url": url,
            "associated_queries": ["Q-001"],
            "associated_subtopics": ["SUB-001"],
            "associated_requirements": ["IR-001"]
        }]
    )

    output = asyncio.run(acquisition(handoff))
    assert output.documents

    metadata = output.documents[0].extraction_metadata

    metadata.chart_data = [{
        "series_name": "Median house price",
        "unit": "AUD",
        "points": [
            {"label": "2024", "value": 745900},
            {"label": "2025", "value": 810000}
        ]
    }]

    metadata.embedded_data = [{
        "script_id": "property-data",
        "data": {
            "location": "Bringelly",
            "year": 2025,
            "median_price": 810000
        }
    }]

    metadata.svg_data = [{
        "svg_id": "price-chart",
        "titles": ["Median house price"],
        "labels": [{
            "text": "810000",
            "x": "100",
            "y": "200"
        }],
        "numeric_relationships_verified": False
    }]

    metadata.image_ocr = {
        "text": "Median house price 810000",
        "mean_confidence": 92.5,
        "language": "eng",
        "verification_status": "unverified"
    }

    checkpoint = output.model_dump_json()

    for _ in range(2):

        restored = Phase3Output.model_validate_json(
            checkpoint
        )

        warnings = asyncio.run(
            store_output(restored, FixtureModel())
        )

        assert not warnings

    candidates = retrieve_structured(
        rid, "810000", record_type=kind
    )

    assert candidates

    candidate = candidates[0]
    payload = candidate["metadata"]
    record = payload["payload"]

    assert candidate["verification_status"] == "unverified"
    assert candidate["evidence_eligible"] is False
    assert candidate["source_id"] == sid

    assert payload["source_url"] == url
    assert payload["research_id"] == rid
    assert payload["query_ids"] == ["Q-001"]
    assert payload["subtopic_ids"] == ["SUB-001"]
    assert payload["requirement_ids"] == ["IR-001"]

    if kind == "chart_point":
        assert record["value"] == 810000
        assert record["label"] == "2025"
        assert record["unit"] == "AUD"
        assert record["series_name"] == "Median house price"

    elif kind == "embedded_json":
        assert record["fields"]["median_price"] == 810000
        assert record["fields"]["year"] == 2025
        assert record["fields"]["location"] == "Bringelly"

    elif kind == "svg_label":
        assert record["label"]["text"] == "810000"
        assert record["numeric_relationships_verified"] is False

    elif kind == "image_ocr":
        assert "810000" in record["text"]
        assert record["mean_confidence"] == 92.5
        assert record["confidence_scope"] == "whole_image"

    assert retrieve_structured(
        "RES-UNRELATED", "810000"
    ) == []

    with get_db_session() as db:

        rows = db.scalars(
            select(StructuredRecordRow).where(
                StructuredRecordRow.research_id == rid
            )
        ).all()

        assert len(rows) == 5
        assert len({r.record_id for r in rows}) == 5


def test_phase4_structured_exact_numeric_tokens():

    from app.structured_index import tokenize

    assert "810000" in tokenize("Price 810000 AUD")
    assert "81000" not in tokenize("Price 810000 AUD")
    assert "4.75" in tokenize("Interest rate 4.75%")
    assert "475" not in tokenize("Interest rate 4.75%")
    assert "-12.5" in tokenize("Change -12.5%")


def test_phase4_structured_invalid_chart_values():

    from types import SimpleNamespace
    from app.structured_index import build_records

    document = SimpleNamespace(
        extraction_metadata=SimpleNamespace(
            chart_data=[{
                "series_name": "Price",
                "points": [
                    {"label": "A", "value": True},
                    {"label": "B", "value": None},
                    {"label": "C", "value": float("nan")},
                    {"label": "D", "value": float("inf")},
                    {"label": "E", "value": 810000}
                ]
            }],
            embedded_data=[],
            svg_data=[],
            image_ocr=None
        )
    )

    records, omitted = build_records(document)

    assert len(records) == 1
    assert records[0]["payload"]["value"] == 810000
    assert records[0]["payload"]["label"] == "E"
    assert records[0]["verification_status"] == "unverified"


@pytest.mark.parametrize(
    "count",
    [5001, 6000, 10000, 25000, 50000, 100000]
)
def test_phase4_retrieval_beyond_old_limit(count):

    import hashlib

    from app.database.models import (
        SourceRow,
        DocumentVersionRow
    )
    from app.phase4_knowledge import retrieve

    rid = "RES-LARGE-" + str(count)
    sid = "SRC-LARGE"
    did = "DOC-LARGE"

    class NoEmbeddingGateway:
        async def embed(self, texts):
            return []

    with get_db_session(write=True) as db:

        db.add(ResearchJobRow(
            research_id=rid,
            input="Large retrieval test"
        ))

        db.add(SourceRow(
            source_id=sid,
            canonical_url="https://example.org/large"
        ))

        db.flush()

        db.add(DocumentVersionRow(
            document_id=did,
            source_id=sid,
            research_id=rid,
            content_hash="large-document",
            full_text="Controlled retrieval fixture"
        ))

        db.flush()

        rows = []

        for i in range(count):

            content = (
                "Bringelly median price 810000 AUD"
                if i == count - 1
                else "Unrelated botanical material"
            )

            rows.append({
                "chunk_id": f"CHUNK-{i:08d}",
                "document_id": did,
                "document_version": 1,
                "research_id": rid,
                "source_id": sid,
                "chunk_index": i,
                "content": content,
                "content_hash": hashlib.sha256(
                    content.encode()
                ).hexdigest(),
                "metadata_json": {
                    "metadata": {
                        "source_url":
                            "https://example.org/large"
                    }
                }
            })

        db.bulk_insert_mappings(ContentChunkRow, rows)

    requirement = {
        "requirement_id": "IR-LARGE",
        "description": "Bringelly median price 810000"
    }

    candidates = asyncio.run(
        retrieve(
            rid,
            requirement,
            NoEmbeddingGateway(),
            k=5
        )
    )

    assert candidates
    assert candidates[0]["chunk_id"] == (
        f"CHUNK-{count - 1:08d}"
    )
    assert "810000" in candidates[0]["text"]

    assert asyncio.run(
        retrieve(
            "RES-UNRELATED",
            requirement,
            NoEmbeddingGateway()
        )
    ) == []


def test_phase4_hybrid_discovery_empty():

    from app.hybrid_discovery import discover_candidates

    result = asyncio.run(
        discover_candidates(
            "RES-NONEXISTENT",
            {
                "requirement_id": "IR-001",
                "description": "Median property price"
            },
            FixtureModel()
        )
    )

    assert result["text_candidates"] == []
    assert result["structured_candidates"] == []
    assert result["summary"]["text_count"] == 0
    assert result["summary"]["structured_count"] == 0


def test_phase4_hybrid_discovery_evidence_boundary(
    monkeypatch
):

    import app.hybrid_discovery as hybrid

    async def fake_retrieve(*args, **kwargs):
        return [{
            "chunk_id": "CHUNK-001",
            "text": "Median property price 810000 AUD"
        }]

    def fake_structured(*args, **kwargs):
        return [{
            "record_id": "RECORD-001",
            "record_type": "chart_point",
            "verification_status": "unverified",
            "evidence_eligible": False
        }]

    monkeypatch.setattr(
        hybrid, "retrieve", fake_retrieve
    )

    monkeypatch.setattr(
        hybrid, "retrieve_structured", fake_structured
    )

    result = asyncio.run(
        hybrid.discover_candidates(
            "RES-HYBRID",
            {
                "requirement_id": "IR-001",
                "description": "Median property price"
            },
            FixtureModel()
        )
    )

    assert result["summary"]["text_count"] == 1
    assert result["summary"]["structured_count"] == 1

    assert result["text_candidates"][0]["chunk_id"] == (
        "CHUNK-001"
    )

    structured = result["structured_candidates"][0]

    assert structured["evidence_eligible"] is False
    assert structured["verification_status"] == "unverified"
    assert "chunk_id" not in structured

