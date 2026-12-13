"""Bounded criterion retrieval; ranking is not evidence verification."""
import asyncio
from collections import Counter
from app.llm.gateway import BudgetExceeded

def select_candidates(pools, limit):
    rows = {}
    ranks = {}
    for i, pool in enumerate(pools):
        for rank, row in enumerate(pool):
            cid = row["chunk_id"]
            rows.setdefault(cid, row)
            ranks.setdefault(cid, {}).setdefault(i, rank)
    chosen = []
    sources = Counter()
    covered = set()
    while rows and len(chosen) < limit:
        def priority(cid):
            r = ranks[cid]
            return (bool(set(r)-covered),
                    sources[rows[cid]["source_id"]] == 0,
                    sum(1/(1+j) for j in r.values()),
                    -min(r.values()), cid)
        cid = max(rows, key=priority)
        row = rows.pop(cid)
        chosen.append(row)
        sources[row["source_id"]] += 1
        covered.update(ranks[cid])
    return chosen

async def retrieve_criteria(rid, req, gateway, k, retrieve, timeout):
    from app.phase5_engine import criteria_for
    limit = min(4, max(0, k))
    if not limit:
        return []
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    pool_size = max(limit, 32) if __import__("os").getenv("AXIO_ADAPTIVE_EVIDENCE","0")=="1" else max(limit, 8)
    baseline = await asyncio.wait_for(retrieve(rid, req, gateway, k=pool_size),
                                      timeout=max(.001, timeout * .5))
    pools = [baseline]
    criteria = list(criteria_for(req).values())
    # Description is already covered by the baseline; cap extra scans.
    extra = [c for c in criteria if c != req["description"]][:3]
    for i, criterion in enumerate(extra):
        remaining = deadline - loop.time()
        if remaining <= .05:
            break
        focused = {**req, "description": criterion,
                   "search_context": " ".join(filter(None, [req.get("search_context"), req["description"]]))}
        try:
            pool = await asyncio.wait_for(retrieve(rid, focused, gateway, k=pool_size),
                                          timeout=remaining / (len(extra)-i))
        except BudgetExceeded:
            raise
        except asyncio.TimeoutError:
            break
        pools.append(pool)
    if __import__("os").getenv("AXIO_ADAPTIVE_EVIDENCE","0")=="1":
        from app.evidence_rerank import rank_pool
        return rank_pool(pools, req, limit)
    return select_candidates(pools, limit)
