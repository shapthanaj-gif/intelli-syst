from types import SimpleNamespace

import pytest

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3


@pytest.mark.asyncio
async def test_iframe_pipeline(monkeypatch, tmp_path):
    import app.phase3 as phase3
    import app.processors as processors
    from app.browser import BrowserPool

    parent_url = "https://example.com/research"
    frame_url = "https://example.com/dashboard"

    parent_html = (
        "<html><main>"
        "<h1>Residential property research</h1>"
        + "".join(
            f"<p>Property research observation {i}.</p>"
            for i in range(30)
        )
        + '<iframe src="/dashboard" '
          'title="Property statistics"></iframe>'
        + "</main></html>"
    ).encode("utf-8")

    frame_html = b"""
    <html>
    <main>
        <h1>Historical property statistics</h1>
        <table>
            <tr>
                <th>Year</th>
                <th>Median price</th>
            </tr>
            <tr>
                <td>2024</td>
                <td>745900</td>
            </tr>
            <tr>
                <td>2025</td>
                <td>810000</td>
            </tr>
        </table>
    </main>
    </html>
    """

    requested = []

    async def fake_fetch(url, *args, **kwargs):
        requested.append(url)

        assert url in (parent_url, frame_url)

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=(
                frame_html if url == frame_url
                else parent_html
            ),
            status="success",
            error_type=None,
            http_status=200,
            content_type="text/html",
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
        research_id="TEST-IFRAME-PIPELINE",
        research_topic="Residential property prices",
        sources=[{
            "source_id": "S1",
            "url": parent_url,
            "associated_queries": ["Q1"],
            "associated_subtopics": ["SUB-001"],
            "associated_requirements": ["IR-001"]
        }]
    )

    output = await run_phase3(
        handoff,
        save=False,
        max_workers=1,
        per_domain=1
    )

    assert requested.count(parent_url) == 1
    assert requested.count(frame_url) == 1

    assert output.processing_summary.total_sources == 2

    document = next(
        d for d in output.documents
        if d.source_metadata.source_url == frame_url
    )

    assert "745900" in document.document_content.text
    assert "810000" in document.document_content.text

    metadata = document.extraction_metadata

    assert metadata.parent_source_id == "S1"
    assert metadata.parent_url == parent_url
    assert metadata.resource_kind == "embedded"
    assert metadata.discovery_depth == 1

    assert document.requirement_ids == ["IR-001"]

    chunks = [
        c for c in output.chunks
        if c.source_id == document.source_id
    ]

    assert chunks

    assert all(
        c.metadata.source_url == frame_url
        for c in chunks
    )

    assert output.handoff.status == "ready"
