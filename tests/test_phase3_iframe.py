from bs4 import BeautifulSoup

from app.processors import discover_resources
from app.resource_acquisition import select_resources
from app.resource_planner import plan_secondary_sources
from app.schemas import Phase2Handoff


PARENT = "https://example.com/research"
FRAME = "https://example.com/dashboard"


def resource(url=FRAME):
    return {
        "url": url,
        "kind": "embedded",
        "label": "Research dashboard"
    }


def test_iframe_discovery():
    soup = BeautifulSoup(
        '<iframe src="/dashboard" '
        'title="Research dashboard"></iframe>',
        "html.parser"
    )

    result = discover_resources(soup, PARENT)

    assert len(result) == 1
    assert result[0]["url"] == FRAME
    assert result[0]["kind"] == "embedded"


def test_iframe_selection():
    assert len(
        select_resources([resource()], PARENT)
    ) == 1


def test_iframe_parent_provenance():
    result = select_resources([resource()], PARENT)
    assert result[0]["parent_url"] == PARENT


def test_duplicate_iframe():
    result = select_resources(
        [resource(), resource()], PARENT
    )

    assert len(result) == 1


def test_self_reference():
    assert not select_resources(
        [resource(PARENT)], PARENT
    )


def test_cross_origin_iframe():
    assert not select_resources(
        [resource("https://other.example.com/dashboard")],
        PARENT
    )


def test_iframe_query_excluded():
    assert not select_resources(
        [resource(FRAME + "?token=example")],
        PARENT
    )


def test_iframe_credentials_excluded():
    assert not select_resources(
        [resource("https://user:pass@example.com/dashboard")],
        PARENT
    )


def test_iframe_non_http_excluded():
    assert not select_resources(
        [resource("file:///private/dashboard")],
        PARENT
    )


def test_iframe_different_port():
    assert not select_resources(
        [resource("https://example.com:8443/dashboard")],
        PARENT
    )


def test_iframe_limit():
    resources = [
        resource(FRAME + f"/{i}")
        for i in range(20)
    ]

    assert len(
        select_resources(resources, PARENT, limit=5)
    ) == 5


def test_iframe_planning():
    handoff = Phase2Handoff(
        research_id="TEST-IFRAME",
        research_topic="Property statistics",
        sources=[{
            "source_id": "S1",
            "url": PARENT,
            "associated_queries": ["Q1"],
            "associated_subtopics": ["SUB-001"],
            "associated_requirements": ["IR-001"]
        }]
    )

    results = {
        "S1": {
            "status": "success",
            "extraction": {
                "sections": [{
                    "resources": [resource()]
                }]
            }
        }
    }

    children = plan_secondary_sources(
        handoff, results
    )

    assert len(children) == 1
    assert children[0].url == FRAME
    assert children[0].parent_source_id == "S1"
    assert children[0].resource_kind == "embedded"
    assert children[0].discovery_depth == 1
    assert children[0].associated_requirements == ["IR-001"]
