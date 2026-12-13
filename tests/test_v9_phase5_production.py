import asyncio,json
import pytest
from app.phase5_engine import assess_requirement, Decision, CriterionReview, QualityReview
from app.phase5_integrated import Classification

REQ={'requirement_id':'IR-1','description':'Reported study outcomes','required_evidence':['Direct findings with scope']}
def candidate(i,text):
    return {'chunk_id':i,'source_id':i,'document_id':i,'document_version':1,'text':text,'metadata':{'source_url':f'https://{i}.example.org','title':'Study'}}
class Model:
    def __init__(self,**overrides): self.overrides=overrides;self.calls=[]
    async def generate_json(self,prompt,body,schema,**kw):
        self.calls.append(schema); data=json.loads(body)
        if schema is Classification:
            return schema(decisions=[{'span_id':s['id'],'role':'context' if 'Method' in s['text'] else 'direct'} for s in data['spans']])
        direct=[e['id'] for e in data['evidence'] if e['role']=='direct']
        if schema is CriterionReview:
            ids=self.overrides.get('direct_ids',direct)
            covered=self.overrides.get('coverage',True)
            return schema(covered=bool(covered),direct_ids=ids if covered else [])
        if schema is Decision:
            ids = self.overrides.get('direct_ids', direct)
            covered = bool(self.overrides.get('coverage', True))
            chosen = list(dict.fromkeys(ids)) if covered else []
            selected_sources = {
                e['source'] for e in data['evidence']
                if e['id'] in chosen and e['role'] == 'direct'
            }
            context = [
                e['id'] for e in data['evidence']
                if e['role'] != 'direct'
                and e['source'] in selected_sources
            ][:max(0, 8-len(chosen))]

            dims = self.overrides.get(
                'dimensions',
                {k: 'adequate' for k in (
                    'relevance', 'evidence_strength',
                    'source_authority', 'freshness',
                    'agreement', 'directness'
                )}
            )

            return schema(
                coverage=[
                    {
                        'criterion_id': cid,
                        'covered': covered,
                        'direct_ids': ids if covered else []
                    }
                    for cid in data['criteria']
                ],
                direct_ids=chosen,
                context_ids=context,
                dimensions={
                    k: dims.get(k, 'unknown')
                    for k in (
                        'relevance', 'evidence_strength',
                        'source_authority', 'freshness',
                        'agreement', 'directness'
                    )
                },
                sufficient=True,
                reason='Fixture assessment',
                comparison=self.overrides.get(
                    'comparison', 'not_applicable'
                ),
                conflict_ids=self.overrides.get(
                    'conflict_ids', []
                )
            )

        assert schema is QualityReview
        dims=self.overrides.get('dimensions',{k:'adequate' for k in ('relevance','evidence_strength','source_authority','freshness','agreement','directness')})
        values={k:dims.get(k,'unknown') for k in ('relevance','evidence_strength','source_authority','freshness','agreement','directness')}
        return schema(**values,sufficient=True,reason='Fixture assessment',comparison=self.overrides.get('comparison','not_applicable'),conflict_ids=self.overrides.get('conflict_ids',[]))

def run(model, texts):
    return asyncio.run(assess_requirement(REQ,[candidate(str(i),t) for i,t in enumerate(texts)],model,10))

def test_production_reference_only_qualitative():
    a=run(Model(),['Participants reported improved mobility.\nMethod: structured interview.','Independent study reported improved movement.'])
    assert a.sufficient and len(a.passages)==3 and a.passages[1].role=='direct' and a.passages[2].role=='context'

