import asyncio
from app.phase5_atomic import review_atomic,AtomicPlan,AtomicAnswer,ParentReview
from app.nli_auto_scope import evaluate_review,ScopeReview

E=[{'id':'C1S1','role':'direct','text':'Adults improved by 75%.'}]
D={'C1S1':{'chunk_id':'c1'}}
C={'c1':'Adults improved by 75%.'}
M={'c1':{'title':'Study'}}
async def yes(p,c): return True
async def no(p,c): return False

def run(status='answered',claim='Adults improved by 75%.',ids=None,parent=True,verify=yes,questions=None):
    async def call(prompt,body,schema,n):
        if schema is AtomicPlan: return schema(questions=questions or ['What improvement?'])
        if schema is AtomicAnswer: return schema(status=status,claim=claim,direct_ids=ids if ids is not None else ['C1S1'],reason='fixture')
        assert schema is ParentReview
        return schema(complete=parent,reason='fixture')
    return asyncio.run(review_atomic(call,{},'Reported improvement',E,D,C,M,verify))

def test_grounded_answer(): assert run()==(True,['C1S1'],[])
def test_missing_answer(): assert not run(status='missing')[0]
def test_invented_id(): assert not run(ids=['fake'])[0]
def test_invented_number(): assert not run(claim='Adults improved by 80%.')[0]
def test_nli_rejects(): assert not run(verify=no)[0]
def test_parent_rejects(): assert not run(parent=False)[0]
def test_duplicate_plan(): assert not run(questions=['What?','What?'])[0]
def test_swapped_scope():
    p='Upstream water contained 3 mg/L.'; h='Downstream water contained 3 mg/L.'
    r=ScopeReview(fields=[{'field':'geography','claim_quote':'Upstream','evidence_quote':'Downstream'}])
    assert evaluate_review(p,h,r,lambda *_:None)['decision']=='not_comparable'
def test_result_bearing_scope_is_unresolved():
    p='Inflation was 3%.'; h='Inflation was 8%.'
    r=ScopeReview(fields=[{'field':'entity','claim_quote':h,'evidence_quote':p}])
    assert evaluate_review(p,h,r,lambda *_:None)['decision']=='unresolved'
def test_negation_scope_is_unresolved():
    p='Adults improved.'; h='Adults did not improve.'
    r=ScopeReview(fields=[{'field':'entity','claim_quote':h,'evidence_quote':p}])
    assert evaluate_review(p,h,r,lambda *_:None)['decision']=='unresolved'
