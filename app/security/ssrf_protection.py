import asyncio
import ipaddress
import re
import socket
from typing import List, Tuple
from urllib.parse import urlparse

CLOUD_METADATA_HOSTS = {
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
    "100.100.100.200",
}

_PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"system\s*:\s*you\s+are\s+now", re.I),
    re.compile(r"<\s*/?\s*system\s*>", re.I),
    re.compile(r"execute\s+(sql|shell|bash|python)\b", re.I),
]


def is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
        if str(ip) in CLOUD_METADATA_HOSTS:
            return False
        return True
    except ValueError:
        return False


def validate_url_and_resolve_sync(url: str) -> Tuple[bool, str, List[str]]:
    """Validates HTTP/HTTPS scheme, blocks cloud metadata/localhost/private IPs, returns resolved IPs."""
    try:
        p = urlparse((url or "").strip())
        if p.scheme not in ("http", "https") or not p.hostname:
            return False, "invalid_scheme_or_host", []
        host = p.hostname.lower()
        if host in ("localhost", "localhost.localdomain") or host in CLOUD_METADATA_HOSTS:
            return False, "blocked_host", []

        # Direct IP literal check
        try:
            ipaddress.ip_address(host)
            if not is_public_ip(host):
                return False, "private_or_restricted_ip", []
            return True, "ok", [host]
        except ValueError:
            pass

        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
        resolved = []
        for info in infos:
            ip_str = info[4][0]
            if not is_public_ip(ip_str):
                return False, "dns_resolved_to_restricted_ip", []
            resolved.append(ip_str)
        if not resolved:
            return False, "dns_resolution_empty", []
        return True, "ok", list(dict.fromkeys(resolved))
    except Exception:
        return False, "dns_or_url_validation_error", []


async def is_safe_url(url: str) -> bool:
    ok, _, _ = await asyncio.to_thread(validate_url_and_resolve_sync, url)
    return ok


async def check_url_safety(url: str) -> Tuple[bool, str, List[str]]:
    return await asyncio.to_thread(validate_url_and_resolve_sync, url)


def sanitize_untrusted_text(text: str) -> str:
    """Marks and neutralizes embedded prompt-injection patterns in crawled web content."""
    if not text:
        return ""
    cleaned = text
    for pat in _PROMPT_INJECTION_PATTERNS:
        cleaned = pat.sub("[FILTERED_UNTRUSTED_DIRECTIVE]", cleaned)
    return cleaned


def wrap_untrusted_data(label: str, text: str) -> str:
    """Wraps crawled content in explicit untrusted-data delimiters for LLM prompts."""
    safe = sanitize_untrusted_text(text)
    return f"<untrusted_source_data label=\"{label}\">\n{safe}\n</untrusted_source_data>"
