import asyncio
import sys
from app.evidence_context import enrich_metadata, measurement_hints
from app.phase5_verification import bounded_candidates
from app import phase2_search

SENTENCE='The total value of residential dwellings in Australia fell by $397.0 billion to $12,155.5 billion this quarter.'

def test_shared_subject_measurements():
    rows=measurement_hints(SENTENCE)
    assert len(rows)==2
    assert [r['role_hint'] for r in rows]==['change','level']
    assert [r['value'] for r in rows]==['397000000000.0','12155500000000.0']
    for r in rows:
        assert r['context_proposals']['metric']['value']=='total value of residential dwellings'
        assert r['context_proposals']['geography']['value']=='Australia'
        assert 'observation_period' not in r['context_proposals']
        assert r['currency'] is None
        assert r['status']=='unverified_measurement_candidate'

def test_no_publication_as_observation():
    m=enrich_metadata({'published_date':'2026-12-01'},SENTENCE)
    assert m['published_date']=='2026-12-01'
    assert all('observation_period' not in r['context_proposals'] for r in m['measurement_candidates'])

def test_explicit_period_and_sign():
    rows=measurement_hints('The mean price fell by -$2,400 in September quarter 2026.')
    assert rows[0]['value']=='-2400'
    assert rows[0]['context_proposals']['observation_period']['value']=='September quarter 2026'

def test_bounded_prompt_hints():
    c={'chunk_id':'C1','text':SENTENCE,'metadata':{}}
    out=bounded_candidates([c],{'description':'residential dwellings'})[0]
    assert len(out['measurement_hints'])==2
    assert out['text']==SENTENCE
    assert out['measurement_hints'][0]['proposals']['metric']=='total value of residential dwellings'

def test_worker_cancel_reaps_process(monkeypatch):
    original=asyncio.create_subprocess_exec
    children=[]
    async def spawn(*args,**kw):
        p=await original(sys.executable,'-c','import time; time.sleep(30)',**kw)
        children.append(p)
        return p
    monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
    async def run():
        task=asyncio.create_task(phase2_search.ddgs('fixture'))
        while not children:await asyncio.sleep(.01)
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
        assert children[0].returncode is not None
    asyncio.run(run())

def test_worker_result_normalization(monkeypatch):
    original=asyncio.create_subprocess_exec
    async def spawn(*args,**kw):
        return await original(sys.executable,'-c',"print('[{\"href\":\"https://example.org/a\",\"title\":\"Fixture\",\"body\":\"Evidence\"}]')",**kw)
    monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
    raw,hits=asyncio.run(phase2_search.ddgs('fixture'))
    assert len(raw)==1 and hits[0]['url']=='https://example.org/a'
