"""Private Unix-socket broker for network-isolated Chromium. No client credentials.
Only public, permitted GET resources are retrieved using the pinned HTTP client.
"""
import asyncio, base64
from fastapi import FastAPI
from pydantic import BaseModel, Field
import httpx
from app.fetcher import _pinned, is_safe_url, robots_allowed, domain_allowed, HEADERS

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
slots=asyncio.Semaphore(8)
MAX_RESOURCE_BYTES=5*1024*1024
SAFE_HEADERS={'content-type','content-language','content-security-policy','access-control-allow-origin','cross-origin-resource-policy','cross-origin-opener-policy','cross-origin-embedder-policy','x-content-type-options'}

class ResourceRequest(BaseModel):
    url:str=Field(min_length=8,max_length=8192)

@app.post('/fetch')
async def fetch(req:ResourceRequest):
    async with slots:
        try:
            async with httpx.AsyncClient(headers=HEADERS,timeout=15,trust_env=False,limits=httpx.Limits(max_keepalive_connections=0)) as client:
                if not await is_safe_url(req.url) or not await robots_allowed(req.url,client) or not await domain_allowed(req.url):return {'ok':False,'error':'policy_denied'}
                response=await _pinned(client,req.url)
                try:
                    # Fail closed on redirects: no hidden redirect path may escape route interception.
                    if not 200<=response.status_code<300:return {'ok':False,'error':'non_success_or_redirect'}
                    body=bytearray()
                    async for part in response.aiter_bytes():
                        body.extend(part)
                        if len(body)>MAX_RESOURCE_BYTES:return {'ok':False,'error':'resource_too_large'}
                    headers={k:v for k,v in response.headers.items() if k.lower() in SAFE_HEADERS}
                    return {'ok':True,'status':response.status_code,'headers':headers,'body':base64.b64encode(body).decode()}
                finally:await response.aclose()
        except (ValueError,OSError,httpx.HTTPError):return {'ok':False,'error':'fetch_failed'}
