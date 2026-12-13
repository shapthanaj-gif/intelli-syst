from app.resource_acquisition import select_resources
from app.resource_planner import plan_secondary_sources
from app.schemas import Phase2Handoff


PARENT = "https://example.com/research"
API = "https://example.com/api/prices"


def resource():
    return {
        "url": API,
        "kind": "network_json",
        "content_type": "application/json",
        "discovery_method": "playwright_response"
    }


def test_extensionless_api():
    result = select_resources([resource()], PARENT)
    assert len(result) == 1


def test_network_api_provenance():
    result = select_resources([resource()], PARENT)
    assert result[0]["parent_url"] == PARENT


def test_invalid_network_content_type():
    r = resource()
    r["content_type"] = "text/html"
    assert not select_resources([r], PARENT)


def test_duplicate_api():
    result = select_resources(
        [resource(), resource()], PARENT
    )
    assert len(result) == 1


def test_api_with_query_excluded():
    r = resource()
    r["url"] += "?token=example"
    assert not select_resources([r], PARENT)


def test_api_requires_discovery_method():
    r = resource()
    r.pop("discovery_method")
    assert not select_resources([r], PARENT)


def test_network_api_planning():
    handoff = Phase2Handoff(
        research_id="TEST-NETWORK",
        research_topic="Property prices",
        sources=[
            {
                "source_id": "S1",
                "url": PARENT,
                "associated_requirements": ["IR-001"]
            }
        ]
    )

    results = {
        "S1": {
            "status": "success",
            "network_resources": [resource()],
            "extraction": {"sections": []}
        }
    }

    children = plan_secondary_sources(
        handoff, results
    )

    assert len(children) == 1
    assert children[0].url == API
    assert children[0].parent_source_id == "S1"
    assert children[0].resource_kind == "network_json"
    assert children[0].associated_requirements == ["IR-001"]


def test_network_api_limit():
    resources = []

    for i in range(20):
        r = resource()
        r["url"] += f"/{i}"
        resources.append(r)

    assert len(
        select_resources(resources, PARENT, limit=5)
    ) == 5
