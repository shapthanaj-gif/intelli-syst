from app.browser import POOL, BrowserPool
from contextvars import ContextVar
from contextlib import asynccontextmanager
import asyncio

_pool = ContextVar("phase3_browser_pool", default=None)

@asynccontextmanager
async def acquisition_browser():
    pool = BrowserPool()
    token = _pool.set(pool)
    try:
        yield pool
    finally:
        _pool.reset(token)
        await pool.close()
from datetime import datetime,timezone
from app.processors import acquire_source, process_html
from app.content_quality import prefer_extraction


async def acquire_with_fallback(source, task):
    result = await acquire_source(source, task)
    ext = result.get("extraction")

    if ext and ext.get("needs_browser"):
        raw = result.get("raw")
        url = (raw.final_url if raw and raw.final_url else source.url)
        rendered = await (_pool.get() or POOL).render(url)

        if rendered["ok"]:
            new = await asyncio.to_thread(process_html, rendered["html"].encode("utf-8"), url)
            if (
                new["status"] in ("success", "partial_success")
                and prefer_extraction(
                    ext.get("text", ""),
                    new.get("text", "")
                )
            ):
                new["method"] = "playwright+" + new["method"]
                new["browser_used"] = True
                if raw:raw.retrieved_at=datetime.now(timezone.utc).isoformat()
                result["rendered_html"] = rendered["html"].encode("utf-8")
                result["extraction"] = new
                result["status"] = new["status"]
                result["error_type"] = new.get("error_type")
            else:
                ext["browser_attempted"] = True
        else:
            ext["browser_error"] = rendered["error"]

    if result.get("status") in ("success", "partial_success"):
        if ext and ext.get("needs_browser"):
            if rendered.get("ok"):
                resources = rendered.get("network_resources", [])
                result["network_resources"] = resources

    return result
