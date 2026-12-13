from urllib.parse import urlsplit, urldefrag, unquote
import re
from app.fetcher import fetch_raw
from app.detector import detect_source_type
from app.processors import route_and_extract
import asyncio


SUPPORTED_EXTENSIONS = {
    ".pdf", ".csv", ".xlsx", ".docx",
    ".json", ".xml", ".geojson", ".txt"
}


def select_resources(resources, parent_url, limit=5):
    selected = []
    seen = {urldefrag(parent_url)[0]}

    for resource in resources:
        url = urldefrag(resource.get("url", ""))[0]

        try:
            parsed = urlsplit(url)

            if parsed.scheme not in ("http", "https"):
                continue

            if not parsed.hostname:
                continue

            if parsed.username or parsed.password:
                continue

            if url in seen:
                continue

            supported = any(
                parsed.path.lower().endswith(ext)
                for ext in SUPPORTED_EXTENSIONS
            )

            content_type = str(
                resource.get("content_type", "")
            ).lower().split(";")[0].strip()

            network_json = (
                resource.get("kind") == "network_json"
                and resource.get("discovery_method") == "playwright_response"
                and not parsed.query
                and (
                    content_type == "application/json"
                    or content_type.endswith("+json")
                )
            )

            image_resource = (
                resource.get("kind") == "image"
                and not parsed.query
                and parsed.path.lower().endswith((
                    ".png", ".jpg", ".jpeg",
                    ".webp", ".bmp", ".tif",
                    ".tiff", ".gif"
                ))
            )

            if image_resource:
                path = unquote(parsed.path).lower()
                filename = path.rsplit('/', 1)[-1]
                if (set(path.split('/')) & {'institution', 'logos', 'icons', 'avatars', 'sprites'}
                        or re.search(r'(?:^|[-_.])(?:logo|icon|avatar|sprite|favicon)(?:[-_.]|$)', filename)):
                    continue

            parent = urlsplit(parent_url)

            iframe_resource = (
                resource.get("kind") == "embedded"
                and not parsed.query
                and parsed.scheme == parent.scheme
                and parsed.hostname == parent.hostname
                and (parsed.port or (
                    443 if parsed.scheme == "https" else 80
                )) == (parent.port or (
                    443 if parent.scheme == "https" else 80
                ))
            )

            from app.pagination import valid_pagination_url

            pagination_resource = (
                resource.get("kind") == "pagination"
                and resource.get("discovery_method") == "explicit_rel_next"
                and valid_pagination_url(url, parent_url)
            )

            if resource.get("kind") == "pagination":
                if not pagination_resource:
                    continue

            if not supported and not network_json and not image_resource and not iframe_resource and not pagination_resource:
                continue

            seen.add(url)
            selected.append({
                **resource,
                "url": url,
                "parent_url": parent_url
            })

            if len(selected) >= limit:
                break

        except ValueError:
            continue

    return selected


async def acquire_resource(resource):
    url = resource["url"]

    try:
        raw = await fetch_raw(url)

        if raw.status != "success":
            return {
                **resource,
                "status": raw.status,
                "error_type": raw.error_type,
                "http_status": raw.http_status
            }

        final_url = raw.final_url or url

        detection = detect_source_type(
            raw.body,
            raw.content_type,
            final_url
        )

        extraction = await asyncio.to_thread(
            route_and_extract,
            detection["detected_source_type"],
            raw.body,
            final_url
        )

        return {
            **resource,
            "final_url": final_url,
            "status": extraction["status"],
            "http_status": raw.http_status,
            "error_type": extraction.get("error_type"),
            "detection": detection,
            "extraction": extraction,
            "raw": raw
        }

    except Exception as exc:
        return {
            **resource,
            "status": "failed",
            "error_type": type(exc).__name__
        }


async def acquire_secondary_resources(
    resources,
    parent_url,
    limit=5
):
    selected = select_resources(
        resources,
        parent_url,
        limit=min(5, max(0, limit))
    ) if limit > 0 else []

    results = []

    # Sequential acquisition limits additional network
    # pressure and memory consumption.
    for resource in selected:
        try:
            result = await asyncio.wait_for(
                acquire_resource(resource),
                timeout=45
            )

        except asyncio.TimeoutError:
            result = {
                **resource,
                "status": "failed",
                "error_type": "resource_timeout"
            }

        results.append(result)

    return results
