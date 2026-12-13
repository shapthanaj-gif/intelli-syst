import time
from dataclasses import dataclass
from typing import Optional

from app.cache.client import CacheBackend, InMemoryCacheBackend
from app.config.settings import RateLimitConfig
from app.security.audit import audit_log


@dataclass
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    reason: Optional[str] = None


class DistributedRateLimiter:
    """
    Enforces Axio Security Requirement 1:
    - Distributed atomic counters via Valkey/Redis (or local fallback in dev).
    - Per-IP, per-endpoint, global, burst, and authenticated user/tenant quotas.
    - Safe failure policy if distributed backend is unavailable (never silently disables protection).
    """

    def __init__(
        self,
        config: RateLimitConfig,
        backend: CacheBackend,
        is_production: bool = False,
    ):
        self.config = config
        self.backend = backend
        self.is_production = is_production
        self._degraded_fallback = InMemoryCacheBackend()

    async def _incr(self, key: str, window_seconds: int) -> tuple[int, bool]:
        """Returns (count, backend_healthy)."""
        try:
            cnt = await self.backend.incr_with_ttl(key, window_seconds)
            return cnt, True
        except Exception:
            if self.is_production and self.config.fail_policy == "fail_closed":
                return -1, False
            # Degraded local fallback with stricter limit (half)
            cnt = await self._degraded_fallback.incr_with_ttl(key, window_seconds)
            return cnt, False

    async def check_public_request(
        self,
        client_ip: str,
        endpoint: str,
        endpoint_limit_per_min: Optional[int] = None,
        correlation_id: Optional[str] = None,
    ) -> RateLimitResult:
        if not self.config.enabled:
            return RateLimitResult(True, 999999, 999999, 0)

        now_min = int(time.time() // 60)
        now_10s = int(time.time() // 10)
        ip_limit = self.config.public_per_ip_per_minute
        ep_limit = endpoint_limit_per_min or ip_limit

        checks = [
            (f"rl:global:{now_min}", 60, self.config.global_per_minute, "global_rate_limit"),
            (f"rl:ip:{client_ip}:{now_min}", 60, ip_limit, "ip_rate_limit"),
            (f"rl:burst:{client_ip}:{now_10s}", 10, self.config.public_burst, "burst_rate_limit"),
            (f"rl:ep:{client_ip}:{endpoint}:{now_min}", 60, ep_limit, "endpoint_rate_limit"),
        ]

        min_remaining = ip_limit
        for key, window, limit, reason in checks:
            cnt, healthy = await self._incr(key, window)
            if cnt == -1:
                audit_log.log(
                    "rate_limiter_unavailable",
                    "blocked_fail_closed",
                    correlation_id=correlation_id,
                    client_ip=client_ip,
                )
                return RateLimitResult(False, limit, 0, window, reason="rate_limiter_unavailable")
            effective_limit = limit if healthy else max(1, limit // 2)
            if cnt > effective_limit:
                audit_log.log(
                    "rate_limit_exceeded",
                    "denied",
                    correlation_id=correlation_id,
                    client_ip=client_ip,
                    details={"reason": reason, "count": cnt, "limit": effective_limit},
                )
                return RateLimitResult(False, effective_limit, 0, window, reason=reason)
            min_remaining = min(min_remaining, max(0, effective_limit - cnt))

        return RateLimitResult(True, ip_limit, min_remaining, 0)

    async def check_user_quota(
        self,
        user_id: str,
        tenant_id: str,
        is_research_submit: bool = False,
        correlation_id: Optional[str] = None,
    ) -> RateLimitResult:
        now_min = int(time.time() // 60)
        now_day = int(time.time() // 86400)

        cnt, healthy = await self._incr(f"rl:user:{user_id}:{now_min}", 60)
        if cnt == -1:
            return RateLimitResult(False, self.config.auth_user_per_minute, 0, 60, reason="rate_limiter_unavailable")
        limit = self.config.auth_user_per_minute if healthy else max(1, self.config.auth_user_per_minute // 2)
        if cnt > limit:
            audit_log.log("user_rate_limit_exceeded", "denied", correlation_id=correlation_id, user_id=user_id, tenant_id=tenant_id)
            return RateLimitResult(False, limit, 0, 60, reason="user_rate_limit")

        if is_research_submit:
            t_cnt, _ = await self._incr(f"rl:tenant_daily:{tenant_id}:{now_day}", 86400)
            if t_cnt == -1 or t_cnt > self.config.tenant_daily_research_quota:
                audit_log.log("tenant_quota_exceeded", "denied", correlation_id=correlation_id, user_id=user_id, tenant_id=tenant_id)
                return RateLimitResult(False, self.config.tenant_daily_research_quota, 0, 3600, reason="tenant_quota_exceeded")

        return RateLimitResult(True, limit, max(0, limit - cnt), 0)
