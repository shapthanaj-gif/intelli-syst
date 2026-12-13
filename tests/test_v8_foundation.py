from app.phase5_verification import bounded_candidates
from app.config.settings import Settings

def test_bounded_verbatim_windows():
    candidates=[{'chunk_id':str(i),'text':'irrelevant '*400+'housing supply in fixture area. '*25,'metadata':{'title':'x'*500}} for i in range(5)]
    result=bounded_candidates(candidates,{'description':'housing supply fixture area'})
    assert len(result)==4
    assert sum(len(c['text']) for c in result)<=3200
    assert all(c['text'] in candidates[i]['text'] and 'housing supply' in c['text'] for i,c in enumerate(result))
    assert all(len(c['metadata']['title'])<=240 for c in result)

def test_verification_output_configuration(monkeypatch):
    monkeypatch.setenv('AXIO_VERIFICATION_OUTPUT_TOKENS','512')
    assert Settings().verification_output_tokens==512
