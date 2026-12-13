import asyncio
import pytest
from app import phase2_search as p

def test_dependency_fallback(monkeypatch):
    async def broken(q): raise p.SearchDependencyUnavailable('blocked')
    async def fallback(q): return {'provider':'fixture'},[{'url':'https://example.org/a','title':q}]
    monkeypatch.setattr(p,'ddgs',broken)
    monkeypatch.setattr(p,'independent_web',fallback)
    raw,hits=asyncio.run(p.general_web('fixture'))
    assert raw['provider']=='fixture' and hits[0]['title']=='fixture'

def test_dependency_circuit(monkeypatch):
    monkeypatch.setattr(p,'_ddgs_unavailable',True)
    async def forbidden(*a,**k): raise AssertionError('subprocess must not start')
    monkeypatch.setattr(p.asyncio,'create_subprocess_exec',forbidden)
    with pytest.raises(p.SearchDependencyUnavailable): asyncio.run(p.ddgs('fixture'))

def test_location_metadata_screen():
    topic='Residential property prices in Bringelly NSW Australia'
    assert not p.candidate_relevant(topic,topic,{'url':'https://doi.org/10.1/a','title':'Residential property price indices'})
    assert p.candidate_relevant(topic,topic,{'url':'https://example.org/bringelly','title':'Bringelly median house prices NSW'})
