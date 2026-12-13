from types import SimpleNamespace

import pytest

from app.schemas import Phase2Handoff
from app.phase3 import run_phase3


BASE = "https://example.com/research"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "total_pages,expected_pages,cycle",
    [
        (3, 3, False),
        (5, 5, False),
        (10, 5, False),
        (3, 3, True),
    ]
)
async def test_multi_page_pipeline(
    monkeypatch,
    tmp_path,
    total_pages,
    expected_pages,
    cycle
):
    import app.phase3 as phase3
    import app.processors as processors
    from app.browser import BrowserPool

    requested = []

    async def fake_fetch(url, *args, **kwargs):
        requested.append(url)

        page = (
            int(url.split("page=")[1])
            if "page=" in url else 1
        )

        next_link = ""

        if page < total_pages:
            next_link = (
                f'<link rel="next" '
                f'href="?page={page + 1}">'
            )
        elif cycle:
            next_link = (
                f'<link rel="next" href="{BASE}">'
            )

        html = (
            "<html><head>"
            + next_link
            + "</head><main>"
            + f"<h1>Property statistics page {page}</h1>"
            + "".join(
                f"<p>Page {page}, record {i}: "
                f"Property price {700000 + page * 1000 + i}."
                "</p>"
                for i in range(30)
            )
            + "</main></html>"
        ).encode("utf-8")

        return SimpleNamespace(
            url=url,
            final_url=url,
            body=html,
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
        research_id="TEST-MULTIPAGE",
        research_topic="Residential property prices",
        sources=[{
            "source_id": "S1",
            "url": BASE,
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

    assert len(requested) == expected_pages
    assert len(set(requested)) == expected_pages

    assert (
        output.processing_summary.total_sources
        == expected_pages
    )

    assert len(output.documents) == expected_pages

    for page in range(1, expected_pages + 1):
        url = BASE if page == 1 else BASE + f"?page={page}"

        document = next(
            d for d in output.documents
            if d.source_metadata.source_url == url
        )

        assert str(
            700000 + page * 1000
        ) in document.document_content.text

        assert document.requirement_ids == ["IR-001"]

        metadata = document.extraction_metadata

        assert metadata.discovery_depth == page - 1

        if page > 1:
            assert metadata.resource_kind == "pagination"
            assert metadata.parent_source_id

        assert any(
            chunk.source_id == document.source_id
            for chunk in output.chunks
        )

    assert output.handoff.status == "ready"
