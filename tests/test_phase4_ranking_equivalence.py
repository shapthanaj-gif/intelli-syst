import hashlib
import random

import pytest

from app.database.session import (
    init_db,
    get_db_session,
    reset_db_engine
)

from app.database.models import (
    ResearchJobRow,
    SourceRow,
    DocumentVersionRow,
    ContentChunkRow,
    ChunkEmbeddingRow
)

from app.config.settings import get_settings
from app.phase4_knowledge import retrieve
from sqlalchemy import text


VECTOR = [1.0] + [0.0] * 767
ORTHOGONAL = [0.0, 1.0] + [0.0] * 766


class SemanticGateway:

    async def embed(self, texts):
        return [VECTOR for _ in texts]


class LexicalGateway:

    async def embed(self, texts):
        return []


@pytest.fixture
def database(tmp_path, monkeypatch):

    reset_db_engine()

    monkeypatch.setenv(
        "DATABASE_URL",
        "sqlite:///" +
        (tmp_path / "ranking.db").as_posix()
    )

    get_settings.cache_clear()
    init_db()

    rng = random.Random(42)

    with get_db_session(write=True) as db:

        for rid in ["R1", "R2"]:

            db.add(ResearchJobRow(
                research_id=rid,
                input="Ranking equivalence"
            ))

        for i in range(5):

            db.add(SourceRow(
                source_id=f"S{i}",
                canonical_url=f"https://example.org/{i}"
            ))

        db.flush()

        for i in range(5):

            db.add(DocumentVersionRow(
                document_id=f"D{i}",
                source_id=f"S{i}",
                content_hash=f"document-{i}"
            ))

        db.flush()

        texts = [
            "Bringelly median house price 810000 AUD",
            "Bringelly historical residential sales",
            "Interest rate 4.75 percent",
            "Residential dwelling valuation",
            "Unrelated botanical information",
            "Population growth and housing demand",
            "Median house price 81000 AUD",
            "Property rental yield 5.2 percent",
            "Economic development infrastructure",
            "Median house price 810000 AUD"
        ]

        for i in range(600):

            rid = "R2" if i % 7 == 0 else "R1"

            content = rng.choice(texts)
            cid = f"C{i:05d}"
            sid = i % 5

            db.add(ContentChunkRow(
                chunk_id=cid,
                research_id=rid,
                document_id=f"D{sid}",
                source_id=f"S{sid}",
                chunk_index=i,
                content=content,
                content_hash=hashlib.sha256(
                    content.encode()
                ).hexdigest(),
                metadata_json={
                    "requirement_ids": (
                        ["IR-001"]
                        if i % 3 == 0 else []
                    )
                }
            ))

        db.flush()

        for i in range(600):

            if i % 3 != 0:
                continue

            db.add(ChunkEmbeddingRow(
                chunk_id=f"C{i:05d}",
                embedding=(
                    VECTOR if i % 2 == 0
                    else ORTHOGONAL
                ),
                embedding_model=(
                    get_settings().ollama_embed_model
                ),
                embedding_dimensions=768
            ))

    yield

    reset_db_engine()
    get_settings.cache_clear()


async def compare_modes(
    monkeypatch,
    query,
    gateway,
    rid="R1",
    k=5
):

    requirement = {
        "requirement_id": "IR-001",
        "description": query
    }

    monkeypatch.setenv(
        "AXIO_INDEXED_RETRIEVAL", "0"
    )

    original = await retrieve(
        rid, requirement, gateway, k=k
    )

    monkeypatch.setenv(
        "AXIO_INDEXED_RETRIEVAL", "1"
    )

    accelerated = await retrieve(
        rid, requirement, gateway, k=k
    )

    assert original == accelerated

    return accelerated


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [
    "Bringelly median house price",
    "810000 AUD",
    "81000 AUD",
    "Interest rate 4.75",
    "Residential dwelling valuation",
    "Housing demand population growth",
    "Unknown unrelated query",
    ""
])
async def test_lexical_equivalence(
    database, monkeypatch, query
):

    await compare_modes(
        monkeypatch,
        query,
        LexicalGateway()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [
    "Bringelly median house price",
    "810000 AUD",
    "Interest rate 4.75",
    "Residential dwelling valuation",
    "Unknown unrelated query",
    ""
])
async def test_semantic_equivalence(
    database, monkeypatch, query
):

    await compare_modes(
        monkeypatch,
        query,
        SemanticGateway()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("k", [
    0, 1, 2, 5, 10, 100
])
async def test_result_limit_equivalence(
    database, monkeypatch, k
):

    results = await compare_modes(
        monkeypatch,
        "Bringelly median house price",
        SemanticGateway(),
        k=k
    )

    assert len(results) <= k


@pytest.mark.asyncio
async def test_research_isolation_equivalence(
    database, monkeypatch
):

    first = await compare_modes(
        monkeypatch,
        "Median house price",
        SemanticGateway(),
        rid="R1"
    )

    second = await compare_modes(
        monkeypatch,
        "Median house price",
        SemanticGateway(),
        rid="R2"
    )

    assert first
    assert second

    assert not (
        {x["chunk_id"] for x in first}
        &
        {x["chunk_id"] for x in second}
    )


@pytest.mark.asyncio
async def test_nonexistent_research(
    database, monkeypatch
):

    result = await compare_modes(
        monkeypatch,
        "Median house price",
        SemanticGateway(),
        rid="NONEXISTENT"
    )

    assert result == []


@pytest.mark.asyncio
async def test_missing_trigger_fallback(
    database, monkeypatch
):

    with get_db_session(write=True) as db:

        db.execute(text("""
            DROP TRIGGER exact_tokens_insert
        """))

    result = await compare_modes(
        monkeypatch,
        "Bringelly median house price",
        SemanticGateway()
    )

    assert result


@pytest.mark.asyncio
async def test_missing_index_fallback(
    database, monkeypatch
):

    with get_db_session(write=True) as db:

        db.execute(text("""
            DROP TABLE chunk_exact_tokens
        """))

    result = await compare_modes(
        monkeypatch,
        "Bringelly median house price",
        SemanticGateway()
    )

    assert result


@pytest.mark.asyncio
async def test_invalid_signature_fallback(
    database, monkeypatch
):

    with get_db_session(write=True) as db:

        db.execute(text("""
            UPDATE exact_index_metadata
            SET value = 'invalid'
        """))

    result = await compare_modes(
        monkeypatch,
        "Bringelly median house price",
        SemanticGateway()
    )

    assert result
