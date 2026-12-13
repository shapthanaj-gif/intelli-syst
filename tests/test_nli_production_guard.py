import asyncio
from app import nli_production_guard as guard

def test_expired_deadline():
    assert asyncio.run(guard.review_conflict('a','b',None,0))['decision']=='unresolved'

def test_model_failure(monkeypatch):
    def fail(): raise RuntimeError('model unavailable')
    monkeypatch.setattr(guard,'local_model',fail)
    assert asyncio.run(guard.review_conflict('a','b',None,1))['decision']=='unresolved'

def test_guard_propagates_decision(monkeypatch):
    monkeypatch.setattr(guard,'local_model',lambda:None)
    async def fake(*args): return {'decision':'not_comparable'}
    monkeypatch.setattr(guard,'assess_pair',fake)
    assert asyncio.run(guard.review_conflict('a','b',None,1))['decision']=='not_comparable'
