from app.nli_auto_scope import ScopeReview, ScopePair, evaluate_review

def run(p,h,fields):
    return evaluate_review(p,h,ScopeReview(fields=[ScopePair(**f) for f in fields]),lambda *_:{'entailment':.99,'neutral':.005,'contradiction':.005})
def field(c,e): return dict(field='population',claim_quote=c,evidence_quote=e)
def test_matching(): assert run('Adults improved','Adults improved',[field('Adults','Adults')])['decision']=='entailment'
def test_mismatch(): assert run('Adults improved','Children improved',[field('Children','Adults')])['decision']=='not_comparable'
def test_missing(): assert run('Improved','Adults improved',[field('Adults','')])['decision']=='unresolved'
def test_invented(): assert run('Improved','Adults improved',[field('Adults','Adults')])['reason']=='invalid_scope_grounding'
def test_duplicate(): assert run('Adults improved','Adults improved',[field('Adults','Adults')]*2)['decision']=='entailment'
def test_empty(): assert run('Adults improved','Adults improved',[])['decision']=='unresolved'
def test_case_repair(): assert run('Adults improved','Adults improved',[field('adults','adults')])['decision']=='entailment'
def test_partial_mismatch():
    r=run('Adults improved','Children improved',[field('Children','Adults'),dict(field='metric',claim_quote='invented',evidence_quote='improved')]); assert r['decision']=='not_comparable' and r['rejected_fields']
def test_numeric_result_rejected():
    r=run('Rate 3%','Rate 8%',[dict(field='intervention',claim_quote='8%',evidence_quote='3%')]); assert r['decision']=='unresolved'
def test_invalid_other_field_blocks_acceptance():
    r=run('Adults improved','Adults improved',[field('Adults','Adults'),dict(field='metric',claim_quote='invented',evidence_quote='improved')]); assert r['decision']=='unresolved'
