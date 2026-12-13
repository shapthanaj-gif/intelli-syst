import ipaddress
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from app.config.settings import RegionalAccessPolicy
from app.security.audit import audit_log
from app.security.ip_allowlist import DeveloperIPAllowlist


@dataclass
class RegionalDecision:
    allowed: bool
    reason: str
    client_ip: str
    country_code: Optional[str] = None
    bypassed_via_allowlist: bool = False


class GeoIPResolver:
    """Resolves IPv4/IPv6 addresses to ISO-3166 country codes using MaxMind GeoLite2 or a configured map."""

    def __init__(self, db_path: Optional[str] = None, static_map: Optional[Dict[str, str]] = None):
        self._reader = None
        self._static_map = static_map or {}
        if db_path:
            try:
                import geoip2.database
                self._reader = geoip2.database.Reader(db_path)
            except Exception:
                self._reader = None

    def resolve_country(self, ip_str: str) -> Optional[str]:
        if ip_str in self._static_map:
            return self._static_map[ip_str]
        if self._reader is not None:
            try:
                resp = self._reader.country(ip_str)
                return resp.country.iso_code
            except Exception:
                return None
        return None


class RegionalAccessController:
    """
    Enforces Axio Security Requirement 3:
    - Never trusts arbitrary client-supplied country or X-Forwarded-For headers.
    - Extracts forwarded IP only when direct peer is in trusted_proxies.
    - Developer IP allowlist bypasses ONLY geographical restriction.
    """

    def __init__(
        self,
        policy: RegionalAccessPolicy,
        geo_resolver: Optional[GeoIPResolver] = None,
        is_production: bool = False,
        country_lookup: Optional[Callable[[str], Optional[str]]] = None,
    ):
        self.policy = policy
        self.is_production = is_production
        self.allowlist = DeveloperIPAllowlist(policy.developer_ip_allowlist)
        self.trusted_proxies = [ipaddress.ip_network(p, strict=False) for p in policy.trusted_proxies]
        self.geo_resolver = geo_resolver or GeoIPResolver(db_path=policy.geolite2_db_path)
        self._country_lookup = country_lookup

    def extract_client_ip(self, peer_ip: str, x_forwarded_for: Optional[str] = None) -> str:
        try:
            peer = ipaddress.ip_address((peer_ip or "127.0.0.1").strip())
        except ValueError:
            return "0.0.0.0"

        is_trusted_proxy = any(peer in net for net in self.trusted_proxies)
        if is_trusted_proxy and x_forwarded_for:
            # Left-most non-trusted IP in X-Forwarded-For chain
            parts = [p.strip() for p in x_forwarded_for.split(",") if p.strip()]
            for candidate in parts:
                try:
                    ipaddress.ip_address(candidate)
                    return candidate
                except ValueError:
                    continue
        return str(peer)

    def evaluate(
        self,
        peer_ip: str,
        x_forwarded_for: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> RegionalDecision:
        client_ip = self.extract_client_ip(peer_ip, x_forwarded_for)
        if not self.policy.enabled:
            return RegionalDecision(True, "regional_access_disabled", client_ip)

        try:
            ip_obj = ipaddress.ip_address(client_ip)
        except ValueError:
            return RegionalDecision(False, "invalid_ip", client_ip)

        # 1. Developer IP allowlist check (bypasses ONLY geo restriction)
        if self.allowlist.is_allowed(client_ip):
            audit_log.log(
                "developer_ip_geo_bypass",
                "allowed",
                correlation_id=correlation_id,
                client_ip=client_ip,
                details={"note": "Bypassed geo-restriction only; auth & rate limits still apply"},
            )
            return RegionalDecision(True, "developer_ip_allowlist", client_ip, bypassed_via_allowlist=True)

        # 2. Localhost/loopback allowed only in non-production dev mode when explicitly enabled
        if not self.is_production and self.policy.allow_loopback_in_dev and ip_obj.is_loopback:
            return RegionalDecision(True, "dev_loopback", client_ip, country_code="AU")

        # 3. GeoIP country resolution (ignores forged client country headers)
        country = self._country_lookup(client_ip) if self._country_lookup else self.geo_resolver.resolve_country(client_ip)
        if country and country.upper() in {c.upper() for c in self.policy.allowed_countries}:
            return RegionalDecision(True, "allowed_country", client_ip, country_code=country.upper())

        audit_log.log(
            "regional_access_blocked",
            "denied",
            correlation_id=correlation_id,
            client_ip=client_ip,
            details={"resolved_country": country, "allowed_countries": self.policy.allowed_countries},
        )
        return RegionalDecision(False, "region_not_allowed", client_ip, country_code=country)
