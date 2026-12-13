from collections import Counter
from bs4 import BeautifulSoup


def inspect_content(body):
    """Inventory content types present in HTML."""

    soup = BeautifulSoup(body, "html.parser")

    inventory = {
        "paragraphs": len(soup.find_all("p")),
        "headings": len(soup.find_all(
            ["h1", "h2", "h3", "h4", "h5", "h6"]
        )),
        "tables": len(soup.find_all("table")),
        "images": len(soup.find_all("img")),
        "svg": len(soup.find_all("svg")),
        "canvas": len(soup.find_all("canvas")),
        "iframes": len(soup.find_all("iframe")),
        "videos": len(soup.find_all("video")),
        "audio": len(soup.find_all("audio")),
        "transcript_tracks": len(soup.find_all("track")),
        "embedded_json": 0,
        "attachments": 0,
        "pagination_links": 0,
    }

    for script in soup.find_all("script"):
        script_type = script.get("type", "").lower()

        if script_type in (
            "application/json",
            "application/ld+json"
        ):
            inventory["embedded_json"] += 1

    extensions = (
        ".pdf", ".csv", ".xlsx", ".xls",
        ".docx", ".json", ".xml", ".geojson",
        ".kml", ".zip", ".txt", ".vtt", ".srt"
    )

    for link in soup.find_all("a", href=True):
        href = link["href"].split("?")[0]
        href = href.split("#")[0].lower()

        if href.endswith(extensions):
            inventory["attachments"] += 1

        rel = link.get("rel", [])

        if "next" in rel or "prev" in rel:
            inventory["pagination_links"] += 1

    return inventory


def assess_completeness(body, extraction):
    inventory = inspect_content(body)

    sections = extraction.get("sections", [])
    resources = []

    for section in sections:
        resources.extend(section.get("resources", []))

    resource_counts = Counter(
        r.get("kind", "unknown")
        for r in resources
    )

    gaps = []

    candidates = {
        "tables": "table_completeness_unverified",
        "images": "image_content_unverified",
        "svg": "svg_content_unverified",
        "canvas": "canvas_content_unverified",
        "iframes": "embedded_content_unverified",
        "videos": "video_content_unverified",
        "audio": "audio_content_unverified",
        "transcript_tracks": "transcript_unverified",
        "embedded_json": "structured_data_unverified",
        "attachments": "attachment_content_unverified",
        "pagination_links": "additional_pages_unverified",
    }

    for kind, reason in candidates.items():
        if inventory[kind] > 0:
            gaps.append({
                "content_type": kind,
                "detected_count": inventory[kind],
                "reason": reason
            })

    return {
        "inventory": inventory,
        "extracted_characters": len(
            extraction.get("text", "")
        ),
        "extracted_sections": len(sections),
        "discovered_resources": len(resources),
        "resource_types": dict(resource_counts),
        "unverified_content": gaps,
        "completeness_verified": False,
        "status": (
            "coverage_gaps_detected"
            if gaps else "requires_validation"
        )
    }
