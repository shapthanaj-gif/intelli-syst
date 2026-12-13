import asyncio
from app.evidence_assessment_pilot import literal_value, assess, Review
from test_v9_combined_assessment import Gateway, REQ, chunk

def test_literal_wrappers():
    assert literal_value('745,900','Current price: $745,900')=='$745,900'
    assert literal_value('3,260,000','Price $ 3,260,000')=='$ 3,260,000'
    assert literal_value('-9.44','Growth -9.44 %')=='-9.44 %'
    assert literal_value('5','5 people and 5%')=='5'
    assert literal_value('5','15%')=='5'

def test_preflight_skips_model_when_incomplete():
    class Missing(Gateway):
        async def generate_json(self,prompt,payload,schema,**kw):
            assert schema.__name__!='Sufficiency'
            if schema is Review: return schema(decisions=[])
            return await super().generate_json(prompt,payload,schema,**kw)
    r=asyncio.run(assess(REQ,[chunk('a'),chunk('b')],Missing()))
    assert r['assessment_status']=='skipped_preflight'
    assert r['assessment'] is None and not r['sufficient']
    assert 'incomplete_processing' in r['blocking_reasons']
