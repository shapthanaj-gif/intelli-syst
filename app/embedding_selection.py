from sqlalchemy import select

from app.database.models import (
    ChunkEmbeddingRow,
    ContentChunkRow
)


def select_valid_embeddings(
    db,
    research_id,
    model,
    chunk_ids=None,
    batch_size=200
):

    from app.phase4_knowledge import valid_vector

    if chunk_ids is not None and not chunk_ids:
        return

    statement = (
        select(
            ChunkEmbeddingRow.chunk_id,
            ChunkEmbeddingRow.embedding
        )
        .join(
            ContentChunkRow,
            ContentChunkRow.chunk_id
            == ChunkEmbeddingRow.chunk_id
        )
        .where(
            ContentChunkRow.research_id == research_id,
            ChunkEmbeddingRow.embedding_model == model,
            ChunkEmbeddingRow.embedding_dimensions == 768
        )
    )

    if chunk_ids is not None:
        statement = statement.where(
            ChunkEmbeddingRow.chunk_id.in_(chunk_ids)
        )

    statement = statement.order_by(
        ChunkEmbeddingRow.chunk_id,
        ChunkEmbeddingRow.created_at.desc(),
        ChunkEmbeddingRow.embedding_id.desc()
    ).execution_options(
        yield_per=batch_size
    )

    previous = None
    selected = False

    for chunk_id, embedding in db.execute(statement):

        if chunk_id != previous:
            previous = chunk_id
            selected = False

        if selected:
            continue

        if valid_vector(embedding):
            selected = True
            yield chunk_id, embedding
