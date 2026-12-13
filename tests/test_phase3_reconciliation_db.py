import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3
from app.storage import load_phase3


@pytest.mark.asyncio
async def test_reconciliation_database_pipeline(
    monkeypatch,
    tmp_path
):
    import app.phase3 as phase3
    import app.processors as processors
    import app.storage as storage
    from app.browser import BrowserPool

    parent_url = "https://example.com/research"
    success_url = "https://example.com/prices.csv"
    restricted_url = "https://example.com/restricted.csv"
    failed_url = "https://example.com/missing.csv"

    research_id = "TEST-RECONCILIATION-DB"

    monkeypatch.setattr(
        storage,
        "DB_PATH",
        str(tmp_path / "research.db")
    )

    monkeypatch.setattr(
        storage,
        "ORIGINALS",
        tmp_path / "originals"
    )

    monkeypatch.setattr(
        phase3,
        "get_settings",
        lambda: SimpleNamespace(
            object_store_dir=str(tmp_path / "objects")
        )
    )

    parent_html = (
        "<html><main>"
        "<h1>Residential property research</h1>"
        + "".join(
            f"<p>Property market observation {i}: "
            "Historical residential property statistics.</p>"
            for i in range(30)
        )
        + '<a href="/prices.csv">Property dataset</a>'
        + '<a href="/restricted.csv">Restricted dataset</a>'
        + '<a href="/missing.csv">Missing dataset</a>'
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

        if url == parent_url:
            body = parent_html
            status = "success"
            error = None
            code = 200
            content_type = "text/html"

        elif url == success_url:
            body = csv_body
            status = "success"
            error = None
            code = 200
            content_type = "text/csv"

        elif url == restricted_url:
            body = b""
            status = "restricted"
            error = "access_forbidden"
            code = 403
            content_type = "text/plain"

        elif url == failed_url:
            body = b""
            status = "failed"
            error = "not_found"
            code = 404
            content_type = "text/plain"

        else:
            raise AssertionError(
                f"Unexpected URL: {url}"
            )

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=body,
            status=status,
            error_type=error,
            http_status=code,
            content_type=content_type,
            retryable=False,
            retry_attempts=0,
            retry_after=None,
            cache_hit=False,
            cache_ttl=None,
            retrieved_at="2026-12-07T10:00:00Z"
        )

    async def fake_render(self, url):
        return {
            "ok": False,
            "error": "browser_disabled_for_test"
        }

    monkeypatch.setattr(
        processors,
        "fetch_raw",
        fake_fetch
    )

    monkeypatch.setattr(
        BrowserPool,
        "render",
        fake_render
    )

    handoff = Phase2Handoff(
        research_id=research_id,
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
        save=True,
        max_workers=1,
        per_domain=1
    )

    # Acquisition validation

    assert len(requested) == 4
    assert len(set(requested)) == 4

    assert output.processing_summary.total_sources == 4
    assert len(output.documents) == 2

    assert output.processing_summary.restricted == 1
    assert output.processing_summary.failed == 1

    # Reconciliation validation

    parent = next(
        d for d in output.documents
        if d.source_id == "S1"
    )

    reconciliation = (
        parent.extraction_metadata.completeness[
            "resource_reconciliation"
        ]
    )

    records = {
        r["url"]: r
        for r in reconciliation["resources"]
    }

    assert reconciliation["total_discovered"] == 3

    assert records[success_url]["status"] == "extracted"
    assert records[restricted_url]["status"] == "restricted"
    assert records[failed_url]["status"] == "failed"

    assert reconciliation["unresolved_resources"] == 2

    assert reconciliation["completeness_verified"] is False

    # SQLite persistence validation

    assert Path(storage.DB_PATH).exists()

    loaded = load_phase3(research_id)

    assert loaded is not None

    assert len(loaded.documents) == len(output.documents)
    assert len(loaded.chunks) == len(output.chunks)
    assert len(loaded.failures) == len(output.failures)

    loaded_parent = next(
        d for d in loaded.documents
        if d.source_id == "S1"
    )

    assert (
        loaded_parent.extraction_metadata.completeness
        == parent.extraction_metadata.completeness
    )

    # Dataset preservation

    dataset = next(
        d for d in loaded.documents
        if d.source_metadata.source_url == success_url
    )

    assert "745900" in dataset.document_content.text
    assert "810000" in dataset.document_content.text

    assert dataset.requirement_ids == ["IR-001"]

    metadata = dataset.extraction_metadata

    assert metadata.parent_source_id == "S1"
    assert metadata.parent_url == parent_url

    assert Path(metadata.original_path).exists()

    assert (
        Path(metadata.original_path).read_bytes()
        == csv_body
    )

    assert (
        metadata.original_hash
        == hashlib.sha256(csv_body).hexdigest()
    )

    # Chunk provenance validation

    chunks = [
        c for c in loaded.chunks
        if c.source_id == dataset.source_id
    ]

    assert chunks

    assert all(
        c.metadata.source_url == success_url
        for c in chunks
    )

    assert loaded.handoff.status == "ready"

    print("Database persistence: PASSED")
    print("Resource reconciliation: PASSED")
    print("Original file preservation: PASSED")
    print("Chunk provenance: PASSED")
    print("Reconciliation:", reconciliation)
