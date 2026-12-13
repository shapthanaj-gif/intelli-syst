import math
import os
import logging

from app.phase4_knowledge import cosine_validated

logger = logging.getLogger(__name__)

try:
    import numpy as np
except ImportError:
    np = None


def exact_filter(query, batch, threshold):
    for chunk_id, embedding in batch:
        score = cosine_validated(query, embedding)

        if score >= threshold:
            yield chunk_id, score


def filter_semantic_batch(
    query,
    batch,
    threshold=0.35,
    tolerance=1e-8
):
    """Vectorized screening of previously validated vectors."""

    if not batch:
        return {}

    if os.getenv("AXIO_APPROXIMATE_SCREENING", "0") != "1" or np is None:
        return dict(exact_filter(query, batch, threshold))

    try:
        q = np.asarray(query, dtype=np.float64)

        matrix = np.asarray(
            [embedding for _, embedding in batch],
            dtype=np.float64
        )

        if (
            q.shape != (768,)
            or matrix.shape != (len(batch), 768)
            or not np.isfinite(q).all()
            or not np.isfinite(matrix).all()
        ):
            return dict(exact_filter(query, batch, threshold))

        # Scaling avoids overflow and underflow
        # during normalization.
        q_scale = np.max(np.abs(q))
        scales = np.max(np.abs(matrix), axis=1)

        if q_scale == 0 or np.any(scales == 0):
            return dict(exact_filter(query, batch, threshold))

        with np.errstate(
            over="raise",
            invalid="raise",
            divide="raise",
            under="ignore"
        ):
            q = q / q_scale
            matrix = matrix / scales[:, None]

            q_norm = np.linalg.norm(q)
            norms = np.linalg.norm(matrix, axis=1)

            q = q / q_norm
            matrix = matrix / norms[:, None]

            scores = np.einsum("ij,j->i", matrix, q)

        if not np.isfinite(scores).all():
            return dict(exact_filter(query, batch, threshold))

        candidates = {}

        for index in np.flatnonzero(
            scores >= threshold - tolerance
        ):
            chunk_id, embedding = batch[int(index)]

            score = cosine_validated(query, embedding)

            if score >= threshold:
                candidates[chunk_id] = score

        return candidates

    except (TypeError, ValueError, ArithmeticError) as exc:
        logger.warning(
            "Vectorized screening fallback: %s",
            type(exc).__name__
        )

        return dict(exact_filter(query, batch, threshold))
