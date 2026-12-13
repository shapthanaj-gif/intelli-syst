import asyncio
import json
from app.source_isolated_extraction import extract_isolated
from app.llm.gateway import BudgetExceeded

REQ={'requirement_id':'IR-1','description':'Median latency and sample size'}
def chunk(i,text):
    return dict(chunk_id=f'chunk{i}',source_id=f'source{i}',document_id=f'doc{i}',document_version=1,metadata={'source_url':f'https://example.org/{i}'},text=text)
C=[chunk(1,'Median latency was 5 ms.'),chunk(2,'Sample size was 200 participants.')]
class Gateway:
    model='test'
    def __init__(self): self.calls=[]
    async def generate_json(self,prompt,payload,schema,**kwargs):
        groups=json.loads(payload)['candidates']; assert len(groups)==1
        self.calls.append(groups)
        return schema(selections=[{'span_id':groups[0]['spans'][0]['id'],'role':'direct'}])

def test_each_chunk_independent():
    g=Gateway(); r=asyncio.run(extract_isolated(REQ,C,g))
    assert len(g.calls)==2 and len(r['accepted_candidates'])==2
    assert not r['incomplete_extraction'] and not r['unselected_source_ids']
    assert all(x['status']=='unreviewed_evidence_candidate' for x in r['accepted_candidates'])

def test_cross_source_id_rejected():
    class Bad(Gateway):
        async def generate_json(self,prompt,payload,schema,**kw):
            return schema(selections=[{'span_id':'C2S1','role':'direct'}])
    r=asyncio.run(extract_isolated(REQ,C,Bad()))
    assert r['rejected_selections'][0]['reason']=='unknown_span_id'
    assert r['incomplete_extraction'] and len(r['accepted_candidates'])==1

def test_timeout_preserves_other_source():
    class Slow(Gateway):
        async def generate_json(self,prompt,payload,schema,**kw):
            if 'C1S1' in payload: await asyncio.sleep(1)
            return await super().generate_json(prompt,payload,schema,**kw)
    r=asyncio.run(extract_isolated(REQ,C,Slow(),per_chunk_timeout=.02))
    assert r['source_calls'][0]['status']=='timeout' and len(r['accepted_candidates'])==1
    assert r['status']=='partial_extraction'

def test_budget_stops_calls():
    class Budget(Gateway):
        async def generate_json(self,*a,**kw): raise BudgetExceeded('limit')
    r=asyncio.run(extract_isolated(REQ,C,Budget()))
    assert r['budget_exhausted'] and r['source_calls'][1]['status']=='skipped_budget'

def test_cache_reuses_exact_payload():
    async def run():
        g=Gateway(); cache={}
        await extract_isolated(REQ,C,g,cache=cache)
        r=await extract_isolated(REQ,C,g,cache=cache)
        assert len(g.calls)==2 and all(c['cache_hit'] for c in r['source_calls'])
        await extract_isolated(dict(REQ,description='Other requirement'),C,g,cache=cache)
        assert len(g.calls)==4
    asyncio.run(run())

def test_empty_and_deadline():
    g=Gateway(); r=asyncio.run(extract_isolated(REQ,[],g))
    assert r['status']=='no_candidates_selected' and not g.calls
    r=asyncio.run(extract_isolated(REQ,C,g,timeout=0))
    assert r['incomplete_extraction'] and not g.calls
