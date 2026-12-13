import pytest

from sqlalchemy import text

from app.database.session import (
    get_engine,
    init_db
)

from app.exact_token_index import (
    exact_candidate_ids
)

from app.phase2_search import tokens

from sqlalchemy.orm import Session


@pytest.fixture
def database(tmp_path):

    url = "sqlite:///" + (
        tmp_path / "exact_index.db"
    ).as_posix()

    init_db(url)

    engine = get_engine(url)

    with engine.begin() as db:

        db.execute(text("""
            INSERT INTO sources (
                source_id, canonical_url,
                source_type, first_seen_at, created_at
            )
            VALUES (
                'S1', 'https://example.org',
                'other', CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP
            )
        """))

        db.execute(text("""
            INSERT INTO document_versions (
                document_id, source_id,
                version_number, content_hash,
                content_type, extracted_at,
                extraction_status, extraction_method,
                full_text, freshness_policy,
                freshness_status, last_verified_at,
                is_public
            )
            VALUES (
                'D1', 'S1', 1, 'HASH',
                'webpage', CURRENT_TIMESTAMP,
                'success', 'fixture',
                '', 'periodic', 'fresh',
                CURRENT_TIMESTAMP, 0
            )
        """))

    yield url, engine

    engine.dispose()


def insert_chunk(db, cid="C1", rid="R1",
                 content="Median price 810000 AUD"):

    db.execute(text("""
        INSERT INTO content_chunks (
            chunk_id, document_id,
            document_version, research_id,
            source_id, chunk_index,
            content, token_count,
            content_hash, created_at
        )
        VALUES (
            :cid, 'D1', 1, :rid,
            'S1', 0, :content, 4,
            :cid, CURRENT_TIMESTAMP
        )
    """), {
        "cid": cid,
        "rid": rid,
        "content": content
    })


def test_automatic_index_creation(database):

    url, engine = database

    with Session(engine) as db:

        assert exact_candidate_ids(
            db, "R1", tokens("price")
        ) == set()


def test_new_connection_registration(database):

    url, engine = database

    with engine.connect() as first:
        with engine.connect() as second:

            for conn in (first, second):

                result = conn.execute(text(
                    "SELECT axio_tokens('Median price')"
                )).scalar()

                assert "median" in result


def test_transactional_insert(database):

    url, engine = database

    with Session(engine) as db:

        insert_chunk(db)

        assert exact_candidate_ids(
            db, "R1", tokens("810000")
        ) == {"C1"}

        db.commit()


def test_transaction_rollback(database):

    url, engine = database

    with Session(engine) as db:

        insert_chunk(db)

        db.rollback()

        assert exact_candidate_ids(
            db, "R1", tokens("810000")
        ) == set()


def test_database_reopening(database):

    url, engine = database

    with Session(engine) as db:

        insert_chunk(db)
        db.commit()

    engine.dispose()

    reopened = get_engine(url)

    try:

        with Session(reopened) as db:

            assert exact_candidate_ids(
                db, "R1", tokens("810000")
            ) == {"C1"}

            insert_chunk(db, cid="C2")

            assert exact_candidate_ids(
                db, "R1", tokens("810000")
            ) == {"C1", "C2"}

            db.commit()

    finally:
        reopened.dispose()


def test_repeated_initialization(database):

    url, engine = database

    with Session(engine) as db:
        insert_chunk(db)
        db.commit()

    init_db(url)

    with Session(engine) as db:

        assert exact_candidate_ids(
            db, "R1", tokens("810000")
        ) == {"C1"}


def test_research_isolation(database):

    url, engine = database

    with Session(engine) as db:

        insert_chunk(db, "C1", "R1")
        insert_chunk(db, "C2", "R2")

        assert exact_candidate_ids(
            db, "R1", tokens("810000")
        ) == {"C1"}

        assert exact_candidate_ids(
            db, "R2", tokens("810000")
        ) == {"C2"}
