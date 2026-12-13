"""Explicitly licensed public HTTP response reuse, disabled by default.

Only anonymous, cacheable, non-redirected, query-free responses from an exact
operator-approved hostname are eligible. Cached content is not verified evidence.
"""
import base64, hashlib, json, os, re, time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from app.config.settings import get_settings
from app.cache.client import get_cache_backend

MAX_CACHE_BYTES=512*1024


def permitted(url):
    try:
        u=urlsplit(url)
        domains=json.loads(os.getenv('AXIO_PUBLIC_CACHE_HOSTS','[]'))
        return u.scheme=='https' and bool(u.hostname) and not u.query and not u.username and not u.password and u.hostname.lower() in domains and u.port in (None,443)
    except (TypeError,ValueError):return False


def key(url):return 'public-http:v2:'+hashlib.sha256(url.encode()).hexdigest()


def ttl(headers):
    cc=headers.get('cache-control','').lower()
    if headers.get('set-cookie') or headers.get('vary') or headers.get('www-authenticate'):return 0
    if re.search(r'\b(private|no-store|no-cache|must-revalidate)\b',cc):return 0
    if not re.search(r'(?:^|,)\s*public\s*(?:,|$)',cc):return 0
    m=re.search(r'(?:^|,)\s*(?:s-maxage|max-age)=(\d+)',cc)
    if not m:return 0
    try:return max(0,min(3600,int(m.group(1))-int(headers.get('age','0'))))
    except ValueError:return 0


def backend():
    c=get_settings();return get_cache_backend(c.valkey_url,c.is_production)


async def read(url):
    if not permitted(url):return None
    try:
        value=await backend().get(key(url))
        if not value:return None
        data=json.loads(value)
        if data['expires_at']<=time.time() or data['url']!=url:return None
        body=base64.b64decode(data['body'],validate=True)
        if len(body)>MAX_CACHE_BYTES or hashlib.sha256(body).hexdigest()!=data['hash']:return None
        return {**data,'body':body}
    except Exception:return None  # optional optimization, never weakens mandatory crawl rate limits


async def write(raw):
    if not permitted(raw.url) or raw.final_url!=raw.url or raw.status!='success' or raw.http_status!=200 or not raw.cache_ttl or not raw.retrieved_at or len(raw.body)>MAX_CACHE_BYTES:return
    try:
        now=datetime.fromisoformat(raw.retrieved_at).timestamp()
        expires=now+raw.cache_ttl;remaining=int(expires-time.time())
        if remaining<=0:return
        data=dict(url=raw.url,body=base64.b64encode(raw.body).decode(),hash=hashlib.sha256(raw.body).hexdigest(),content_type=raw.content_type,retrieved_at=raw.retrieved_at,expires_at=expires)
        await backend().set(key(raw.url),json.dumps(data),remaining)
    except Exception:pass
