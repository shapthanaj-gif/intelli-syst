import json
from pathlib import Path
from app.evidence_assessment_pilot import Review, grounded_observations, compare, number

def test_diagnostic_replay():
    data=json.loads((Path(__file__).parent/'fixtures/phase5_grounding_replay.json').read_text())
    accepted=[]; errors=[]
    for i,d in enumerate(data):
        rows={s['id']:dict(quote=s['text'],source_id=str(i),chunk_id=str(i)) for s in d['input']['spans']}
        review=Review.model_validate(d['parsed_model_review'])
        a,e=grounded_observations(review,rows,{x.span_id:x.role for x in review.decisions}); accepted+=a; errors+=e
    assert [x['value'] for x in accepted]==['745900','3260000','17','1.38','-9.44']
    assert accepted[0]['unit']==accepted[1]['unit']=='$'
    assert accepted[1]['geography']=='' and accepted[1]['metric']==''
    assert len([e for e in errors if e['reason']=='invalid_numeric_format'])==2
    assert all(x['status']=='provisional_numeric_candidate' for x in accepted)
    assert compare(accepted)[0]['status']=='unknown_comparability'

def test_numeric_wrappers():
    assert number('$ 3,260,000')==3260000
    assert str(number('−9.44 %'))=='-9.44'
    assert number('24 years to 26 Nov 2026') is None
    assert number('') is None

def test_ambiguous_currency_not_comparable():
    a=dict(span_id='a',source_id='a',role='direct',metric='price',geography='A',population='houses',period='2025',unit='$',methodology='median',value='10')
    b=dict(a,span_id='b',source_id='b',value='20')
    assert compare([a,b])[0]['status']=='unknown_comparability'
