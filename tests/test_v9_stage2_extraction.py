import asyncio
from app.evidence_extraction import split_spans, prepare, validate, extract, Extraction

REQ={'requirement_id':'IR-1','description':'Current latency and test period'}
C=[{'chunk_id':'chunk-1','source_id':'source-1','document_id':'doc-1','document_version':1,'metadata':{'source_url':'https://example.org'},'text':'Median latency was 2.5 ms. Tests ran in June 2025.\nLimitations: small sample.'}]

def test_exact_spans():
    text=C[0]['text']
    spans=list(split_spans(text))
    assert len(spans)==3
    assert all(text[a:b]==q for a,b,q in spans)
    assert '2.5' in spans[0][2]

def test_long_spans():
    text='x'*900
    spans=list(split_spans(text))
    assert ''.join(q for a,b,q in spans)==text
    assert all(len(q)<=400 for a,b,q in spans)

def test_select_and_reject():
    _, index=prepare(REQ,C)
    result=Extraction(selections=[{'span_id':'C1S1','role':'direct'},{'span_id':'C1S1','role':'context'},{'span_id':'C9S9','role':'direct'}])
    good,bad=validate(result,index,C)
    assert good[0]['quote']=='Median latency was 2.5 ms.'
    assert good[0]['status']=='unreviewed_evidence_candidate'
    assert [x['reason'] for x in bad]==['duplicate_span_id','unknown_span_id']

def test_source_mismatch():
    _, index=prepare(REQ,C)
    index['C1S1']['quote']='fabricated'
    good,bad=validate(Extraction(selections=[{'span_id':'C1S1','role':'direct'}]),index,C)
    assert not good and bad[0]['reason']=='source_span_mismatch'

def test_independent_selection():
    class Gateway:
        async def generate_json(self,prompt,payload,schema,**kwargs):
            return schema(selections=[{'span_id':'C1S2','role':'context'}])
    result=asyncio.run(extract(REQ,C,Gateway()))
    assert result['accepted_candidates'][0]['quote']=='Tests ran in June 2025.'
    assert 'sufficient' not in result

def test_empty_input():
    result=asyncio.run(extract(REQ,[],None))
    assert result['status']=='no_candidates_selected'
