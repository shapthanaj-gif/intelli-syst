from app.evidence_context import context_hints, enrich_metadata
from app.processors import process_html
from app.content import clean_sections, build_pieces
from app.phase5_verification import Passage, provider_key, corroboration_groups


def test_data_update_is_not_publication_date():
    text='Data updated 2026-11-30. Latest trailing 12-month median. Derived from Example Agency records.'
    m=enrich_metadata({'published_date':None},text)
    assert m['published_date'] is None
    assert m['evidence_context']['data_update_dates']==[{'date':'2026-11-30','quote':'Data updated 2026-11-30'}]
    assert 'trailing 12-month' in m['evidence_context']['observation_period_mentions']
    assert m['evidence_context']['attribution_mentions']


def test_invalid_dates_and_unlabelled_dates_not_promoted():
    assert not context_hints('Data updated 2026-02-30. Retrieved 2026-12-01.')['data_update_dates']


def test_nested_table_preserves_headings_and_column_labels():
    body=b'<main><div><div><h2>Observations</h2><table><tr><th>Year</th><th>Value</th></tr><tr><td>2025</td><td>42</td></tr></table><h2>References</h2><p>NOISE</p><h2>Methods</h2><p>Survey data.</p></div></div></main>'
    result=process_html(body,'https://example.org')
    assert 'Year: 2025 | Value: 42' in result['text']
    assert 'NOISE' not in result['text']
    chunks=build_pieces(clean_sections(result['sections'],'webpage'))
    assert any(c['section']=='Observations' and 'Value: 42' in c['text'] for c in chunks)
    assert any(c['section']=='Methods' for c in chunks)


def test_common_provider_is_not_independent_corroboration():
    text='Source: Example Agency records. Observed value 42.'
    p=Passage(chunk_id='a',quote='Observed value 42.',original_provider='Example Agency',provider_quote='Source: Example Agency records.')
    key=provider_key(p,text)
    assert key=='example agency'
    assert provider_key(p,'No attribution in this chunk.') is None
    assert len(corroboration_groups([{'source_id':'a','original_provider':key},{'source_id':'b','original_provider':key}]))==1
    assert len(corroboration_groups([{'source_id':'a'},{'source_id':'b'}]))==2


def test_complex_table_does_not_invent_column_mapping():
    body=b'<main><table><tr><th colspan="2">Results</th></tr><tr><td>A</td><td>42</td></tr></table></main>'
    result=process_html(body,'https://example.org')
    assert 'A | 42' in result['text'] and 'Results: A' not in result['text']
