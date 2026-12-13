from urllib.parse import (
    urljoin,
    urlsplit,
    urldefrag,
    parse_qsl
)

from bs4 import BeautifulSoup


ALLOWED_QUERY_KEYS = {
    "page", "p", "offset", "start",
    "limit", "per_page", "pagesize"
}


def origin(url):
    parsed = urlsplit(url)

    return (
        parsed.scheme,
        parsed.hostname,
        parsed.port or (
            443 if parsed.scheme == "https" else 80
        )
    )


def valid_pagination_url(target, parent_url):
    try:
        parsed = urlsplit(target)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        if parsed.username or parsed.password:
            return False

        if origin(target) != origin(parent_url):
            return False

        if len(target) > 2048:
            return False

        if urldefrag(target)[0] == urldefrag(parent_url)[0]:
            return False

        if parsed.query:
            pairs = parse_qsl(
                parsed.query,
                keep_blank_values=True,
                max_num_fields=10
            )

            for key, value in pairs:
                if key.lower() not in ALLOWED_QUERY_KEYS:
                    return False

                if not value.isascii() or not value.isdigit():
                    return False

                if len(value) > 8:
                    return False

        return True

    except (ValueError, TypeError):
        return False


def discover_pagination(body, parent_url, limit=5):
    limit = min(5, max(0, limit))

    if limit == 0:
        return []

    soup = BeautifulSoup(body, "html.parser")

    resources = []
    seen = set()

    for tag in soup.select(
        'a[rel~="next"][href], link[rel~="next"][href]'
    ):
        href = tag.get("href", "").strip()

        if not href or href.startswith("#"):
            continue

        try:
            target = urldefrag(
                urljoin(parent_url, href)
            )[0]
        except ValueError:
            continue

        if not valid_pagination_url(target, parent_url):
            continue

        if target in seen:
            continue

        seen.add(target)

        resources.append({
            "url": target,
            "kind": "pagination",
            "label": "Next page",
            "parent_url": parent_url,
            "discovery_method": "explicit_rel_next",
            "status": "discovered_not_acquired"
        })

        if len(resources) >= limit:
            break

    return resources
