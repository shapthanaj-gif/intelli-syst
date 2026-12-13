import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.models import (
    Base,
    SourceRow,
    DocumentVersionRow,
    ContentChunkRow,
    ChunkEmbeddingRow
)

from app.config.settings import get_settings

from app.semantic_discovery import (
    discover_semantic_candidates
)


VECTOR = [1.0] + [0.0] * 767

ORTHOGONAL = [0.0, 1.0] + [0.0] * 766


@pytest.fixture
def database():

    engine = create_engine("sqlite:///:memory:")

    Base.metadata.create_all(engine)

    with Session(engine) as db:

        db.add(SourceRow(
            source_id="S1",
            canonical_url="https://example.org"
        ))

        db.flush()

        db.add(DocumentVersionRow(
            document_id="D1",
            source_id="S1",
            content_hash="document-hash"
        ))

        db.flush()

        yield db

    engine.dispose()


def add_chunk(
    db,
    cid,
    rid="R1",
    vector=None,
    model=None,
    dimensions=768
):

    db.add(ContentChunkRow(
        chunk_id=cid,
        document_id="D1",
        research_id=rid,
        source_id="S1",
        chunk_index=0,
        content="Independent semantic content",
        content_hash=cid
    ))

    db.flush()

    if vector is not None:

        db.add(ChunkEmbeddingRow(
            chunk_id=cid,
            embedding=vector,
            embedding_model=(
                model or get_settings().ollama_embed_model
            ),
            embedding_dimensions=dimensions
        ))

        db.flush()


def test_semantic_match(database):

    add_chunk(database, "C1", vector=VECTOR)

    result = discover_semantic_candidates(
        database, "R1", VECTOR
    )

    assert result == {"C1": 1.0}


def test_unrelated_vector(database):

    add_chunk(database, "C1", vector=ORTHOGONAL)

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_research_isolation(database):

    add_chunk(database, "C1", "R1", VECTOR)
    add_chunk(database, "C2", "R2", VECTOR)

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {"C1": 1.0}


def test_model_isolation(database):

    add_chunk(
        database, "C1",
        vector=VECTOR,
        model="different-model"
    )

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_invalid_dimensions(database):

    add_chunk(
        database, "C1",
        vector=[1.0, 0.0],
        dimensions=2
    )

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_invalid_query_vector(database):

    assert discover_semantic_candidates(
        database, "R1", [0.0] * 768
    ) == {}


def test_missing_embedding(database):

    add_chunk(database, "C1")

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_zero_embedding(database):

    add_chunk(
        database, "C1",
        vector=[0.0] * 768
    )

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_no_candidate_limit(database):

    for i in range(250):

        add_chunk(
            database,
            f"C{i:04d}",
            vector=VECTOR
        )

    result = discover_semantic_candidates(
        database, "R1", VECTOR,
        batch_size=50
    )

    assert len(result) == 250


def test_empty_research(database):

    assert discover_semantic_candidates(
        database, "NONEXISTENT", VECTOR
    ) == {}
