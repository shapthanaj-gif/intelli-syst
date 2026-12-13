
from types import SimpleNamespace

import pytest

from app.phase4_knowledge import (
    select_hybrid_candidates
)


def row(cid, digest=None):
    return SimpleNamespace(
        chunk_id=cid,
        source_id=cid,
        content_hash=digest or cid
    )


def select(rows, lexical, semantic, k=5):

    def score(c):
        return (
            lexical.get(c.chunk_id, 0)
            + semantic.get(c.chunk_id, 0) * .30
            + .05
        )

    return select_hybrid_candidates(
        rows, score, lexical, semantic, k
    )


def test_strong_semantic_preserved():

    result = select(
        [row("L"), row("S")],
        {"L": .65, "S": 0},
        {"L": 0, "S": 1.0}
    )

    assert [c.chunk_id for c in result] == ["L", "S"]


@pytest.mark.parametrize("similarity", [
    0.0, 0.35, 0.50, 0.79
])
def test_weak_semantic_not_promoted(similarity):

    result = select(
        [row("L"), row("S")],
        {"L": .65, "S": 0},
        {"L": 0, "S": similarity}
    )

    assert [c.chunk_id for c in result] == ["L"]


def test_duplicate_content_not_promoted():

    result = select(
        [row("L", "HASH"), row("S", "HASH")],
        {"L": .65, "S": 0},
        {"L": 0, "S": 1.0}
    )

    assert [c.chunk_id for c in result] == ["L"]


def test_single_result_preserves_best():

    result = select(
        [row("L"), row("S")],
        {"L": .65, "S": 0},
        {"L": 0, "S": 1.0},
        k=1
    )

    assert [c.chunk_id for c in result] == ["L"]


def test_result_limit_preserved():

    result = select(
        [row("L1"), row("L2"), row("S")],
        {"L1": .65, "L2": .60, "S": 0},
        {"L1": 0, "L2": 0, "S": 1.0},
        k=2
    )

    assert [c.chunk_id for c in result] == ["L1", "S"]


def test_empty_candidates():

    assert select([], {}, {}) == []


def test_best_semantic_candidate_selected():

    result = select(
        [row("L"), row("S1"), row("S2")],
        {"L": .65, "S1": 0, "S2": 0},
        {"L": 0, "S1": .85, "S2": .99},
        k=2
    )

    assert [c.chunk_id for c in result] == ["L", "S2"]
