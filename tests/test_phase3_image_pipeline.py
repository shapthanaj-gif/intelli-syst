import io
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3


@pytest.mark.asyncio
async def test_website_image_pipeline(monkeypatch, tmp_path):
    import app.phase3 as phase3
    import app.processors as processors
    from app.browser import BrowserPool

    parent_url = "https://example.com/research"
    image_url = "https://example.com/statistics.png"

    image = Image.new("RGB", (1000, 300), "white")

    draw = ImageDraw.Draw(image)

    font = ImageFont.truetype(
        "C:/Windows/Fonts/arial.ttf", 48
    )

    draw.multiline_text(
        (30, 30),
        "2024: 745900\n2025: 810000",
        fill="black",
        font=font,
        spacing=20
    )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    image_body = buffer.getvalue()

    html = (
        "<html><main>"
        "<h1>Residential property research</h1>"
        + "".join(
            f"<p>Research observation {i}: "
            "Residential property market statistics.</p>"
            for i in range(30)
        )
        + '<img src="/statistics.png" '
          'alt="Historical property price statistics">'
        + "</main></html>"
    ).encode("utf-8")

    requested = []

    async def fake_fetch(url, *args, **kwargs):
        requested.append(url)

        assert url in (parent_url, image_url)

        is_image = url == image_url

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=image_body if is_image else html,
            status="success",
            error_type=None,
            http_status=200,
            content_type=(
                "image/png" if is_image else "text/html"
            ),
            retryable=False,
            retry_attempts=0,
            retry_after=None,
            cache_hit=False,
            cache_ttl=None,
            retrieved_at="2026-12-06T10:00:00Z"
        )

    async def fake_render(self, url):
        return {
            "ok": False,
            "error": "browser_disabled_for_test"
        }

    monkeypatch.setattr(
        processors, "fetch_raw", fake_fetch
    )

    monkeypatch.setattr(
        BrowserPool, "render", fake_render
    )

    monkeypatch.setattr(
        phase3,
        "get_settings",
        lambda: SimpleNamespace(
            object_store_dir=str(tmp_path)
        )
    )

    handoff = Phase2Handoff(
        research_id="TEST-IMAGE-PIPELINE",
        research_topic="Residential property prices",
        sources=[
            {
                "source_id": "S1",
                "url": parent_url,
                "associated_queries": ["Q1"],
                "associated_subtopics": ["SUB-001"],
                "associated_requirements": ["IR-001"]
            }
        ]
    )

    output = await run_phase3(
        handoff,
        save=False,
        max_workers=1,
        per_domain=1
    )

    assert requested.count(parent_url) == 1
    assert requested.count(image_url) == 1

    assert output.processing_summary.total_sources == 2

    document = next(
        d for d in output.documents
        if d.source_metadata.source_url == image_url
    )

    metadata = document.extraction_metadata

    assert metadata.parent_source_id == "S1"
    assert metadata.parent_url == parent_url
    assert metadata.resource_kind == "image"
    assert metadata.discovery_depth == 1

    assert metadata.extraction_method == "tesseract_ocr"

    assert "745900" in document.document_content.text
    assert "810000" in document.document_content.text

    assert metadata.image_ocr[
        "verification_status"
    ] == "unverified"

    assert document.requirement_ids == ["IR-001"]

    original = Path(metadata.original_path)

    assert original.exists()
    assert original.read_bytes() == image_body

    assert metadata.original_hash == (
        hashlib.sha256(image_body).hexdigest()
    )

    chunks = [
        c for c in output.chunks
        if c.source_id == document.source_id
    ]

    assert chunks

    assert all(
        c.metadata.source_url == image_url
        for c in chunks
    )

    assert output.handoff.status == "ready"
