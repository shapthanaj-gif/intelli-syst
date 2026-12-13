from app.source_registry import select_domains, matches_domain, approved_domains

def test_approval_required(monkeypatch):
    monkeypatch.delenv('AXIO_APPROVED_SOURCE_DOMAINS',raising=False)
    assert select_domains('Australia housing','rental market') == []

def test_relevant_approved_sources(monkeypatch):
    monkeypatch.setenv('AXIO_APPROVED_SOURCE_DOMAINS','dcj.nsw.gov.au,bom.gov.au,evil.example')
    assert approved_domains() == {'dcj.nsw.gov.au','bom.gov.au'}
    assert select_domains('Bringelly NSW Australia','rental rent housing') == ['dcj.nsw.gov.au']
    assert select_domains('AI malware','network security') == []

def test_domain_boundary():
    assert matches_domain('https://www.abs.gov.au/stats','abs.gov.au')
    assert not matches_domain('https://abs.gov.au.evil.example','abs.gov.au')
    assert not matches_domain('https://user@abs.gov.au/stats','abs.gov.au')
    assert not matches_domain(None,'abs.gov.au')
