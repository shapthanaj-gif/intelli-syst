"""Ranking hints only: never authorize evidence or alter source text."""
import re
from collections import Counter
STOP=set('the and for with about from find research current latest information data evidence what where how are was were of in on to a an is'.split())
def terms(text):
    return {w.rstrip('s') for w in re.findall(r'[^\W_]+', str(text).casefold()) if len(w)>2 and w not in STOP}
def relevance(text, question, section=''):
    q=terms(question); t=terms(text)
    if not q: return 0.0
    overlap=len(q&t)/len(q)
    lines=[x for x in text.splitlines() if x.strip()]
    noise=sum(bool(re.search(r'\b(login|subscribe|privacy policy|cookie settings|advertisement|calculator|sign up)\b',x,re.I)) for x in lines)/max(1,len(lines))
    # Reward local co-occurrence, not isolated page-wide keywords or arbitrary numbers.
    local=max((len(q&terms(x))/len(q) for x in re.split(r'\n|(?<=[.!?])\s+',text)),default=0)
    from app.final_evidence import enabled, measurement_priority
    bonus=max((measurement_priority(x,question,section) for x in lines),default=0) if enabled() else 0
    return .50*overlap+.35*local+.15*len(q&terms(section))/len(q)-.55*noise+bonus

def rank_pool(pools, req, limit):
    rows={}; ranks={}
    for pool in pools:
        for i,row in enumerate(pool):
            cid=row['chunk_id'];rows.setdefault(cid,row);ranks[cid]=min(i,ranks.get(cid,i))
    chosen=[]; counts=Counter(); seen=set()
    while rows and len(chosen)<limit:
        def score(cid):
            r=rows[cid]; m=r.get('metadata') or {}; text=r['text']
            return (relevance(text,req['description'],m.get('section',''))+.20/(1+ranks[cid])-.12*counts[r['source_id']],-ranks[cid],cid)
        cid=max(rows,key=score);r=rows.pop(cid);key=(r['source_id'], ' '.join(r['text'].casefold().split()))
        if key in seen:continue
        seen.add(key);chosen.append(r);counts[r['source_id']]+=1
    return chosen


