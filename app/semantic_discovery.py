
from app.config.settings import get_settings
from app.phase4_knowledge import valid_vector
from app.embedding_selection import select_valid_embeddings
from app.vectorized_similarity import filter_semantic_batch


def discover_semantic_candidates(
    db,
    research_id,
    vector,
    threshold=0.35,
    batch_size=200
):
    if not valid_vector(vector):
        return {}

    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    model = get_settings().ollama_embed_model

    candidates = {}
    batch = []

    for chunk_id, embedding in select_valid_embeddings(
        db,
        research_id,
        model,
        batch_size=batch_size
    ):
        batch.append((chunk_id, embedding))

        if len(batch) >= batch_size:
            candidates.update(
                filter_semantic_batch(
                    vector, batch, threshold
                )
            )
            batch.clear()

    if batch:
        candidates.update(
            filter_semantic_batch(
                vector, batch, threshold
            )
        )

    return candidates
