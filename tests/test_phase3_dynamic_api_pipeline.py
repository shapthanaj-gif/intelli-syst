from types import SimpleNamespace

import pytest

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3


@pytest.mark.asyncio
async def test_dynamic_api_pipeline(monkeypatch, tmp_path):
    import app.phase3 as phase3
    import app.processors as processors
    from app.browser import BrowserPool

    parent_url = "https://example.com/property"
    api_url = "https://example.com/api/prices"

    html = b"""
    <html>
    <main>
    <h1>Residential property statistics</h1>
    <p>Historical property prices.</p>
    <canvas id="price-chart"></canvas>
    </main>
    </html>
    """

    api_body = b"""
    {
        "location": "Bringelly",
        "records": [
            {"year": 2024, "median_price": 745900},
            {"year": 2025, "median_price": 810000}
        ]
    }
    """

    requested = []

    async def fake_fetch(url, *args, **kwargs):
        requested.append(url)
        is_api = url == api_url

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=api_body if is_api else html,
            status="success",
            error_type=None,
            http_status=200,
            content_type=(
                "application/json" if is_api
                else "text/html"
            ),
            retryable=False,
            retry_attempts=0,
            retry_after=None,
            cache_hit=False,
            cache_ttl=None,
            retrieved_at="2026-12-06T10:00:00Z"
        )

    async def fake_render(self, url):
        assert url == parent_url

        return {
            "ok": True,
            "html": html.decode("utf-8"),
            "network_resources": [
                {
                    "url": api_url,
                    "kind": "network_json",
                    "content_type": "application/json",
                    "discovery_method": "playwright_response",
                    "verification_status": "unverified"
                }
            ]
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
        research_id="TEST-DYNAMIC-API",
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
    assert requested.count(api_url) == 1

    assert output.processing_summary.total_sources == 2

    api_document = next(
        d for d in output.documents
        if d.source_metadata.source_url == api_url
    )

    assert api_document.extraction_metadata.parent_source_id == "S1"

    assert api_document.extraction_metadata.resource_kind == "network_json"

    assert "745900" in api_document.document_content.text
    assert "810000" in api_document.document_content.text

    assert api_document.requirement_ids == ["IR-001"]

    api_chunks = [
        c for c in output.chunks
        if c.source_id == api_document.source_id
    ]

    assert api_chunks

    assert all(
        c.metadata.source_url == api_url
        for c in api_chunks
    )

    assert output.handoff.status == "ready"
