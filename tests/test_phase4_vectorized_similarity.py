import math
import random
import pytest

from app.phase4_knowledge import cosine
from app.vectorized_similarity import filter_semantic_batch


def reference(query, batch, threshold):
    result = {}

    for chunk_id, embedding in batch:
        score = cosine(query, embedding)

        if score >= threshold:
            result[chunk_id] = score

    return result


@pytest.mark.parametrize("seed", range(10))
def test_random_batch_equivalence(seed):
    rng = random.Random(seed)

    query = [rng.uniform(-1, 1) for _ in range(768)]

    batch = [
        (
            str(i),
            [rng.uniform(-1, 1) for _ in range(768)]
        )
        for i in range(200)
    ]

    batch.append(("positive", query))
    batch.append(("negative", [-x for x in query]))

    assert filter_semantic_batch(query, batch) == reference(
        query, batch, 0.35
    )


@pytest.mark.parametrize("threshold", [0.35, 0.80])
@pytest.mark.parametrize("delta", [
    -1e-9, -1e-12, 0.0, 1e-12, 1e-9
])
def test_threshold_boundaries(threshold, delta):
    target = threshold + delta

    query = [1.0] + [0.0] * 767

    embedding = [
        target,
        math.sqrt(1.0 - target**2)
    ] + [0.0] * 766

    batch = [("boundary", embedding)]

    assert filter_semantic_batch(
        query, batch, threshold
    ) == reference(query, batch, threshold)


@pytest.mark.parametrize("scale", [
    1e-300, 1e-150, 1.0, 1e150, 1e300
])
def test_extreme_vector_scales(scale):
    query = [scale] * 768

    batch = [
        ("positive", [scale] * 768),
        ("negative", [-scale] * 768)
    ]

    assert filter_semantic_batch(query, batch) == reference(
        query, batch, 0.35
    )


def test_empty_batch():
    query = [1.0] + [0.0] * 767

    assert filter_semantic_batch(query, []) == {}


def test_numpy_unavailable(monkeypatch):
    import app.vectorized_similarity as module

    monkeypatch.setattr(module, "np", None)

    query = [1.0] + [0.0] * 767
    batch = [("target", query)]

    assert module.filter_semantic_batch(
        query, batch
    ) == reference(query, batch, 0.35)
