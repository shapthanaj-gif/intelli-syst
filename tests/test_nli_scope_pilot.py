from app.nli_scope import compare

def infer(p,h):return {'entailment':.98,'neutral':.01,'contradiction':.01}
def forbidden(p,h):raise AssertionError('should not infer')
def run(a,b,fn=infer):return compare('evidence','claim',a,b,['metric'],fn)
def test_same():assert run({'metric':' Precision '},{'metric':'precision'})['decision']=='entailment'
def test_mismatch():assert run({'metric':'precision'},{'metric':'recall'},forbidden)['decision']=='not_comparable'
def test_missing():assert run({}, {'metric':'precision'},forbidden)['decision']=='unresolved'
def test_unknown():assert run({'metric':'unknown'},{'metric':'unknown'},forbidden)['nli_called'] is False
def test_error():assert run({'metric':'precision'},{'metric':'precision'},forbidden)['reason']=='inference_error'
def test_low_score():assert run({'metric':'precision'},{'metric':'precision'},lambda p,h:{'entailment':.6,'neutral':.3,'contradiction':.1})['decision']=='unresolved'
def test_invalid():assert run({'metric':'precision'},{'metric':'precision'},lambda p,h:{'entailment':1.5,'neutral':0,'contradiction':0})['decision']=='unresolved'
def test_no_fields():assert compare('a','b',{}, {},[],forbidden)['nli_called'] is False
