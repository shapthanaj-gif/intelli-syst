import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

_SECRET_PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.I), r"\1[REDACTED]"),
    (re.compile(r"(password|secret|token|api_key|authorization)\s*[:=]\s*['\"]?[^\s,'\";]+", re.I), r"\1=[REDACTED]"),
    (re.compile(r"postgresql(?:\+\w+)?://[^@]+@", re.I), "postgresql://[REDACTED]@"),
]


def redact_sensitive(text: str) -> str:
    if not text:
        return text
    out = str(text)
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def redact_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    sensitive_keys = {"password", "secret", "token", "api_key", "authorization", "jwt", "credentials"}
    cleaned = {}
    for k, v in data.items():
        if any(sk in k.lower() for sk in sensitive_keys):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = redact_dict(v)
        elif isinstance(v, str):
            cleaned[k] = redact_sensitive(v)
        else:
            cleaned[k] = v
    return cleaned


class AuditLogger:
    """Structured JSON audit logger with automatic secret redaction."""

    def __init__(self, name: str = "axio.audit"):
        self._logger = logging.getLogger(name)
        if not self._logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)
            self._logger.setLevel(logging.INFO)

    def log(
        self,
        event_type: str,
        outcome: str,
        research_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        client_ip: Optional[str] = None,
        user_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "outcome": outcome,
            "research_id": research_id,
            "correlation_id": correlation_id,
            "client_ip": client_ip,
            "user_id": user_id,
            "tenant_id": tenant_id,
            "details": redact_dict(details or {}),
        }
        self._logger.info(json.dumps(record, default=str))


audit_log = AuditLogger()
