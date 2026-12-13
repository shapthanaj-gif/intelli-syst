import hashlib
import time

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
    ContentChunkRow
)

from app.config.settings import get_settings

from app.phase4_knowledge import (
    retrieve,
    iter_chunk_batches
)

from app.exact_token_index import (
    exact_candidate_ids,
    audit_exact_index
)


class Gateway:

    async def embed(self, texts):
        return []


@pytest.fixture
def database(tmp_path, monkeypatch):

    reset_db_engine()

    monkeypatch.setenv(
        "DATABASE_URL",
        "sqlite:///" +
        (tmp_path / "large_candidates.db").as_posix()
    )

    get_settings.cache_clear()
    init_db()

    with get_db_session(write=True) as db:

        db.add(ResearchJobRow(
            research_id="R1",
            input="Large candidate validation"
        ))

        db.add(SourceRow(
            source_id="S1",
            canonical_url="https://example.org"
        ))

        db.flush()

        db.add(DocumentVersionRow(
            document_id="D1",
            research_id="R1",
            source_id="S1",
            content_hash="document"
        ))

    yield

    reset_db_engine()
    get_settings.cache_clear()


def insert_chunks(count):

    with get_db_session(write=True) as db:

        for offset in range(0, count, 1000):

            records = []

            for i in range(
                offset,
                min(offset + 1000, count)
            ):

                cid = f"C{i:08d}"

                if i == count - 1:

                    content = (
                        "Bringelly residential median "
                        "house price 810000 AUD "
                        "verifiedtarget"
                    )

                else:

                    content = (
                        f"Residential property "
                        f"market observation {i}"
                    )

                records.append({
                    "chunk_id": cid,
                    "research_id": "R1",
                    "document_id": "D1",
                    "source_id": "S1",
                    "chunk_index": i,
                    "content": content,
                    "content_hash": hashlib.sha256(
                        content.encode()
                    ).hexdigest()
                })

            db.bulk_insert_mappings(
                ContentChunkRow,
                records
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [
    1000,
    5000,
    10000,
    25000,
    50000,
    100000
])
async def test_large_matching_candidate_set(
    database,
    monkeypatch,
    count
):

    insert_chunks(count)

    with get_db_session() as db:

        candidates = exact_candidate_ids(
            db,
            "R1",
            {"residential"}
        )

        assert candidates is not None
        assert len(candidates) == count

        retrieved_ids = set()

        for batch in iter_chunk_batches(
            db,
            "R1",
            candidate_ids=candidates,
            batch_size=200
        ):

            assert len(batch) <= 200

            for chunk in batch:

                assert chunk.chunk_id not in retrieved_ids

                retrieved_ids.add(chunk.chunk_id)

        assert retrieved_ids == candidates

        assert audit_exact_index(db)["valid"]

    requirement = {
        "requirement_id": "IR-001",
        "description": (
            "Residential Bringelly median "
            "house price 810000 AUD verifiedtarget"
        )
    }

    monkeypatch.setenv(
        "AXIO_INDEXED_RETRIEVAL", "0"
    )

    start = time.perf_counter()

    original = await retrieve(
        "R1",
        requirement,
        Gateway(),
        k=5
    )

    original_ms = (
        time.perf_counter() - start
    ) * 1000

    monkeypatch.setenv(
        "AXIO_INDEXED_RETRIEVAL", "1"
    )

    start = time.perf_counter()

    accelerated = await retrieve(
        "R1",
        requirement,
        Gateway(),
        k=5
    )

    accelerated_ms = (
        time.perf_counter() - start
    ) * 1000

    assert original == accelerated

    assert accelerated

    target = f"C{count-1:08d}"

    assert accelerated[0]["chunk_id"] == target

    print(
        f"\nCandidates: {count:,}"
        f" | Original: {original_ms:.2f} ms"
        f" | Indexed: {accelerated_ms:.2f} ms"
        f" | Ranking identical: True"
    )
