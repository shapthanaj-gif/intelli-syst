from types import SimpleNamespace as NS

import pytest

from app.completeness_reconciliation import (
    reconcile_completeness
)


PARENT = "https://example.com/research"
CHILD = "https://example.com/statistics.csv"


def make_document(source_id, status="success"):

    return NS(
        source_id=source_id,
        document_id="DOC-" + source_id,
        extraction_metadata=NS(
            completeness={"inventory": {"tables": 1}},
            extraction_status=status
        )
    )


def run_case(
    status,
    acquired=False,
    chunks=0,
    selected=True,
    duplicate=False
):

    parent = make_document("S1")

    sources = [
        NS(source_id="S1", url=PARENT)
    ]

    documents = [parent]

    resources = [{
        "url": CHILD,
        "kind": "dataset"
    }]

    if duplicate:
        resources.append({
            "url": CHILD + "#data",
            "kind": "dataset"
        })

    if selected:
        sources.append(
            NS(source_id="S2", url=CHILD)
        )

    if acquired:
        documents.append(
            make_document("S2", status)
        )

    handoff = NS(sources=sources)

    results = {
        "S1": {
            "status": "success",
            "extraction": {
                "sections": [{
                    "resources": resources
                }]
            }
        }
    }

    if selected:
        results["S2"] = {"status": status}

    output = NS(
        documents=documents,
        chunks=[
            NS(source_id="S2")
            for _ in range(chunks)
        ],
        failures=[]
    )

    reconcile_completeness(
        handoff,
        results,
        output
    )

    return parent.extraction_metadata.completeness


@pytest.mark.parametrize(
    "status,acquired,chunks,selected,expected",
    [
        ("success", True, 2, True, "extracted"),
        ("partial_success", True, 1, True,
         "partially_extracted"),
        ("restricted", False, 0, True, "restricted"),
        ("failed", False, 0, True, "failed"),
        ("unsupported", False, 0, True, "unsupported"),
        ("success", False, 0, False, "not_acquired"),
        ("success", False, 0, True, "missing_document"),
        ("success", True, 0, True, "missing_chunks"),
    ]
)
def test_resource_status(
    status, acquired, chunks, selected, expected
):

    result = run_case(
        status,
        acquired,
        chunks,
        selected
    )

    reconciliation = result["resource_reconciliation"]

    assert reconciliation["total_discovered"] == 1

    assert (
        reconciliation["resources"][0]["status"]
        == expected
    )


def test_duplicate_resource():

    result = run_case(
        "success",
        acquired=True,
        chunks=2,
        duplicate=True
    )

    assert (
        result["resource_reconciliation"]["total_discovered"]
        == 1
    )


def test_original_inventory_preserved():

    result = run_case("failed")

    assert result["inventory"]["tables"] == 1


def test_no_false_completeness_claim():

    result = run_case(
        "success",
        acquired=True,
        chunks=2
    )

    assert result["completeness_verified"] is False


def test_unresolved_resources():

    result = run_case("restricted")

    assert (
        result["resource_reconciliation"]["unresolved_resources"]
        == 1
    )
