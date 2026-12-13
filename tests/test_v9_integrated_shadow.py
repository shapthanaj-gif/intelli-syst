from app.phase5_integrated import Classification, ContextSelection, validate_ids, resolve_links, observations, context_options, assess
from app.hybrid_evidence_pilot import inventory
import asyncio

def row(sid,quote,chunk='c'):
    return dict(span_id=sid,quote=quote,start=0,end=len(quote),chunk_id=chunk,source_id=chunk,document_id=chunk,document_version=1,source_url='https://example.org',role='direct')

def test_missing_and_duplicate_decisions():
    r=row('S1','Revenue $20'); a=Classification(decisions=[{'span_id':'S1','role':'direct'},{'span_id':'S1','role':'context'}]); rr,ee=validate_ids(a,{'S1':r,'S2':row('S2','Other','d')},{'c':r['quote'],'d':'Other'}); assert len(ee)==2 and rr[1]['role']=='uncertain'

def test_exact_source_required():
    r=row('S1','Revenue $20'); rr,ee=validate_ids(Classification(decisions=[{'span_id':'S1','role':'direct'}]),{'S1':r},{'c':'Revenue $30'}); assert ee and rr[0]['role']=='uncertain'

def test_context_id_only_and_cross_source_rejection():
    r=row('S1','Revenue $20'); s=row('S2','Region A','d'); ms=inventory([r,s]); p={'measurement_id':ms[0]['measurement_id'],'field':'geography','span_id':'S2','quote':'Region A','value':'Region A'}; ll,ee=resolve_links(ContextSelection(context_ids=['K1','fake']),{'K1':p},ms,[r,s]); assert not ll and len(ee)==2

def test_exact_reference_resolves_and_preserves_value():
    r=row('S1','Revenue $20'); ms=inventory([r]); p={'field':'metric','span_id':'S1','quote':'Revenue','value':'Revenue'}; ms[0]['context_proposals']=[p]; opts=context_options(ms); ll,ee=resolve_links(ContextSelection(context_ids=list(opts)),opts,ms,[r]); assert not ee and ll[0]['quote']=='Revenue'; o=observations(ms,ll,[r])[0]; assert o['metric']=='Revenue' and o['value']=='20' and o['unit']=='$'

def test_empty_evidence_skips_llm_and_blocks_report():
    class Gateway:
        async def generate_json(self,*args,**kwargs): raise AssertionError('unexpected call')
    result=asyncio.run(assess({'requirement_id':'R1','description':'Revenue'},[],Gateway())); assert not result['sufficient'] and not result['provisional_sufficient'] and 'fewer_than_two_direct_sources' in result['blocking_reasons']

def test_integrated_classification_and_preflight(monkeypatch):
    import app.phase5_integrated as mod
    r=row('S1','Revenue $20'); r.pop('role')
    monkeypatch.setattr(mod,'prepare',lambda req,candidates: ({'candidates':[{'source':{},'spans':[{'id':'S1','text':r['quote']}]}]},{'S1':r}))
    class Gateway:
        async def generate_json(self,prompt,body,schema,**kw):
            assert schema is Classification
            return Classification(decisions=[{'span_id':'S1','role':'direct'}])
    result=asyncio.run(assess({'requirement_id':'R1','description':'Revenue'},[{'chunk_id':'c','text':r['quote']}],Gateway()))
    assert result['observations'][0]['value']=='20' and result['assessment'] is None and not result['sufficient']
