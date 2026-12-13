import math
import random
import pytest

from app.phase4_knowledge import (
    cosine,
    cosine_validated,
    valid_vector
)

@pytest.mark.parametrize("seed", range(10))
def test_exact_cosine_equivalence(seed):
    rng = random.Random(seed)

    a = [rng.uniform(-1, 1) for _ in range(768)]
    b = [rng.uniform(-1, 1) for _ in range(768)]

    assert valid_vector(a)
    assert valid_vector(b)

    assert cosine(a, b) == cosine_validated(a, b)


@pytest.mark.parametrize("target", [
    0.0,
    0.349999999999,
    0.35,
    0.350000000001,
    0.799999999999,
    0.80,
    0.800000000001,
    1.0,
    -1.0
])
def test_threshold_equivalence(target):
    a = [1.0] + [0.0] * 767

    b = [
        target,
        math.sqrt(max(0.0, 1.0 - target**2))
    ] + [0.0] * 766

    assert valid_vector(a)
    assert valid_vector(b)

    assert cosine(a, b) == cosine_validated(a, b)


@pytest.mark.parametrize("value", [
    float("nan"),
    float("inf"),
    float("-inf"),
    True,
    "1.0",
    None
])
def test_invalid_vector_rejection(value):
    vector = [1.0] * 768
    vector[0] = value

    assert not valid_vector(vector)


def test_zero_vector_rejection():
    assert not valid_vector([0.0] * 768)


def test_wrong_dimensions():
    assert not valid_vector([1.0] * 767)
