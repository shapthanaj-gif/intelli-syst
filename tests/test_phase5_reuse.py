import asyncio
from types import SimpleNamespace
from app.phase5_reuse import Cache, Inventory, Observation, Scope, ground_inventory, fingerprint, assess, Match

TEXT='Adults experienced improved mobility after treatment.'
def inventory(text=TEXT,claim=TEXT,scope=None):
    return Inventory(observations=[Observation(quote=text,claim=claim,role='finding',scope=scope or [])])
async def yes(p,c): return True
async def no(p,c): return False

def test_exact_grounding():
    rows,errors=asyncio.run(ground_inventory(inventory(),TEXT,yes))
    assert len(rows)==1 and not errors

def test_invented_quote():
    rows,errors=asyncio.run(ground_inventory(inventory(), 'Different source content.',yes))
    assert not rows and errors==['invalid_quote']

def test_missing_scope():
    rows,errors=asyncio.run(ground_inventory(inventory(scope=[Scope(field='population',quote='children')]),TEXT,yes))
    assert not rows and errors==['invalid_scope']

def test_nli_rejects():
    rows,errors=asyncio.run(ground_inventory(inventory(),TEXT,no))
    assert not rows and errors==['grounding_rejected']

def test_numeric_rejects():
    rows,errors=asyncio.run(ground_inventory(inventory(claim='Mobility improved by 99%.'),TEXT,yes))
    assert not rows and errors==['grounding_rejected']

def test_context_citation():
    full=TEXT+' The observation period was 12 months.'
    async def verify(p,c): return p==full
    rows,errors=asyncio.run(ground_inventory(inventory(claim='Mobility improved over 12 months.'),full,verify))
    assert not errors and rows[0]['passage']==full

def test_cache_roundtrip(tmp_path):
    cache=Cache(tmp_path/'cache.db'); cache.put('x',inventory())
    assert cache.get('x')==inventory() and cache.get('y') is None

def test_cache_identity():
    w={'text':TEXT,'metadata':{}}; c={'chunk_id':'C1','document_version':1}; g=SimpleNamespace(research_id='R1',model='m')
    key=fingerprint(w,c,g)
    assert key!=fingerprint(w,{**c,'document_version':2},g)
    assert key!=fingerprint(w,c,SimpleNamespace(research_id='R2',model='m'))

class Gateway:
    model='fake'; research_id='test-reuse'
    def __init__(self,fail=False): self.calls=[]; self.fail=fail
    async def generate_json(self,prompt,body,schema,**kw):
        self.calls.append(schema.__name__)
        if schema is Inventory: return inventory()
        if self.fail: raise TimeoutError()
        return Match(coverage=[{'criterion_id':'R1','covered':True,'direct_ids':['O1','O2']}],direct_ids=['O1','O2'],context_ids=[],gaps=[],relevance='adequate',evidence_strength='adequate',source_authority='adequate',freshness='adequate',agreement='adequate',directness='adequate',comparison='not_applicable',conflict_ids=[],sufficient=True,reason='fixture')

def candidates():
    return [dict(chunk_id='C'+str(i),source_id='S'+str(i),document_version=1,text=TEXT,metadata={}) for i in (1,2)]

def test_reuse_and_report_gate(tmp_path,monkeypatch):
    monkeypatch.setenv('AXIO_OBSERVATION_CACHE_PATH',str(tmp_path/'cache.db'))
    g=Gateway(); req={'description':'Mobility'}
    first=asyncio.run(assess(req,candidates(),g,30,verify=yes))
    second=asyncio.run(assess({'description':'Treatment'},candidates(),g,30,verify=yes))
    assert g.calls==['Inventory','Inventory','Match','Match']
    assert not first.sufficient and not second.sufficient and len(second.passages)==2

def test_timeout_retains_context(tmp_path,monkeypatch):
    monkeypatch.setenv('AXIO_OBSERVATION_CACHE_PATH',str(tmp_path/'cache.db'))
    a=asyncio.run(assess({'description':'Mobility'},candidates(),Gateway(True),30,verify=yes))
    assert not a.sufficient and a.processing_error and len(a.passages)==2
    assert all(p.role=='context' for p in a.passages)
