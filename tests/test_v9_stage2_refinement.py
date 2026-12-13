from app.evidence_extraction import axis_noise, split_spans, prepare, extract
import asyncio

def chunk(i,text):
    return dict(chunk_id=f'chunk{i}',source_id=f'source{i}',document_id=f'doc{i}',document_version=1,metadata={'source_url':f'https://example.org/{i}'},text=text)
REQ={'requirement_id':'IR-1','description':'Median latency and test period'}
AXIS='0 500K 1M 2M 3M 2003 2004 2005 2006'

def test_axis_filter():
    assert axis_noise(AXIS)
    assert not axis_noise('Year | 2003 | 2004 | 2005 | 1M | 2M | 3M')
    _,index=prepare(REQ,[chunk(1,AXIS+'\nMedian latency was 5 ms.')])
    assert all(r['quote']!=AXIS for r in index.values())

def test_wrapped_methodology():
    text='Measured over 12 months prior\nto each test date.'
    assert list(split_spans(text))==[(0,len(text),text)]

def test_source_coverage_and_hints():
    payload,index=prepare(REQ,[chunk(1,'Median latency was $5.'),chunk(2,'Median latency was $7.')])
    assert len(payload['candidates'])==2
    assert all(c['hints'] for c in payload['candidates'])
    assert {r['source_id'] for r in index.values()}=={'source1','source2'}

def test_unselected_not_accepted():
    class Gateway:
        async def generate_json(self,prompt,payload,schema,**kwargs):
            return schema(selections=[{'span_id':'C1S1','role':'direct'}])
    result=asyncio.run(extract(REQ,[chunk(1,'Median latency was 5 ms.'),chunk(2,'Median latency was 7 ms.')],Gateway()))
    assert result['unselected_source_ids']==['source2']
    assert len(result['accepted_candidates'])==1
    assert result['unselected_shortlist'][0]['status']=='unreviewed_shortlist_only'
