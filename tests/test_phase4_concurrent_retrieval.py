import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from sqlalchemy import select

from app.database.session import (
    init_db,
    get_db_session,
    reset_db_engine
)

from app.database.models import (
    ResearchJobRow,
    SourceRow,
    DocumentVersionRow,
    ContentChunkRow
)

from app.config.settings import get_settings
from app.phase4_knowledge import retrieve
from app.exact_token_index import audit_exact_index


class Gateway:

    async def embed(self, texts):
        return []


@pytest.fixture
def database(tmp_path, monkeypatch):

    reset_db_engine()

    monkeypatch.setenv(
        "DATABASE_URL",
        "sqlite:///" +
        (tmp_path / "concurrent.db").as_posix()
    )

    monkeypatch.setenv(
        "AXIO_INDEXED_RETRIEVAL", "1"
    )

    get_settings.cache_clear()
    init_db()

    with get_db_session(write=True) as db:

        for i in range(20):

            db.add(ResearchJobRow(
                research_id=f"R{i}",
                input="Concurrent research"
            ))

            db.add(SourceRow(
                source_id=f"S{i}",
                canonical_url=f"https://example.org/{i}"
            ))

        db.flush()

        for i in range(20):

            db.add(DocumentVersionRow(
                document_id=f"D{i}",
                source_id=f"S{i}",
                research_id=f"R{i}",
                content_hash=f"document-{i}"
            ))

        db.flush()

        for i in range(20):

            add_chunk(
                db, i, f"BASE-{i}",
                f"Bringelly median price {810000+i}"
            )

    yield

    reset_db_engine()
    get_settings.cache_clear()


def add_chunk(db, i, cid, content):

    db.add(ContentChunkRow(
        chunk_id=cid,
        research_id=f"R{i}",
        source_id=f"S{i}",
        document_id=f"D{i}",
        chunk_index=0,
        content=content,
        content_hash=hashlib.sha256(
            content.encode()
        ).hexdigest()
    ))


def search(i, query):

    return asyncio.run(retrieve(
        f"R{i}",
        {
            "requirement_id": "IR-001",
            "description": query
        },
        Gateway(),
        k=10
    ))


@pytest.mark.parametrize("workers", [
    2, 5, 10, 20
])
def test_parallel_readers(database, workers):

    barrier = Barrier(workers, timeout=60)

    def worker(i):

        barrier.wait()

        results = search(
            i, "Bringelly median price"
        )

        assert results

        assert {
            row["chunk_id"] for row in results
        } == {f"BASE-{i}"}

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        list(executor.map(
            worker, range(workers)
        ))


@pytest.mark.parametrize("workers", [
    2, 5, 10, 20
])
def test_parallel_read_write(database, workers):

    barrier = Barrier(workers, timeout=60)

    def worker(i):

        barrier.wait()

        if i % 2 == 0:

            with get_db_session(write=True) as db:

                add_chunk(
                    db, i, f"NEW-{i}",
                    f"Updated valuation {950000+i}"
                )

            results = search(
                i, "Updated valuation"
            )

            assert {
                row["chunk_id"] for row in results
            } == {f"NEW-{i}"}

        else:

            results = search(
                i, "Bringelly median price"
            )

            assert {
                row["chunk_id"] for row in results
            } == {f"BASE-{i}"}

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        list(executor.map(
            worker, range(workers)
        ))

    with get_db_session() as db:

        assert audit_exact_index(db)["valid"]


def test_uncommitted_write_invisible(database):

    with get_db_session(write=True) as db:

        add_chunk(
            db, 0, "UNCOMMITTED",
            "Uncommitted valuation 999999"
        )

        db.flush()

        with ThreadPoolExecutor(
            max_workers=1
        ) as executor:

            results = executor.submit(
                search, 0, "999999"
            ).result(timeout=30)

        assert results == []

    results = search(0, "999999")

    assert {
        row["chunk_id"] for row in results
    } == {"UNCOMMITTED"}


def test_rollback_invisible(database):

    with pytest.raises(RuntimeError):

        with get_db_session(write=True) as db:

            add_chunk(
                db, 0, "ROLLBACK",
                "Rollback valuation 777777"
            )

            db.flush()

            raise RuntimeError("Rollback test")

    assert search(0, "777777") == []

    with get_db_session() as db:

        assert audit_exact_index(db)["valid"]


def test_read_snapshot_consistency(database):

    from sqlalchemy import text

    from app.exact_token_index import (
        exact_candidate_ids
    )

    def writer():

        with get_db_session(write=True) as db:

            chunk = db.get(
                ContentChunkRow, "BASE-0"
            )

            chunk.content = "Updated price 999999"

            chunk.content_hash = hashlib.sha256(
                chunk.content.encode()
            ).hexdigest()

    with get_db_session() as reader:

        reader.execute(text("BEGIN"))

        before = exact_candidate_ids(
            reader, "R0", {"810000"}
        )

        assert before == {"BASE-0"}

        with ThreadPoolExecutor(
            max_workers=1
        ) as executor:

            executor.submit(writer).result(
                timeout=30
            )

        after = exact_candidate_ids(
            reader, "R0", {"810000"}
        )

        assert after == before

        content = reader.scalar(
            select(ContentChunkRow.content).where(
                ContentChunkRow.chunk_id == "BASE-0"
            )
        )

        assert "810000" in content

    assert search(0, "810000") == []

    assert {
        row["chunk_id"]
        for row in search(0, "999999")
    } == {"BASE-0"}
