from app.criterion_retrieval import select_candidates, retrieve_criteria
import pytest

def row(cid, source):
    return {"chunk_id":cid,"source_id":source,"text":cid}

def test_diverse_selection():
    a,b,c=row("a","s1"),row("b","s1"),row("c","s2")
    result=select_candidates([[a,b,c]],2)
    assert result == [a,c]

def test_criterion_coverage():
    a,b,c=row("a","s1"),row("b","s2"),row("c","s3")
    result=select_candidates([[a,b],[c]],2)
    assert c in result

def test_dedup_and_identity():
    a=row("a","s1")
    assert select_candidates([[a],[a]],4)==[a]
    assert select_candidates([[a]],0)==[]

@pytest.mark.asyncio
async def test_focused_retrieval_preserves_ids():
    calls=[]
    async def retrieve(rid, req, gateway, k):
        calls.append((rid,req,k))
        return [row(str(len(calls)),str(len(calls)))]
    req={"description":"overview","requirement_id":"IR-1","subtopic_id":"SUB-1",
         "search_context":"topic","acceptance_criteria":["historical evidence"]}
    result=await retrieve_criteria("RES-1",req,None,4,retrieve,10)
    assert len(result)==2
    assert calls[1][1]["description"]=="historical evidence"
    assert calls[1][1]["requirement_id"]=="IR-1"
    assert calls[1][0]=="RES-1"
    assert req["description"]=="overview"
