import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3


@pytest.mark.asyncio
@pytest.mark.parametrize("restricted", [False, True])
async def test_secondary_resource_pipeline(
    monkeypatch, tmp_path, restricted
):
    import app.phase3 as phase3
    import app.processors as processors

    parent_url = "https://example.com/research"
    child_url = "https://example.com/prices.csv"

    html = (
        "<html><main><h1>Property research</h1>"
        + "".join(
            f"<p>Research observation {i}: "
            "Residential property market statistics.</p>"
            for i in range(30)
        )
        + '<a href="/prices.csv">Price dataset</a>'
        + "</main></html>"
    ).encode("utf-8")

    csv_body = (
        b"Year,MedianPrice\n"
        b"2024,745900\n"
        b"2025,810000\n"
    )

    requested = []

    async def fake_fetch(url, *args, **kwargs):
        requested.append(url)

        is_child = url == child_url
        denied = is_child and restricted

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=(
                b"" if denied else
                csv_body if is_child else html
            ),
            status="restricted" if denied else "success",
            error_type="access_forbidden" if denied else None,
            http_status=403 if denied else 200,
            content_type=(
                "text/csv" if is_child else "text/html"
            ),
            retryable=False,
            retry_attempts=0,
            retry_after=None,
            cache_hit=False,
            cache_ttl=None,
            retrieved_at="2026-12-06T10:00:00Z"
        )

    monkeypatch.setattr(
        processors, "fetch_raw", fake_fetch
    )

    monkeypatch.setattr(
        phase3,
        "get_settings",
        lambda: SimpleNamespace(
            object_store_dir=str(tmp_path)
        )
    )

    handoff = Phase2Handoff(
        research_id="TEST-SECONDARY",
        research_topic="Property prices",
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
    assert requested.count(child_url) == 1

    assert output.processing_summary.total_sources == 2

    parent = next(
        d for d in output.documents
        if d.source_id == "S1"
    )

    assert parent.extraction_metadata.completeness is not None

    if restricted:
        assert output.processing_summary.restricted == 1
        assert len(output.documents) == 1
        assert any(
            f.acquisition_status == "restricted"
            for f in output.failures
        )
        return

    assert len(output.documents) == 2

    child = next(
        d for d in output.documents
        if d.source_id != "S1"
    )

    assert child.source_metadata.source_url == child_url
    assert child.extraction_metadata.parent_source_id == "S1"
    assert child.extraction_metadata.parent_url == parent_url
    assert child.extraction_metadata.discovery_depth == 1

    assert child.query_ids == ["Q1"]
    assert child.subtopic_ids == ["SUB-001"]
    assert child.requirement_ids == ["IR-001"]

    assert "745900" in child.document_content.text
    assert "810000" in child.document_content.text

    original = Path(
        child.extraction_metadata.original_path
    )

    assert original.exists()
    assert original.read_bytes() == csv_body

    assert child.extraction_metadata.original_hash == (
        hashlib.sha256(csv_body).hexdigest()
    )

    child_chunks = [
        c for c in output.chunks
        if c.source_id == child.source_id
    ]

    assert child_chunks

    assert all(
        c.metadata.source_url == child_url
        for c in child_chunks
    )

    assert output.handoff.status == "ready"
