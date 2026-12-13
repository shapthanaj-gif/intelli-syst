from app.evidence_intelligence import normalize_provider, known_groups, measurement_summary, scope_differences
from app.phase5_verification import corroboration_groups

def test_provider_normalization():
    assert normalize_provider('  Example   Agency. ')=='example agency'

def test_unknown_origins_do_not_count():
    assert known_groups(['',None,'Agency',' agency. '])=={'agency'}

def test_enabled_corroboration(monkeypatch):
    monkeypatch.setenv('AXIO_EVIDENCE_INTELLIGENCE','1')
    rows=[{'source_id':'A'},{'source_id':'B','original_provider':'Agency'},{'source_id':'C','original_provider':'agency.'}]
    monkeypatch.setenv('AXIO_STRICT_PROVIDER_INDEPENDENCE','0')
    assert corroboration_groups(rows)=={('source','A'),('provider','agency')}
    monkeypatch.setenv('AXIO_STRICT_PROVIDER_INDEPENDENCE','1')
    assert corroboration_groups(rows)=={('provider','agency')}

def test_measurement_currency():
    a=measurement_summary('AUD 1.2 million')
    assert a[0]['currency']=='AUD' and float(a[0]['value'])==1200000

def test_ambiguous_currency():
    assert measurement_summary('$100')[0]['currency'] is None

def test_scope_missing_not_difference():
    assert scope_differences({'observation_period':'2025'},{})==[]
    assert scope_differences({'observation_period':'2025'},{'observation_period':'2026'})==['observation_period']
