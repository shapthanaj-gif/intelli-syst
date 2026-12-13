import ipaddress
from datetime import datetime, timezone
from typing import List, Optional, Union


class AllowlistEntry:
    def __init__(self, cidr: str, expires_at: Optional[str] = None, label: Optional[str] = None):
        self.network = ipaddress.ip_network(cidr.strip(), strict=False)
        self.expires_at = expires_at
        self.label = label

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        if not self.expires_at:
            return False
        now = now or datetime.now(timezone.utc)
        exp = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return now > exp

    def matches(self, ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address], now: Optional[datetime] = None) -> bool:
        if self.is_expired(now):
            return False
        return ip in self.network


class DeveloperIPAllowlist:
    """Manages approved Axio developer IPv4/IPv6 addresses and CIDR ranges with optional expiry."""

    def __init__(self, entries: Optional[List[Union[str, dict]]] = None):
        self.entries: List[AllowlistEntry] = []
        for item in entries or []:
            if isinstance(item, str):
                self.entries.append(AllowlistEntry(cidr=item))
            elif isinstance(item, dict) and item.get("cidr"):
                self.entries.append(
                    AllowlistEntry(
                        cidr=item["cidr"],
                        expires_at=item.get("expires_at"),
                        label=item.get("label"),
                    )
                )

    def is_allowed(self, ip_str: str, now: Optional[datetime] = None) -> bool:
        try:
            ip = ipaddress.ip_address(ip_str.strip())
        except ValueError:
            return False
        return any(entry.matches(ip, now=now) for entry in self.entries)