def test_unknown_dimensions_block():
    a=run(Model(dimensions={}),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient

def test_unknown_numeric_comparison_blocks():
    a=run(Model(),['The reported improvement was 75%.','The reported improvement was 80%.'])
    assert not a.sufficient and a.dimensions.agreement=='unknown'

def test_one_source_retains_direct_passages_without_final_call():
    m=Model();a=run(m,['Participants reported improved mobility.'])
    assert not a.sufficient and a.passages and m.calls==[Classification]

def test_invalid_id_rejected():
    a=run(Model(direct_ids=['C1S1','invented']),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and len(a.passages)==1 and 'invalid_criterion_reference:invented' in a.reason

def test_identical_excerpts_do_not_corroborate():
    a=run(Model(),['Participants reported improved mobility.']*2)
    assert not a.sufficient

def test_potential_conflict_preserves_exact_chunk_ids():
    a=run(Model(comparison='conflict',conflict_ids=['C1S1','C2S1']),['The reported improvement was 75%.','The reported improvement was 80%.'])
    assert not a.sufficient and len(a.conflicts)==1
    assert (a.conflicts[0].chunk_a,a.conflicts[0].chunk_b)==('0','1')

def test_cross_source_context_cannot_authorize():
    a=run(Model(direct_ids=['C1S1','C2S1'],context_ids=['C3S2']),['Participants reported improved mobility.','Independent study reported improved movement.','Another finding was reported.\nMethod: structured interview.'])
    assert a.sufficient
    assert len(a.passages)==2 and all(p.role=='direct' for p in a.passages)


@pytest.mark.parametrize('comparison,ids', [('conflict',['C1S1','invented']),('conflict',['C1S1','C1S1']),('conflict',[]),('compatible',['C1S1','C2S1'])])
def test_invalid_conflict_recovery(comparison,ids):
    a=run(Model(comparison=comparison,conflict_ids=ids),['The reported improvement was 75%.','The reported improvement was 80%.'])
    assert not a.sufficient and not a.conflicts and len(a.passages)==2
    assert 'invalid_conflict_references' in a.reason and a.dimensions.agreement=='unknown'

def test_invalid_context_and_duplicate_direct_recovery():
    a=run(Model(direct_ids=['C1S1','C1S1','C2S1'],context_ids=['invented','C1S1']),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and len(a.passages)==2 and 'invalid_criterion_reference' in a.reason

class BadClassification(Model):
    async def generate_json(self,prompt,body,schema,**kw):
        a=await super().generate_json(prompt,body,schema,**kw)
        if schema is Classification and a.decisions[0].span_id=='C1S1':
            a.decisions.append(a.decisions[0])
        return a

def test_invalid_classification_preserves_other_source():
    a=run(BadClassification(),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and len(a.passages)==1 and a.passages[0].chunk_id=='1'
    assert 'classification:invalid_decision' in a.reason

def test_missing_criterion_cannot_authorize():
    a=run(Model(coverage=[]),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and 'Uncovered criteria: R1, R2' in a.reason and len(a.passages)==2

def test_invented_criterion_cannot_authorize():
    a=run(Model(direct_ids=['R99']),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and 'invalid_criterion_reference:R99' in a.reason

def test_explicit_different_geography_not_conflict():
    a=run(Model(comparison='conflict',conflict_ids=['C1S1','C2S1']),['Median house price in Sydney was $750,000.','Median house price in Melbourne was $850,000.'])
    assert not a.sufficient and not a.conflicts and 'different explicit scope (geography)' in a.reason

@pytest.mark.parametrize('a,b', [({'geography':'Canada'},{'geography':'Australia'}),({'observation_period':'June quarter 2025'},{'observation_period':'June quarter 2026'}),({'currency':'AUD'},{'currency':'USD'}),({'observation_window':'12 months'},{'observation_window':'3 months'})])
def test_scope_mismatch(a,b):
    from app.phase5_engine import scope_difference
    assert scope_difference(a,b)
    assert not scope_difference(a,{})

def test_shared_heading_geographic_scope():
    from app.phase5_engine import scope_hints, scope_difference
    a='In the June quarter 2025, the price of a three-bedroom house in Cobbitty - Bringelly:\nincreased by 6.5% to $1,172,000'
    b='In the June quarter 2025, the price of a three-bedroom house in Bringelly - Green Valley:\nincreased by 1.7% to $956,000'
    x=scope_hints({'quote':a.splitlines()[1]},a)
    y=scope_hints({'quote':b.splitlines()[1]},b)
    assert scope_difference(x,y)==['geography']


def test_generic_quality_policy_not_a_content_criterion():
    from app.phase5_engine import criteria_for, QUALITY_POLICY
    assert criteria_for({'description':'Historical trends','required_evidence':[QUALITY_POLICY,'Sales volume']}) == {'R1':'Historical trends','R2':'Sales volume'}


def test_quality_schema_requires_every_dimension():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        QualityReview(sufficient=True,reason='Missing dimensions',comparison='compatible',conflict_ids=[])

def test_criterion_requires_explicit_fields():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        CriterionReview(covered=True)

def test_numerical_matching_fixture_uses_explicit_comparison():
    a=run(Model(comparison='compatible'),['The reported improvement was 75%.','An independent study reported improvement of 75%.'])
    assert a.sufficient

class ReviewTimeout(Model):
    async def generate_json(self,prompt,body,schema,**kw):
        if schema in (QualityReview, Decision):
            raise asyncio.TimeoutError()
        return await super().generate_json(prompt,body,schema,**kw)

def test_quality_timeout_retains_exact_evidence():
    a=run(ReviewTimeout(),['Participants reported improved mobility.','Independent study reported improved movement.'])
    assert not a.sufficient and a.processing_error==('combined_review:TimeoutError' if __import__('os').getenv('AXIO_FAST_REVIEW','0')=='1' else 'quality:TimeoutError') and len(a.passages)==2

def test_provider_attribution_is_verbatim_and_shared_provider_blocks():
    a=run(Model(),['Participants reported improved mobility.\nSource: Trial Registry','Independent study reported improved movement.\nSource: Trial Registry'])
    assert not a.sufficient
    assert all(p.original_provider=='Trial Registry' and p.provider_quote=='Source: Trial Registry' for p in a.passages)

def test_ambiguous_provider_not_guessed():
    from app.phase5_engine import explicit_provider
    assert explicit_provider('Source: A registry\nSource: B registry')==('','')

def test_context_cap_does_not_reject_before_review():
    m=Model();a=run(m,['Participants reported improved mobility.\n'+'\n'.join('Method: structured interview number '+str(i)+'.' for i in range(5)), 'Independent study reported improved movement.\n'+'\n'.join('Method: observation protocol number '+str(i)+'.' for i in range(5))])
    assert a.sufficient and len(a.passages)==8 and (QualityReview in m.calls or Decision in m.calls)
