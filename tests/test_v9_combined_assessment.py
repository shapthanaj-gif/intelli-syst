import asyncio
import json
from app.evidence_assessment_pilot import Observation, Review, Sufficiency, grounded_observations, compare, gate, assess

REQ={'requirement_id':'IR-1','description':'Median latency and sample size'}
def row(i,quote): return {'span_id':i,'quote':quote,'source_id':i,'chunk_id':i,'role':'direct'}
def obs(i,value='5',**kw):
    return dict(span_id=i,source_id=i,chunk_id=i,role='direct',value=value,metric='median latency',geography='site A',population='adults',period='2025',unit='ms',methodology='method X') | kw

def test_comparison():
    a=obs('a'); b=obs('b','6')
    assert compare([a,b])[0]['status']=='potential_conflict'
    assert compare([a,obs('b','5.0')])[0]['status']=='matching_reported_values'
    assert compare([a,obs('b','6',period='2024')])[0]['status']=='different_context_or_definition'
    assert compare([a,obs('b','6',period='')])[0]['status']=='unknown_comparability'
    assert compare([a,obs('b','6',role='context')])==[]

def test_grounding():
    rows={'a':row('a','Median latency 15 ms. Change -5%.')}
    r=Review(decisions=[],observations=[Observation(span_id='a',value='5'),Observation(span_id='a',value='-5'),Observation(span_id='a',value='15',period='2025')])
    good,bad=grounded_observations(r,rows,{'a':'direct'})
    assert [x['value'] for x in good]==['-5','15'] and len(bad)==2
    assert good[1]['period']=='' and good[1]['unsupported_fields']==['period']

def assessment(**kw):
    return Sufficiency.model_validate(dict(coverage=[dict(criterion='latency',status='covered',span_ids=['a','b'])],relevance='adequate',authority='adequate',freshness='adequate',directness='adequate',independence='adequate',strength='adequate',sufficient=True,reason='test') | kw)

def test_gate():
    rows=[row('a','5 ms'),row('b','5 ms')]
    result=gate(assessment(),rows,[],False)
    assert result['provisional_sufficient'] and not result['sufficient']
    assert not gate(assessment(),rows,[],True)['provisional_sufficient']
    assert not gate(assessment(independence='unknown'),rows,[],False)['provisional_sufficient']
    assert not gate(assessment(),rows,compare([obs('a'),obs('b','6')]),False)['provisional_sufficient']
    assert not gate(assessment(),rows[:1],[],False)['provisional_sufficient']

def test_unknown_ids_and_context_cannot_cover():
    rows=[row('a','5 ms'),dict(row('b','5 ms'),role='context')]
    a=assessment(coverage=[dict(criterion='latency',status='covered',span_ids=['b','unknown'])])
    assert 'uncovered_or_unsupported_criterion' in gate(a,rows,[],False)['blocking_reasons']

class Gateway:
    model='mock'
    async def generate_json(self,prompt,payload,schema,**kw):
        body=json.loads(payload)
        if schema.__name__=='Extraction': return schema(selections=[])
        if schema is Review:
            return schema(decisions=[dict(span_id=s['id'],role='direct') for s in body['spans']])
        return assessment(coverage=[dict(criterion='latency',status='covered',span_ids=[r['span_id'] for r in body['evidence']])])

def chunk(i): return dict(chunk_id=i,source_id=i,document_id=i,document_version=1,metadata={'source_url':'https://example.org/'+i},text='Median latency was 5 ms.')

def test_review_recovers_unselected():
    r=asyncio.run(assess(REQ,[chunk('a'),chunk('b')],Gateway()))
    assert not r['extraction']['accepted_candidates'] and len(r['semantic_review'])==2
    assert r['provisional_sufficient'] and not r['sufficient']

def test_partial_review_blocks():
    class Missing(Gateway):
        async def generate_json(self,prompt,payload,schema,**kw):
            if schema is Review: return schema(decisions=[])
            return await super().generate_json(prompt,payload,schema,**kw)
    r=asyncio.run(assess(REQ,[chunk('a')],Missing()))
    assert r['incomplete_processing'] and not r['provisional_sufficient']
