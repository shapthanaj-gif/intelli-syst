"""Optional secondary conflict review. Never promotes insufficient evidence."""
import asyncio
from functools import lru_cache
from app.nli_scope import LocalNLI
from app.nli_auto_scope import assess_pair

@lru_cache(maxsize=1)
def local_model():
    return LocalNLI()

async def review_conflict(premise, hypothesis, gateway, timeout):
    if timeout<=0: return {'decision':'unresolved','reason':'deadline'}
    try:
        async def work():
            infer=await asyncio.to_thread(local_model)
            return await assess_pair(premise,hypothesis,gateway,infer,timeout)
        return await asyncio.wait_for(work(),timeout)
    except Exception as exc:
        if type(exc).__name__=='BudgetExceeded': raise
        return {'decision':'unresolved','reason':type(exc).__name__}
