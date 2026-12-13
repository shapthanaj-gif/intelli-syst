import json


def _record(content_type, source_type, method, confidence):
    return {
        "detected_content_type": content_type or "unknown",
        "detected_source_type": source_type,
        "detection_method": method,
        "confidence": confidence,
        "requires_specialized_processing": source_type != "html",
    }


def detect_source_type(body: bytes, content_type: str, url: str) -> dict:
    ct = (content_type or "").split(";")[0].strip().lower()
    head = body[:2048].lstrip()
    low = head.lower()
    path = url.lower().split("?")[0]

    # Raster image signatures
    if (
        body.startswith(b"\x89PNG\r\n\x1a\n")
        or body.startswith(b"\xff\xd8\xff")
        or body.startswith((b"GIF87a", b"GIF89a"))
        or body.startswith((b"II*\x00", b"MM\x00*"))
        or body.startswith(b"BM")
        or (
            body.startswith(b"RIFF")
            and body[8:12] == b"WEBP"
        )
    ):
        return _record(
            ct or "image/unknown",
            "image",
            "magic_bytes",
            "high"
        )

    # 1. magic bytes (strongest signal)
    if body[:5] == b"%PDF-":
        return _record(ct or "application/pdf", "pdf", "magic_bytes", "high")
    if body[:4] == b"PK\x03\x04":
        if path.endswith(".xlsx") or "spreadsheetml" in ct:
            return _record(ct, "excel", "magic_bytes", "high")
        if path.endswith(".docx") or "wordprocessingml" in ct:
            return _record(ct, "docx", "magic_bytes", "high")
        return _record(ct, "other", "magic_bytes", "medium")

    # 2. content inspection
    if b"<rss" in low or b"<feed" in low or b"<rdf:rdf" in low:
        return _record(ct or "application/xml", "rss", "content_inspection", "high")
    if low[:1] in (b"{", b"["):
        try:
            json.loads(body)
            return _record(ct or "application/json", "json", "content_inspection", "high")
        except Exception:
            pass
    if low.startswith(b"<!doctype html") or b"<html" in low:
        return _record(ct or "text/html", "html", "content_inspection", "high")

    # 3. Content-Type header
    if ct in ("text/html", "application/xhtml+xml"):
        return _record(ct, "html", "http_content_type", "medium")
    if ct == "text/csv" or path.endswith(".csv"):
        return _record(ct, "csv", "http_content_type", "medium")
    if "xml" in ct or path.endswith(".xml"):
        return _record(ct, "xml", "http_content_type", "medium")
    if ct == "text/plain":
        return _record(ct, "text", "http_content_type", "medium")
    if "json" in ct:
        return _record(ct, "json", "http_content_type", "low")

    # 4. file extension (weakest signal)
    for ext, st in ((".pdf", "pdf"), (".docx", "docx"), (".rss", "rss"), (".xml", "xml"),
                    (".json", "json"), (".txt", "text"), (".html", "html"), (".htm", "html")):
        if path.endswith(ext):
            return _record(ct, st, "file_extension", "low")

    return _record(ct, "other", "unknown", "low")