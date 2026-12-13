from app.schemas import Phase2Handoff
from app.resource_planner import plan_secondary_sources


def fixture_data():
    handoff = Phase2Handoff(
        research_id="TEST-RESOURCE",
        research_topic="Universal extraction",
        research_objective="Acquire linked datasets",
        sources=[
            {
                "source_id": "S1",
                "url": "https://example.com/article",
                "associated_queries": ["Q1"],
                "associated_subtopics": ["SUB-001"],
                "associated_requirements": ["IR-001"]
            }
        ]
    )

    results = {
        "S1": {
            "status": "success",
            "extraction": {
                "sections": [
                    {
                        "text": "Research report",
                        "resources": [
                            {
                                "url": "https://example.com/report.pdf",
                                "kind": "pdf"
                            },
                            {
                                "url": "https://example.com/data.csv",
                                "kind": "dataset"
                            }
                        ]
                    }
                ]
            }
        }
    }

    return handoff, results


def test_secondary_sources_created():
    h, r = fixture_data()
    assert len(plan_secondary_sources(h, r)) == 2


def test_secondary_source_identity():
    h, r = fixture_data()
    children = plan_secondary_sources(h, r)

    assert children[0].source_id != "S1"
    assert children[0].url.endswith("report.pdf")


def test_secondary_source_provenance():
    h, r = fixture_data()
    child = plan_secondary_sources(h, r)[0]

    assert child.parent_source_id == "S1"
    assert child.parent_url == h.sources[0].url


def test_secondary_research_associations():
    h, r = fixture_data()
    child = plan_secondary_sources(h, r)[0]

    assert child.associated_queries == ["Q1"]
    assert child.associated_subtopics == ["SUB-001"]
    assert child.associated_requirements == ["IR-001"]


def test_secondary_total_limit():
    h, r = fixture_data()
    assert len(plan_secondary_sources(
        h, r, total_limit=1
    )) == 1


def test_secondary_restricted_parent():
    h, r = fixture_data()
    r["S1"]["status"] = "restricted"

    assert not plan_secondary_sources(h, r)


def test_secondary_duplicate_resource():
    h, r = fixture_data()

    resources = r["S1"]["extraction"]["sections"][0]["resources"]
    resources.append(resources[0].copy())

    assert len(plan_secondary_sources(h, r)) == 2


def test_secondary_stable_ids():
    h, r = fixture_data()

    first = plan_secondary_sources(h, r)
    second = plan_secondary_sources(h, r)

    assert first[0].source_id == second[0].source_id
