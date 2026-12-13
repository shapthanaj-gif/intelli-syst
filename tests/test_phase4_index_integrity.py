import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.exact_token_index import (
    initialize_exact_index,
    exact_candidate_ids,
    audit_exact_index,
    rebuild_index
)


@pytest.fixture
def engine():

    engine = create_engine("sqlite:///:memory:")

    with engine.begin() as db:

        db.execute(text("""
            CREATE TABLE content_chunks (
                chunk_id TEXT PRIMARY KEY,
                research_id TEXT NOT NULL,
                content TEXT NOT NULL
            )
        """))

        db.execute(text("""
            INSERT INTO content_chunks
            VALUES ('C1', 'R1', 'Median price 810000')
        """))

    initialize_exact_index(engine)

    yield engine

    engine.dispose()


def test_clean_index(engine):

    with Session(engine) as db:
        assert audit_exact_index(db)["valid"]


def test_missing_token_detection(engine):

    with Session(engine) as db:

        db.execute(text("""
            DELETE FROM chunk_exact_tokens
            WHERE token = '810000'
        """))

        result = audit_exact_index(db)

        assert not result["valid"]
        assert result["missing_tokens"] == 1


def test_unexpected_token_detection(engine):

    with Session(engine) as db:

        db.execute(text("""
            INSERT INTO chunk_exact_tokens
            VALUES ('R1', 'incorrect', 'C1')
        """))

        result = audit_exact_index(db)

        assert not result["valid"]
        assert result["unexpected_tokens"] == 1


def test_corruption_recovery(engine):

    with Session(engine) as db:

        db.execute(text("""
            DELETE FROM chunk_exact_tokens
        """))

        assert not audit_exact_index(db)["valid"]

        rebuild_index(db)

        assert audit_exact_index(db)["valid"]

        assert exact_candidate_ids(
            db, "R1", {"810000"}
        ) == {"C1"}


def test_tokenizer_version_rebuild(engine):

    with engine.begin() as db:

        db.execute(text("""
            UPDATE exact_index_metadata
            SET value = 'obsolete'
        """))

        db.execute(text("""
            DELETE FROM chunk_exact_tokens
        """))

    initialize_exact_index(engine)

    with Session(engine) as db:
        assert audit_exact_index(db)["valid"]


@pytest.mark.parametrize("trigger", [
    "exact_tokens_insert",
    "exact_tokens_delete",
    "exact_tokens_update"
])
def test_missing_trigger_recovery(engine, trigger):

    with engine.begin() as db:

        db.execute(text(
            "DROP TRIGGER " + trigger
        ))

    with Session(engine) as db:

        assert exact_candidate_ids(
            db, "R1", {"810000"}
        ) is None

    initialize_exact_index(engine)

    with Session(engine) as db:

        assert audit_exact_index(db)["valid"]


def test_insert_or_replace(engine):

    with Session(engine) as db:

        db.execute(text("""
            INSERT OR REPLACE INTO content_chunks
            VALUES ('C1', 'R2', 'Median price 950000')
        """))

        assert exact_candidate_ids(
            db, "R1", {"810000"}
        ) == set()

        assert exact_candidate_ids(
            db, "R2", {"950000"}
        ) == {"C1"}

        assert audit_exact_index(db)["valid"]


def test_rebuild_rollback(engine):

    with Session(engine) as db:

        db.execute(text("""
            DELETE FROM chunk_exact_tokens
        """))

        rebuild_index(db)

        db.rollback()

        assert audit_exact_index(db)["valid"]
