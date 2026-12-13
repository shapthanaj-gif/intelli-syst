
import pytest

import app.hybrid_discovery as hybrid


@pytest.mark.parametrize("text,expected", [
    ("Median price 810000 AUD", {"810000"}),
    ("Interest rate 4.75", {"4.75"}),
    ("Annual change -12.5", {"-12.5"}),
    ("Growth +5.2", {"+5.2"}),
    ("Rate 4.75 versus 475", {"4.75", "475"}),
    ("Value 5", {"5"}),
    ("No numeric information", set()),
    ("Price 810000 versus 81000", {"810000", "81000"})
])
def test_numeric_tokens(text, expected):

    assert hybrid.numeric_tokens(text) == expected


@pytest.mark.asyncio
async def test_hybrid_preserves_semantic_candidates(monkeypatch):

    async def fake_retrieve(*args, **kwargs):
        return [
            {
                "chunk_id": "SEMANTIC-ONLY",
                "text": "Residential dwelling valuation"
            },
            {
                "chunk_id": "LEXICAL",
                "text": "Median price 810000 AUD"
            }
        ]

    monkeypatch.setattr(
        hybrid, "retrieve", fake_retrieve
    )

    monkeypatch.setattr(
        hybrid, "retrieve_structured",
        lambda *a, **kw: []
    )

    monkeypatch.setattr(
        hybrid, "discover_fts",
        lambda *a, **kw: [
            {"chunk_id": "LEXICAL"},
            {"chunk_id": "FTS-ONLY"}
        ]
    )

    result = await hybrid.discover_candidates(
        "RES-TEST",
        {
            "requirement_id": "IR-001",
            "description": "Median price 810000"
        },
        None
    )

    assert [
        c["chunk_id"]
        for c in result["text_candidates"]
    ] == ["SEMANTIC-ONLY", "LEXICAL"]

    assert result["summary"]["fts_overlap_count"] == 1
    assert result["summary"]["fts_only_count"] == 1
    assert result["summary"]["text_only_count"] == 1
    assert result["summary"]["fts_evidence_eligible"] is False

    assert result["text_candidates"][1][
        "numeric_diagnostics"
    ]["matched"] == ["810000"]


@pytest.mark.asyncio
async def test_hybrid_fts_failure_fallback(monkeypatch):

    async def fake_retrieve(*args, **kwargs):
        return [
            {
                "chunk_id": "VALID",
                "text": "Verified candidate text"
            }
        ]

    def fail(*args, **kwargs):
        raise RuntimeError("FTS unavailable")

    monkeypatch.setattr(
        hybrid, "retrieve", fake_retrieve
    )

    monkeypatch.setattr(
        hybrid, "retrieve_structured",
        lambda *a, **kw: []
    )

    monkeypatch.setattr(
        hybrid, "discover_fts", fail
    )

    result = await hybrid.discover_candidates(
        "RES-TEST",
        {
            "requirement_id": "IR-001",
            "description": "Property prices"
        },
        None
    )

    assert result["summary"]["fts_status"] == "fallback"
    assert result["fts_candidates"] == []
    assert result["text_candidates"][0]["chunk_id"] == "VALID"
