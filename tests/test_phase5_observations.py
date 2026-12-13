import asyncio
from app.phase5_observations import build_observations,review_observations,BatchReview,QuestionPlan,CoverageReview,grouped,PlanAudit,numbers,ground_finding
E=[{'id':'A','text':'Adults improved by 75%.'},{'id':'B','text':'Children improved by 80%.'}]
D={'A':{'chunk_id':'a'},'B':{'chunk_id':'b'}}
C={'a':E[0]['text'],'b':E[1]['text']}
R=build_observations(E,D,C,{})
async def yes(p,c): return True
async def no(p,c): return False

def run(claim='Adults improved by 75%.',ids=None,status='answered',complete=True,verify=yes,questions=None,question_id='Q1',records=R,audit=None):
    calls=[]
    async def call(prompt,body,schema,n):
        calls.append(schema)
        if schema is QuestionPlan:
            assert 'sources' not in body and 'observations' not in body
            return schema(questions=questions or ['Outcome?'])
        if schema is PlanAudit: return schema(**(audit or {'complete':True}))
        if schema is CoverageReview: return schema(complete=complete)
        assert schema is BatchReview
        return schema(findings=[dict(question_id=question_id,claim=claim,ids=['A'] if ids is None else ids,status=status)])
    result=asyncio.run(review_observations(call,{},'Outcome',records,verify))
    assert calls[:2]==[QuestionPlan,PlanAudit]
    if len(calls)>2: assert calls[2] is BatchReview
    return result

def test_grounded(): assert run()==(True,['A'],[])
def test_missing(): assert not run(status='missing')[0]
def test_unknown_id(): assert not run(ids=['Z'])[0]
def test_wrong_number(): assert not run(claim='Adults improved by 80%.')[0]
def test_cross_source(): assert not run(ids=['A','B'])[0]
def test_nli_reject(): assert not run(verify=no)[0]
def test_incomplete_parent(): assert not run(complete=False)[0]
def test_ambiguous_quote(): assert not build_observations(E[:1],D,{'a':C['a']+' '+C['a']},{})
def test_partial_preserved(): assert run(status='partial')==(False,['A'],['Outcome?'])
def test_missing_question(): assert run(questions=['Outcome?','Period?'])==(False,['A'],['Period?'])
def test_invented_question(): assert not run(question_id='Q9')[0]
def test_context_preserved():
    source='Heading: adults in study. '+'x'*200+' '+C['a']+' '+'y'*200+' Method: 12 months.'
    records=build_observations(E[:1],D,{'a':source},{})
    assert records['A']['context']==source
    assert grouped(records)[0]['context']==source

def test_context_not_duplicated():
    e=E+[{'id':'C','text':'Method: survey.'}]
    d={**D,'C':{'chunk_id':'a'}}
    r=build_observations(e,d,{**C,'a':C['a']+' Method: survey.'},{})
    assert len(grouped(r))==2 and len(grouped(r)[0]['spans'])==2

def test_partial_still_requires_nli(): assert run(status='partial',verify=no)==(False,[],['Outcome?'])


def test_audit_missing_question():
    assert run(audit={'complete':False,'missing_questions':['Period?']})==(False,['A'],['Period?'])
def test_audit_no_repair():
    assert not run(audit={'complete':False})[0]
def test_audit_inconsistent():
    assert not run(audit={'complete':True,'missing_questions':['Period?']})[0]
def test_numeric_format():
    assert numbers('$745,900.00 and +11.280%')==numbers('$745900 and 11.28 %')
def test_numeric_sign():
    assert numbers('−9.44%')!=numbers('9.44%')
def test_span_first():
    seen=[]
    async def check(p,c):
        seen.append(p); return True
    assert asyncio.run(ground_finding(R,['A'],C['a'],check))[0]
    assert seen==[C['a']]
def test_context_fallback():
    r={'A':{**R['A'],'context':C['a']+' Method: 12 months.'}}
    seen=[]
    async def check(p,c):
        seen.append(p); return '12 months' in p
    assert asyncio.run(ground_finding(r,['A'],'Adults improved by 75% over 12 months.',check))[0]
    assert seen==[r['A']['context']]
def test_no_numeric_bypass():
    assert not asyncio.run(ground_finding(R,['A'],'Adults improved by 80%.',yes))[0]
