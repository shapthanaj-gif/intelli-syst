from types import SimpleNamespace

from app.phase2_search import canonical, source_id
from app.resource_planner import plan_secondary_sources
from app.schemas import Phase2Handoff


def make_handoff(extra=None):

    sources = [
        {
            "source_id": "SRC-PARENT",
            "url": "https://example.org/research",
            "associated_queries": ["Q-001"],
            "associated_subtopics": ["SUB-001"],
            "associated_requirements": ["IR-001"]
        }
    ]

    sources.extend(extra or [])

    return Phase2Handoff(
        research_id="RES-IDENTITY",
        research_topic="Fixture research",
        sources=sources
    )


def make_results(urls):

    return {
        "SRC-PARENT": {
            "status": "success",
            "raw": SimpleNamespace(
                final_url="https://example.org/research"
            ),
            "extraction": {
                "sections": [
                    {
                        "resources": [
                            {
                                "url": url,
                                "kind": "dataset",
                                "label": "Research data"
                            }
                            for url in urls
                        ]
                    }
                ]
            }
        }
    }


def test_unified_source_identity():

    url = "https://example.org/prices.csv"

    children = plan_secondary_sources(
        make_handoff(),
        make_results([url])
    )

    assert len(children) == 1

    assert children[0].source_id == source_id(
        canonical(url)
    )


def test_canonical_resource_deduplication():

    children = plan_secondary_sources(
        make_handoff(),
        make_results([
            "https://example.org/prices.csv",
            "https://example.org/prices.csv?utm_source=test",
            "https://example.org/prices.csv#section"
        ])
    )

    assert len(children) == 1


def test_existing_phase2_source_not_reacquired():

    url = "https://example.org/prices.csv"

    handoff = make_handoff([
        {
            "source_id": source_id(canonical(url)),
            "url": url
        }
    ])

    children = plan_secondary_sources(
        handoff,
        make_results([
            url + "?utm_source=test"
        ])
    )

    assert children == []


def test_distinct_query_resources_preserved():

    children = plan_secondary_sources(
        make_handoff(),
        make_results([
            "https://example.org/prices.csv?year=2024",
            "https://example.org/prices.csv?year=2025"
        ])
    )

    assert len(children) == 2

    assert children[0].source_id != children[1].source_id


def test_unified_identity_preserves_provenance():

    url = "https://example.org/prices.csv"

    children = plan_secondary_sources(
        make_handoff(),
        make_results([url])
    )

    child = children[0]

    assert child.parent_source_id == "SRC-PARENT"
    assert child.associated_queries == ["Q-001"]
    assert child.associated_subtopics == ["SUB-001"]
    assert child.associated_requirements == ["IR-001"]
    assert child.url == url
    assert child.discovery_depth == 1

