
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.fts_index import initialize_fts, search_fts


@pytest.fixture
def fts_db():

    engine = create_engine("sqlite:///:memory:")

    with engine.begin() as db:
        db.execute(text("""
            CREATE TABLE content_chunks (
                chunk_id TEXT PRIMARY KEY,
                research_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                content TEXT NOT NULL
            )
        """))

        db.execute(text("""
            INSERT INTO content_chunks VALUES
            ('A', 'R1', 'S1', 'D1',
             'Bringelly median price 810000 AUD')
        """))

    assert initialize_fts(engine)

    with Session(engine) as db:
        yield db

    engine.dispose()


def insert_chunk(db, cid, rid, content):

    db.execute(text("""
        INSERT INTO content_chunks VALUES
        (:cid, :rid, 'S2', 'D2', :content)
    """), {
        "cid": cid,
        "rid": rid,
        "content": content
    })

    db.commit()


def test_fts_existing_content_backfill(fts_db):

    results = search_fts(fts_db, "R1", "810000")

    assert len(results) == 1
    assert results[0]["chunk_id"] == "A"


def test_fts_insert_sync(fts_db):

    insert_chunk(
        fts_db, "B", "R1",
        "Historical property prices 745900"
    )

    results = search_fts(fts_db, "R1", "745900")

    assert results[0]["chunk_id"] == "B"


def test_fts_update_sync(fts_db):

    fts_db.execute(text("""
        UPDATE content_chunks
        SET content = 'Updated price 920000'
        WHERE chunk_id = 'A'
    """))

    fts_db.commit()

    assert search_fts(fts_db, "R1", "810000") == []

    assert search_fts(
        fts_db, "R1", "920000"
    )[0]["chunk_id"] == "A"


def test_fts_delete_sync(fts_db):

    fts_db.execute(text("""
        DELETE FROM content_chunks
        WHERE chunk_id = 'A'
    """))

    fts_db.commit()

    assert search_fts(fts_db, "R1", "810000") == []


def test_fts_research_isolation(fts_db):

    insert_chunk(
        fts_db, "B", "R2",
        "Bringelly median price 810000 AUD"
    )

    assert [
        r["chunk_id"]
        for r in search_fts(fts_db, "R1", "810000")
    ] == ["A"]

    assert [
        r["chunk_id"]
        for r in search_fts(fts_db, "R2", "810000")
    ] == ["B"]


def test_fts_numeric_token_matching(fts_db):

    insert_chunk(
        fts_db, "B", "R1",
        "Median price 81000 AUD"
    )

    assert [
        r["chunk_id"]
        for r in search_fts(fts_db, "R1", "810000")
    ] == ["A"]


def test_fts_special_query_safety(fts_db):

    for query in (
        '"',
        '*',
        '---',
        '()',
        '810000 OR "',
        '810000 NOT (price'
    ):
        assert isinstance(
            search_fts(fts_db, "R1", query),
            list
        )


def test_fts_repeated_initialization(fts_db):

    engine = fts_db.bind

    fts_db.commit()

    assert initialize_fts(engine)
    assert initialize_fts(engine)

    results = search_fts(fts_db, "R1", "810000")

    assert len(results) == 1


def test_fts_empty_query(fts_db):

    assert search_fts(fts_db, "R1", "") == []
    assert search_fts(fts_db, "R1", "   ") == []


def test_fts_transaction_rollback(fts_db):

    fts_db.execute(text("""
        UPDATE content_chunks
        SET content = 'Changed value 999999'
        WHERE chunk_id = 'A'
    """))

    fts_db.rollback()

    assert search_fts(fts_db, "R1", "999999") == []

    assert search_fts(
        fts_db, "R1", "810000"
    )[0]["chunk_id"] == "A"
