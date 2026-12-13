
"""Combined research-scoped candidate discovery."""

import asyncio
import logging
import re

from app.phase4_knowledge import retrieve
from app.structured_index import retrieve_structured
from app.database.session import get_db_session
from app.fts_index import search_fts

logger = logging.getLogger(__name__)


def numeric_tokens(text):

    return set(re.findall(
        r"(?<![\w.])[+-]?\d+(?:\.\d+)?(?![\w.])",
        text
    ))


def discover_fts(research_id, query, k=100):

    with get_db_session() as db:

        return search_fts(
            db,
            research_id,
            query,
            k=k
        )


async def discover_candidates(
    research_id,
    requirement,
    gateway,
    text_k=5,
    structured_k=10,
    fts_k=100
):

    query = " ".join(
        dict.fromkeys(
            (
                requirement.get("search_context", "")
                + " "
                + requirement["description"]
            ).split()
        )
    )

    text_candidates = await retrieve(
        research_id,
        requirement,
        gateway,
        k=text_k
    )

    structured_candidates = await asyncio.to_thread(
        retrieve_structured,
        research_id,
        query,
        k=structured_k
    )

    fts_status = "completed"

    try:

        fts_candidates = await asyncio.to_thread(
            discover_fts,
            research_id,
            query,
            k=fts_k
        )

    except Exception as exc:

        logger.warning(
            "FTS discovery failed: %s",
            type(exc).__name__
        )

        fts_candidates = []
        fts_status = "fallback"

    text_ids = {
        item["chunk_id"]
        for item in text_candidates
    }

    fts_ids = {
        item["chunk_id"]
        for item in fts_candidates
    }

    requested_numbers = numeric_tokens(query)

    for item in text_candidates:

        available_numbers = numeric_tokens(
            item.get("text", "")
        )

        item["numeric_diagnostics"] = {
            "requested": sorted(requested_numbers),
            "matched": sorted(
                requested_numbers & available_numbers
            ),
            "missing": sorted(
                requested_numbers - available_numbers
            )
        }

    return {
        "research_id": research_id,
        "requirement_id": requirement["requirement_id"],
        "text_candidates": text_candidates,
        "structured_candidates": structured_candidates,
        "fts_candidates": fts_candidates,
        "summary": {
            "text_count": len(text_candidates),
            "structured_count": len(structured_candidates),
            "structured_evidence_eligible": False,
            "fts_count": len(fts_candidates),
            "fts_status": fts_status,
            "fts_overlap_count": len(text_ids & fts_ids),
            "fts_only_count": len(fts_ids - text_ids),
            "text_only_count": len(text_ids - fts_ids),
            "fts_evidence_eligible": False,
            "retrieval_mode": "coverage_preserving"
        }
    }
