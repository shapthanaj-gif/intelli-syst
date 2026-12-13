from app.hybrid_evidence_pilot import inventory,validate_review,Review

def row(sid,quote,start=0,chunk='c'):
    return dict(span_id=sid,quote=quote,start=start,end=start+len(quote),chunk_id=chunk,source_id=chunk,document_id=chunk,document_version=1,source_url='https://example.org')

def test_all_supported_values_and_offsets():
    r=row('S1','Revenue $ 3,260,000; growth -9.44 % and 11.28 %.',100)
    ms=inventory([r]); assert [m['value'] for m in ms]==['3260000','-9.44','11.28']
    assert ms[0]['currency'] is None
    for m in ms:assert r['quote'][m['start']-100:m['end']-100]==m['raw_value']

def test_chart_context_is_provisional():
    rows=[row('S1','The chart below shows the median house price in Example, NSW over the past 24 years to 26 Nov 2026 .'),row('S2','Current median price: $745,900',103),row('S3','How we calculate this: For individual suburbs, we use the median sale price over the 12 months prior\nto each date on the chart.',325)]
    m=inventory(rows)[0]; assert {p['field'] for p in m['context_proposals']}=={'metric','geography','reference_date','observation_window'}
    assert m['status']=='unreviewed_candidate'

def test_cross_chunk_and_invented_quotes_rejected():
    rows=[row('S1','Revenue $20'),row('S2','Example region',chunk='other')]; ms=inventory(rows)
    a=Review.model_validate({'decisions':[{'span_id':'S1','role':'direct'},{'span_id':'S2','role':'context'}],'links':[{'measurement_id':'M0001','field':'geography','span_id':'S2','quote':'Example region'},{'measurement_id':'M0001','field':'metric','span_id':'S1','quote':'profit'}]})
    _,links,errors=validate_review(a,rows,ms);assert not links and len(errors)==2

def test_qualitative_evidence_without_measurement():
    rows=[row('S1','The regulation requires written consent.')]; assert not inventory(rows)
    a=Review.model_validate({'decisions':[{'span_id':'S1','role':'direct'}]}); rr,ll,ee=validate_review(a,rows,[]);assert rr[0]['role']=='direct' and not ee

def test_missing_decision_not_direct():
    rows=[row('S1','Revenue $20')]; rr,ll,ee=validate_review(Review(decisions=[]),rows,inventory(rows));assert rr[0]['role']=='uncertain' and ee
