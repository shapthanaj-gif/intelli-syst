import json, math, random, struct
import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, JSON, text, select
from app.database.binary_embedding import encode_embedding, decode_embedding, SQLiteEmbeddingType
from app.vectorized_similarity import filter_semantic_batch, exact_filter

@pytest.mark.parametrize("value", [2**53+1, -(2**53+1), 10**400])
def test_large_integer(value):
    v=[value]+[1.0]*767
    raw=encode_embedding(v)
    assert isinstance(raw,str)
    assert decode_embedding(raw)==v

@pytest.mark.parametrize("seed", range(20))
def test_float_bits(seed):
    rng=random.Random(seed)
    v=[rng.uniform(-1,1) for _ in range(768)]
    v[0]=-0.0
    raw=encode_embedding(v)
    assert isinstance(raw,bytes)
    assert struct.pack("<768d",*v)==struct.pack("<768d",*decode_embedding(raw))

@pytest.mark.parametrize("mode", ["0","1"])
def test_json_compatibility(monkeypatch,mode):
    monkeypatch.setenv("AXIO_BINARY_EMBEDDINGS",mode)
    engine=create_engine("sqlite:///:memory:",json_serializer=lambda v:json.dumps(v,separators=(",",":")))
    try:
        m=MetaData()
        t=Table("t",m,Column("id",Integer,primary_key=True),Column("a",JSON),Column("b",SQLiteEmbeddingType()))
        m.create_all(engine)
        with engine.begin() as db:
            for i,v in enumerate([None,JSON.NULL,[2**53+1],[True],{"x":1}]):
                db.execute(t.insert().values(id=i,a=v,b=v))
            assert all(a==b for a,b in db.execute(text("SELECT a,b FROM t")))
            assert all(a==b for a,b in db.execute(select(t.c.a,t.c.b)))
    finally: engine.dispose()

@pytest.mark.parametrize("threshold", [0.35,0.8])
def test_exact_threshold(monkeypatch,threshold):
    monkeypatch.setenv("AXIO_APPROXIMATE_SCREENING","0")
    q=[1.0]+[0.0]*767
    batch=[]
    for i,d in enumerate([-1e-8,-1e-12,0,1e-12,1e-8]):
        x=threshold+d
        for j,scale in enumerate([1e-300,1.0,1e300]):
            batch.append((f"{i}-{j}",[x*scale,math.sqrt(1-x*x)*scale]+[0.0]*766))
    assert filter_semantic_batch(q,batch,threshold)==dict(exact_filter(q,batch,threshold))
