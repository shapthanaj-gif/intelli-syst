import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser
from app.config.settings import get_settings
from app.cache.client import get_cache_backend
import time
from datetime import datetime, timezone
from contextvars import ContextVar
from contextlib import asynccontextmanager

import httpx

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ResearchAgent/1.0)", "Accept": "*/*"}
HTTP_TIMEOUT = 20
MAX_BYTES = 50 * 1024 * 1024
MAX_RETRIES = 2
MAX_REDIRECTS = 5
REDIRECT_CODES = {301, 302, 303, 307, 308}


@dataclass
class RawResponse:
    url: str
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    content_type: Optional[str] = None
    body: bytes = b""
    status: str = "failed"          # success | failed | restricted
    error_type: Optional[str] = None
    retryable: bool = False
    retry_attempts: int = 0
    retry_after: Optional[float] = None
    retrieved_at: Optional[str] = None
    cache_ttl: int = 0
    cache_hit: bool = False


def _is_safe_sync(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return False
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


async def is_safe_url(url: str) -> bool:
    return await asyncio.to_thread(_is_safe_sync, url)


_origin_clients=ContextVar('origin_clients',default=None)

@asynccontextmanager
async def acquisition_clients():
    # Pool by original origin, not resolved IP; prevents cross-origin TLS connection reuse.
    clients={};token=_origin_clients.set(clients)
    try:yield
    finally:
        _origin_clients.reset(token)
        await asyncio.gather(*(c.aclose() for c in clients.values()),return_exceptions=True)

async def _pinned(client, url):
    p=urlparse(url)
    if p.scheme not in ("http","https") or not p.hostname or p.username or p.password: raise ValueError("unsafe_url")
    if p.port not in (None,80,443): raise ValueError("unsafe_port")
    infos=await asyncio.to_thread(socket.getaddrinfo,p.hostname,p.port or (443 if p.scheme=="https" else 80),0,socket.SOCK_STREAM)
    ips=[ipaddress.ip_address(i[4][0]) for i in infos]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):raise ValueError("unsafe_url")
    clients=_origin_clients.get()
    if clients is not None:
        origin=(p.scheme,p.hostname.lower(),p.port or (443 if p.scheme=='https' else 80))
        if origin not in clients:clients[origin]=httpx.AsyncClient(headers=HEADERS,timeout=HTTP_TIMEOUT,trust_env=False,limits=httpx.Limits(max_connections=5,max_keepalive_connections=3,keepalive_expiry=15))
        client=clients[origin]
    target=httpx.URL(url).copy_with(host=str(ips[0]))
    req=client.build_request("GET",target,headers={"Host":p.netloc})
    # No cookies or authentication in anonymous research requests, including
    # connections reused after a server sends Set-Cookie.
    req.headers.pop("cookie",None)
    req.headers.pop("authorization",None)
    req.extensions["sni_hostname"]=p.hostname
    return await client.send(req,stream=True,follow_redirects=False)

async def domain_allowed(url):
    cfg=get_settings();cache=get_cache_backend(cfg.valkey_url,cfg.is_production)
    host=(urlparse(url).hostname or "").lower().rstrip(".")
    return await cache.incr_with_ttl(f"crawl:{host}:{int(time.time()//60)}",60)<=30

async def robots_allowed(url, client=None):
    if client is None:
        async with httpx.AsyncClient(
            headers=HEADERS,
            timeout=HTTP_TIMEOUT,
            trust_env=False,
            limits=httpx.Limits(
                max_keepalive_connections=0
            )
        ) as c:
            return await robots_allowed(url, c)

    p = urlparse(url)
    root = f"{p.scheme}://{p.netloc}/robots.txt"

    cfg = get_settings()
    cache = get_cache_backend(
        cfg.valkey_url,
        cfg.is_production
    )

    key = "robots:" + root
    raw = await cache.get(key)

    if raw is None:
        current = root
        visited = set()

        try:
            for _ in range(MAX_REDIRECTS + 1):

                if current in visited:
                    return False

                visited.add(current)

                if not await is_safe_url(current):
                    return False

                if not await domain_allowed(current):
                    return False

                r = await _pinned(client, current)

                try:
                    code = r.status_code

                    if code in REDIRECT_CODES:
                        location = r.headers.get("location")

                        if not location:
                            return False

                        current = urljoin(current, location)
                        continue

                    if code in (404, 410):
                        raw = "User-agent: *\nAllow: /"
                        break

                    if code == 200:
                        content_type = r.headers.get(
                            "content-type", ""
                        ).lower()

                        if "text/html" in content_type:
                            return False

                        data = bytearray()

                        async for part in r.aiter_bytes():
                            data.extend(part)

                            if len(data) > 512000:
                                return False

                        raw = data.decode(
                            "utf-8-sig",
                            errors="replace"
                        )
                        break

                    return False

                finally:
                    await r.aclose()

            else:
                return False

        except (httpx.HTTPError, ValueError, OSError):
            return False

        if raw is None:
            return False

        await cache.set(key, raw, 3600)

    rp = RobotFileParser()
    rp.parse(raw.splitlines())

    return rp.can_fetch("ResearchAgent", url)


async def _single_request(client: httpx.AsyncClient, url: str) -> RawResponse:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        if not await is_safe_url(current):
            return RawResponse(url, current, error_type="unsafe_url")
        if not await robots_allowed(current,client):return RawResponse(url,current,status="restricted",error_type="robots_or_policy_denied")
        if not await domain_allowed(current):return RawResponse(url,current,error_type="domain_rate_limited")
        try:r=await _pinned(client,current)
        except (ValueError,OSError):return RawResponse(url,current,error_type="unsafe_url")
        try:
            if r.status_code in REDIRECT_CODES and r.headers.get("location"):
                current = urljoin(current, r.headers["location"])
                continue
            retry_after = None
            ra = r.headers.get("retry-after")
            if ra and ra.isdigit():
                retry_after = float(ra)
            body = bytearray()
            if r.status_code < 400:
                async for chunk in r.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return RawResponse(url, current, r.status_code, error_type="too_large")
            from app.public_cache import ttl
            return RawResponse(url, current, r.status_code, r.headers.get("content-type"),
                               bytes(body), retry_after=retry_after,retrieved_at=datetime.now(timezone.utc).isoformat(),cache_ttl=ttl(r.headers))
        finally:await r.aclose()
    return RawResponse(url, current, error_type="too_many_redirects")


def _classify(res: RawResponse) -> RawResponse:
    if res.error_type in ("timeout", "network_error"):
        res.status, res.retryable = "failed", True
        return res
    if res.status=="restricted": return res
    if res.error_type:                      # unsafe_url, too_large, too_many_redirects
        res.status = "failed"
        return res
    code = res.http_status
    if code is not None and 200 <= code < 300:
        res.status = "success"
    elif code in (401, 402, 403):
        res.status, res.error_type = "restricted", "access_forbidden"
    elif code in (404, 410):
        res.status, res.error_type = "failed", "not_found"
    elif code == 429:
        res.status, res.error_type, res.retryable = "failed", "rate_limited", True
    elif code in (500, 502, 503, 504):
        res.status, res.error_type, res.retryable = "failed", "server_error", True
    else:
        res.status, res.error_type = "failed", "http_error"
    return res


async def fetch_raw(url: str) -> RawResponse:
    from app.public_cache import read,write
    cached=await read(url)
    if cached and await is_safe_url(url) and await robots_allowed(url):
        return RawResponse(url,url,200,cached["content_type"],cached["body"],"success",retrieved_at=cached["retrieved_at"],cache_hit=True)
    attempts = 0
    async with httpx.AsyncClient(headers=HEADERS, timeout=HTTP_TIMEOUT, trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)) as client:
        while True:
            try:
                res = await _single_request(client, url)
            except httpx.TimeoutException:
                res = RawResponse(url, error_type="timeout")
            except httpx.HTTPError:
                res = RawResponse(url, error_type="network_error")
            res = _classify(res)

            if res.retryable and attempts < MAX_RETRIES:
                delay = res.retry_after if res.retry_after else 2 ** attempts
                if delay > 30: return res
                await asyncio.sleep(delay)
                attempts += 1
                continue
            res.retry_attempts = attempts
            await write(res)
            return res