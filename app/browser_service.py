"""Native Linux rendering service. Chromium runs without IP network access.
All permitted GET resources are fulfilled through a private Unix-socket broker.
"""
import asyncio,base64,os,socket
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel,Field
from playwright.async_api import async_playwright
import httpx

MAX_REQUESTS=80
MAX_TOTAL_BYTES=20*1024*1024
MAX_HTML_BYTES=8*1024*1024
MAX_PAGES=2

@asynccontextmanager
async def lifespan(app):
    # Refuse to render on a network-enabled host namespace. The systemd unit
    # additionally denies all IP traffic at the cgroup boundary.
    if os.name!='posix' or any(name!='lo' for _,name in socket.if_nameindex()):
        raise RuntimeError('Renderer requires a dedicated no-network Linux namespace')
    app.state.slots=asyncio.Semaphore(MAX_PAGES)
    async with async_playwright() as pw:
        app.state.browser=await pw.chromium.launch(headless=True,chromium_sandbox=True,args=['--disable-quic','--disable-background-networking'])
        try:yield
        finally:await app.state.browser.close()

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
class RenderRequest(BaseModel):
    url:str=Field(min_length=8,max_length=8192)

@app.post('/render')
async def render(req:RenderRequest):
    async with app.state.slots:
        ctx=await app.state.browser.new_context(service_workers='block',accept_downloads=False,user_agent='Mozilla/5.0 (compatible; ResearchAgent/1.0)')
        try:
            transport=httpx.AsyncHTTPTransport(uds=os.environ.get('AXIO_FETCH_SOCKET','/run/axio-fetch-broker/fetch.sock'))
            async with httpx.AsyncClient(transport=transport,base_url='http://broker',timeout=20,trust_env=False) as client:
                counts={'requests':0,'bytes':0}
                async def route_resource(route):
                    r=route.request
                    if r.method!='GET' or not r.url.startswith(('http://','https://')) or r.resource_type in ('image','media','font'):
                        await route.abort();return
                    counts['requests']+=1
                    if counts['requests']>MAX_REQUESTS:
                        await route.abort();return
                    try:
                        resp=await client.post('/fetch',json={'url':r.url});resp.raise_for_status();data=resp.json()
                        if not data.get('ok'):await route.abort();return
                        body=base64.b64decode(data['body'],validate=True);counts['bytes']+=len(body)
                        if counts['bytes']>MAX_TOTAL_BYTES:await route.abort();return
                        await route.fulfill(status=data['status'],headers=data['headers'],body=body)
                    except Exception:
                        await route.abort()
                await ctx.route('**/*',route_resource)
                # WebSocket network access is independently blocked by the namespace.
                if hasattr(ctx,'route_web_socket'):
                    async def reject_ws(ws):await ws.close()
                    await ctx.route_web_socket('**/*',reject_ws)
                page=await ctx.new_page()
                response=await page.goto(req.url,wait_until='domcontentloaded',timeout=30000)
                if not response or not response.ok:return {'ok':False,'error':'navigation_failed'}
                try:await page.wait_for_load_state('networkidle',timeout=5000)
                except Exception:pass
                from app.infinite_scroll import expand_public_content, scroll_page
                await expand_public_content(page)
                await scroll_page(page)
                html=await page.content()
                if len(html.encode())>MAX_HTML_BYTES:return {'ok':False,'error':'rendered_size_limit'}
                return {'ok':True,'html':html}
        except Exception:return {'ok':False,'error':'isolated_render_failed'}
        finally:await ctx.close()
