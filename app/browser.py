import asyncio
from app.phase3_extensions import browser_slot

from playwright.async_api import async_playwright

from app.fetcher import is_safe_url, robots_allowed, domain_allowed
from app.config.settings import get_settings
import os
import httpx

BROWSER_TIMEOUT_MS = 30000
RECYCLE_AFTER = 50
MAX_PAGES = 2
USER_AGENT = "Mozilla/5.0 (compatible; ResearchAgent/1.0)"


class BrowserPool:
    def __init__(self):
        self._pw = None
        self._browser = None
        self._count = 0
        self._lock = None
        self._sem = None

    def _init_primitives(self):
        if self._lock is None:
            self._lock = asyncio.Lock()
            self._sem = asyncio.Semaphore(MAX_PAGES)

    async def _get_browser(self):
        async with self._lock:
            if self._browser is None or not self._browser.is_connected():
                if self._browser:
                    await self._browser.close()
                if self._pw is None:
                    self._pw = await async_playwright().start()
                self._browser = await self._pw.chromium.launch(headless=True,chromium_sandbox=get_settings().is_production)
                self._count = 0
            self._count += 1
            return self._browser

    async def render(self, url: str) -> dict:
        async with browser_slot():
            return await self._render(url)

    async def _render(self, url: str) -> dict:
        if get_settings().is_production:
            # No in-process Chromium or flag-only bypass in production.
            sock=os.getenv('AXIO_RENDER_SOCKET')
            if not sock:return {'ok':False,'error':'isolated_browser_socket_not_configured'}
            try:
                async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=sock),base_url='http://renderer',timeout=55,trust_env=False) as client:
                    r=await client.post('/render',json={'url':url});r.raise_for_status();return r.json()
            except (httpx.HTTPError,ValueError):return {'ok':False,'error':'isolated_browser_unavailable'}
        if not await robots_allowed(url) or not await domain_allowed(url):return {"ok":False,"error":"crawler_policy_denied"}
        self._init_primitives()
        async with self._sem:
            try:
                browser = await self._get_browser()
            except Exception as e:
                return {"ok": False, "error": f"browser_unavailable: {str(e)[:200]}"}

            context = await browser.new_context(user_agent=USER_AGENT,service_workers="block",accept_downloads=False)
            try:
                page = await context.new_page()

                async def handle(route):
                    req = route.request
                    if req.resource_type in ("image", "font", "media"):
                        await route.abort()
                    elif not await is_safe_url(req.url):
                        await route.abort()
                    elif req.method != "GET" or not await robots_allowed(req.url) or not await domain_allowed(req.url):
                        await route.abort()
                    else:
                        await route.continue_()

                await context.route("**/*", handle)
                if hasattr(context,"route_web_socket"):
                    async def reject_ws(ws):await ws.close()
                    await context.route_web_socket("**/*",reject_ws)
                try:
                    response=await page.goto(url, timeout=BROWSER_TIMEOUT_MS, wait_until="domcontentloaded")
                    if response and response.status>=400:return {"ok":False,"error":"browser_http_restricted_or_failed"}
                    try:
                        await page.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:
                        pass  # some pages never go idle, use what loaded
                except Exception as e:
                    return {"ok": False, "error": f"render_failed: {str(e)[:200]}"}
                from app.infinite_scroll import (
                    scroll_page,
                    MAX_HTML_BYTES
                )

                from app.infinite_scroll import expand_public_content
                await expand_public_content(page)
                scroll_result = await scroll_page(page)

                html = await page.content()

                if len(html.encode("utf-8")) > MAX_HTML_BYTES:
                    return {
                        "ok": False,
                        "error": "rendered_size_limit"
                    }
                return {"ok": True, "html": html}
            finally:
                await context.close()

    async def close(self):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self._browser = None
        self._pw = None


POOL = BrowserPool()
