import math
import random
import struct

import pytest

from sqlalchemy import create_engine, Table, Column
from sqlalchemy import MetaData, Integer, select, text

from app.database.binary_embedding import (
    encode_embedding,
    decode_embedding,
    SQLiteEmbeddingType
)

from app.phase4_knowledge import cosine


@pytest.mark.parametrize("seed", range(10))
def test_lossless_roundtrip(seed):
    rng = random.Random(seed)

    vector = [
        rng.uniform(-1, 1)
        for _ in range(768)
    ]

    encoded = encode_embedding(vector)

    assert isinstance(encoded, bytes)
    assert len(encoded) == 6148

    decoded = decode_embedding(encoded)

    assert decoded == vector

    assert struct.pack("<768d", *decoded) == struct.pack(
        "<768d", *vector
    )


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
def test_cosine_preservation(target):
    query = [1.0] + [0.0] * 767

    vector = [
        target,
        math.sqrt(max(0, 1 - target**2))
    ] + [0.0] * 766

    restored = decode_embedding(
        encode_embedding(vector)
    )

    assert cosine(query, vector) == cosine(
        query, restored
    )


@pytest.mark.parametrize("value", [
    True,
    "1.0",
    None,
    float("nan"),
    float("inf")
])
def test_invalid_values_remain_json(value):
    vector = [1.0] * 768
    vector[0] = value

    assert isinstance(encode_embedding(vector), str)


def test_corrupt_binary():
    assert decode_embedding(b"AXV1invalid") is None


def test_mixed_sqlite_storage(monkeypatch):
    engine = create_engine("sqlite:///:memory:")

    metadata = MetaData()

    table = Table(
        "vectors",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("embedding", SQLiteEmbeddingType())
    )

    metadata.create_all(engine)

    vector = [1.0] + [0.0] * 767

    with engine.begin() as db:

        monkeypatch.setenv("AXIO_BINARY_EMBEDDINGS", "0")

        db.execute(table.insert().values(
            id=1, embedding=vector
        ))

        monkeypatch.setenv("AXIO_BINARY_EMBEDDINGS", "1")

        db.execute(table.insert().values(
            id=2, embedding=vector
        ))

        rows = db.execute(
            select(table.c.embedding).order_by(table.c.id)
        ).scalars().all()

        assert rows == [vector, vector]

        types = db.execute(text(
            "SELECT typeof(embedding) "
            "FROM vectors ORDER BY id"
        )).scalars().all()

        assert types == ["text", "blob"]

        # Disabling binary writes must not break binary reads.
        monkeypatch.setenv("AXIO_BINARY_EMBEDDINGS", "0")

        assert db.execute(
            select(table.c.embedding).where(table.c.id == 2)
        ).scalar_one() == vector

    engine.dispose()
