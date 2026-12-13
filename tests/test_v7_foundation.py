from app.processors import process_html
from app.content import clean_sections
from app.phase5_verification import compact_candidate
from app.schemas import Section

def test_resource_discovery_preserves_provenance_without_fetch():
    result=process_html(b'<main><h1>Data</h1><p>Observed value 42.</p><img src="/chart.png" alt="Annual trend"><a href="/data.csv">Data</a><a href="/map">Regional map</a><a href="javascript:alert(1)">Bad</a><a href="/study.pdf">Study</a></main>','https://example.org/page')
    sections=clean_sections(result['sections'],'webpage')
    resources=Section(**sections[0]).resources
    assert {r['kind'] for r in resources}=={'image','dataset','map','pdf'}
    assert all(r['status']=='discovered_not_acquired' and r['parent_url']=='https://example.org/page' for r in resources)

def test_noise_cleaning_retains_short_facts_and_resources():
    sections=clean_sections([{'heading':None,'text':'Search ABS\nPrint','resources':[{'url':'https://example.org/data.csv'}]},{'heading':'Results','text':'Value: 42\nBack to top\n{{ panels.length }}'}],'webpage')
    assert len(sections)==1 and sections[0]['text']=='Value: 42'
    assert sections[0]['resources']

def test_compact_candidate_preserves_exact_quote():
    c={'chunk_id':'C','text':'Exact observation: 42.','metadata':{'source_url':'https://example.org','retrieved_at':'2026-12-01','evidence_context':{'redundant':'x'*1000}}}
    out=compact_candidate(c)
    assert out['text']==c['text'] and out['metadata']['source_url']==c['metadata']['source_url']
    assert 'evidence_context' not in out['metadata']
