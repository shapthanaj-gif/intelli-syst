from datetime import datetime, timedelta, timezone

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

from app.embedding_selection import (
    select_valid_embeddings
)

from app.semantic_discovery import (
    discover_semantic_candidates
)


VECTOR = [1.0] + [0.0] * 767
ORTHOGONAL = [0.0, 1.0] + [0.0] * 766
INVALID = [0.0] * 768

NOW = datetime.now(timezone.utc)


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
            content_hash="document"
        ))

        db.flush()

        for cid, rid in [
            ("C1", "R1"),
            ("C2", "R1"),
            ("C3", "R2")
        ]:

            db.add(ContentChunkRow(
                chunk_id=cid,
                document_id="D1",
                research_id=rid,
                source_id="S1",
                chunk_index=0,
                content="Research evidence",
                content_hash=cid
            ))

        db.flush()

        yield db

    engine.dispose()


def add_embedding(
    db,
    eid,
    vector,
    age=0,
    cid="C1",
    model=None
):

    db.add(ChunkEmbeddingRow(
        embedding_id=eid,
        chunk_id=cid,
        embedding=vector,
        embedding_model=(
            model or get_settings().ollama_embed_model
        ),
        embedding_dimensions=768,
        created_at=NOW - timedelta(seconds=age)
    ))

    db.flush()


def selected(db, rid="R1", ids=None):

    return dict(select_valid_embeddings(
        db,
        rid,
        get_settings().ollama_embed_model,
        chunk_ids=ids
    ))


def test_newest_embedding_selected(database):

    add_embedding(database, "E1", VECTOR, age=10)
    add_embedding(database, "E2", ORTHOGONAL)

    assert selected(database)["C1"] == ORTHOGONAL


def test_invalid_newest_embedding(database):

    add_embedding(database, "E1", VECTOR, age=10)
    add_embedding(database, "E2", INVALID)

    assert selected(database)["C1"] == VECTOR


def test_timestamp_tie_breaker(database):

    add_embedding(database, "E1", VECTOR)
    add_embedding(database, "E2", ORTHOGONAL)

    assert selected(database)["C1"] == ORTHOGONAL


def test_all_invalid_embeddings(database):

    add_embedding(database, "E1", INVALID)
    add_embedding(database, "E2", INVALID)

    assert selected(database) == {}


def test_model_isolation(database):

    add_embedding(database, "E1", VECTOR, age=10)

    add_embedding(
        database, "E2", ORTHOGONAL,
        model="different-model"
    )

    assert selected(database)["C1"] == VECTOR


def test_research_isolation(database):

    add_embedding(database, "E1", VECTOR)
    add_embedding(database, "E2", VECTOR, cid="C3")

    assert set(selected(database)) == {"C1"}


def test_chunk_filter(database):

    add_embedding(database, "E1", VECTOR)
    add_embedding(database, "E2", VECTOR, cid="C2")

    assert set(selected(
        database, ids=["C2"]
    )) == {"C2"}


def test_empty_chunk_filter(database):

    add_embedding(database, "E1", VECTOR)

    assert selected(database, ids=[]) == {}


def test_semantic_duplicate_rejection(database):

    add_embedding(database, "E1", VECTOR, age=10)
    add_embedding(database, "E2", ORTHOGONAL)

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {}


def test_semantic_invalid_duplicate(database):

    add_embedding(database, "E1", VECTOR, age=10)
    add_embedding(database, "E2", INVALID)

    assert discover_semantic_candidates(
        database, "R1", VECTOR
    ) == {"C1": 1.0}
