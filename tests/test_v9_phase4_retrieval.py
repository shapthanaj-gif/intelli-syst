import math
from types import SimpleNamespace
from app.phase4_knowledge import valid_vector, cosine, rank_fusion, diverse_ranked


def test_phase4_vector_validation():
    assert valid_vector([1.0]+[0.0]*767)
    for v in (None, [], [0.0]*768, [float('nan')]*768, [float('inf')]*768, ['1']*768, [True]*768):
        assert not valid_vector(v)
    assert cosine([1,0],[1,0])==1
    assert cosine([1,0],[-1,0])==-1
    assert cosine([1,0],[float('nan'),0])==0


def test_phase4_rank_fusion():
    scores=rank_fusion({'a':.9,'b':.8,'c':0},{'b':.9,'d':.8})
    assert scores['b']>scores['a'] and scores['b']>scores['d']
    assert 'c' not in scores
    assert rank_fusion({'a':1,'b':1},{})['a']==rank_fusion({'a':1,'b':1},{})['b']


def test_phase4_diversity_limits():
    rows=[SimpleNamespace(chunk_id=str(i),source_id=s,content_hash=h,rank=r) for i,(s,h,r) in enumerate([('a','x',1),('a','y',.9),('b','z',.8),('c','w',.1)])]
    assert diverse_ranked(rows,lambda c:c.rank,0)==[]
    assert [c.chunk_id for c in diverse_ranked(rows,lambda c:c.rank,3)]==['0','2','1']
