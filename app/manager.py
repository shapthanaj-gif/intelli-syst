from urllib.parse import urlparse
from typing import Dict, Set

from app.schemas import AcquisitionBatch, AcquisitionTask, Phase2Handoff

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def is_valid_url(url: str) -> bool:
    try:
        p = urlparse((url or "").strip())
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def create_batch(handoff: Phase2Handoff, already_acquired: Set[str] = None, batch_number: int = 1) -> AcquisitionBatch:
    already_acquired = already_acquired or set()
    rejected = []
    eligible = []
    seen_ids = set()

    for src in handoff.sources:
        if not src.source_id or src.source_id in seen_ids:
            rejected.append({"source_id": src.source_id, "reason": "duplicate_or_missing_source_id"})
            continue
        seen_ids.add(src.source_id)

        if not is_valid_url(src.url):
            rejected.append({"source_id": src.source_id, "reason": "invalid_url", "url": src.url})
            continue
        if src.source_id in already_acquired:
            rejected.append({"source_id": src.source_id, "reason": "already_acquired"})
            continue
        eligible.append(src)

    # high priority first, original order kept inside each band
    eligible.sort(key=lambda s: PRIORITY_ORDER.get(s.priority, 1))

    tasks = [
        AcquisitionTask(acquisition_task_id=f"ACQ-{i:03d}", source_id=s.source_id, status="queued")
        for i, s in enumerate(eligible, start=1)
    ]
    return AcquisitionBatch(
        research_id=handoff.research_id,
        acquisition_batch_id=f"ACQ-BATCH-{batch_number:03d}",
        total_sources=len(handoff.sources),
        tasks=tasks,
        rejected=rejected,
    )