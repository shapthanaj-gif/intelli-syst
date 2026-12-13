
import asyncio
import hashlib
import os
import uuid
import logging
from pathlib import Path

from app.acquire import acquire_with_fallback, acquisition_browser
from app.fetcher import acquisition_clients
from app.content import build_output
from app.manager import create_batch
from app.orchestrator import Orchestrator
from app.schemas import Phase2Handoff, Phase3Output
from app.storage import save_phase3
from app.config.settings import get_settings

logger = logging.getLogger(__name__)


def preserve_originals(handoff, output, results):
    """
    Preserve original and rendered webpage content.

    Uses shorter Windows-compatible file paths,
    atomic writes, and directory creation.
    """

    # Shorter research directory name
    root = (
        Path(get_settings().object_store_dir).resolve()
        / hashlib.sha256(
            handoff.research_id.encode("utf-8")
        ).hexdigest()[:24]
    )

    root.mkdir(parents=True, exist_ok=True)

    def put(body):
        if isinstance(body, str):
            body = body.encode("utf-8")

        # Keep the full content hash for integrity.
        h = hashlib.sha256(body).hexdigest()

        path = root / f"{h}.bin"

        for attempt in range(2):
            tmp = None

            try:
                root.mkdir(parents=True, exist_ok=True)

                if not path.exists():
                    # Short temporary filename
                    tmp = root / (
                        f"{h}.{uuid.uuid4().hex[:16]}.tmp"
                    )

                    tmp.write_bytes(body)

                    # Atomic replacement
                    os.replace(tmp, path)

                return str(path), h

            except FileNotFoundError:
                logger.warning(
                    "Storage path unavailable, attempt %s/2: %s",
                    attempt + 1,
                    root,
                )

                if attempt == 1:
                    raise

            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

    for doc in output.documents:
        result = results.get(doc.source_id, {})
        raw = result.get("raw")

        if raw and raw.body:
            original_path, original_hash = put(raw.body)

            doc.extraction_metadata.original_path = original_path
            doc.extraction_metadata.original_hash = original_hash

        rendered_html = result.get("rendered_html")

        if rendered_html:
            rendered_path, _ = put(rendered_html)

            doc.extraction_metadata.rendered_path = rendered_path

    logger.info(
        "Original content preservation completed for %s",
        handoff.research_id,
    )


async def run_phase3(
    handoff: Phase2Handoff,
    save: bool = True,
    max_workers: int = 5,
    per_domain: int = 2,
) -> Phase3Output:

    batch = create_batch(handoff)

    orch = Orchestrator(
        max_workers=max_workers,
        per_domain=per_domain,
        task_timeout=45,
    )

    async with acquisition_clients(), acquisition_browser():
        results = await orch.run(batch, handoff, acquire_with_fallback)

        from app.resource_planner import plan_secondary_sources

        children = plan_secondary_sources(
            handoff,
            results,
            per_parent=5,
            total_limit=20,
        )

        if children:
            child_collection = handoff.source_collection.model_copy(
                update={
                    "sources": children,
                    "total_selected_sources": len(children),
                }
            )

            child_handoff = handoff.model_copy(
                update={"source_collection": child_collection}
            )

            child_batch = create_batch(child_handoff)

            for index, task in enumerate(child_batch.tasks, 1):
                task.acquisition_task_id = f"ACQ-RESOURCE-{index:04d}"

            child_results = await orch.run(
                child_batch,
                child_handoff,
                acquire_with_fallback,
            )

            results.update(child_results)

            all_sources = list(handoff.sources) + children

            handoff = handoff.model_copy(
                update={
                    "source_collection":
                        handoff.source_collection.model_copy(
                            update={
                                "sources": all_sources,
                                "total_selected_sources": len(all_sources),
                            }
                        )
                }
            )

            batch.tasks.extend(child_batch.tasks)
            batch.rejected.extend(child_batch.rejected)
            batch.total_sources = len(handoff.sources)


        # Continue explicit pagination within a bounded budget.
        original_count = len(batch.tasks) + len(batch.rejected)

        secondary_count = sum(
            1 for source in handoff.sources
            if getattr(source, "discovery_depth", 0) > 0
        )

        for pagination_round in range(2, 5):
            remaining = 20 - secondary_count

            if remaining <= 0:
                break

            candidates = plan_secondary_sources(
                handoff,
                results,
                per_parent=5,
                total_limit=remaining,
            )

            children = [
                source for source in candidates
                if getattr(source, "resource_kind", None)
                    == "pagination"
                and getattr(source, "discovery_depth", 0)
                    == pagination_round
            ]

            if not children:
                break

            collection = handoff.source_collection.model_copy(
                update={
                    "sources": children,
                    "total_selected_sources": len(children),
                }
            )

            child_handoff = handoff.model_copy(
                update={"source_collection": collection}
            )

            child_batch = create_batch(child_handoff)

            for index, task in enumerate(child_batch.tasks, 1):
                task.acquisition_task_id = (
                    f"ACQ-PAGE-{pagination_round}-{index:04d}"
                )

            child_results = await orch.run(
                child_batch,
                child_handoff,
                acquire_with_fallback,
            )

            results.update(child_results)

            all_sources = list(handoff.sources) + children

            handoff = handoff.model_copy(
                update={
                    "source_collection":
                        handoff.source_collection.model_copy(
                            update={
                                "sources": all_sources,
                                "total_selected_sources":
                                    len(all_sources),
                            }
                        )
                }
            )

            batch.tasks.extend(child_batch.tasks)
            batch.rejected.extend(child_batch.rejected)

            secondary_count += len(children)

        batch.total_sources = len(handoff.sources)

    output = build_output(handoff, batch, results)

    from app.completeness_reconciliation import (
        reconcile_completeness
    )

    output = reconcile_completeness(
        handoff,
        results,
        output
    )


    # Run blocking file operations in a separate thread.
    await asyncio.to_thread(
        preserve_originals,
        handoff,
        output,
        results,
    )

    if save:
        await asyncio.to_thread(
            save_phase3,
            handoff,
            batch,
            results,
            output,
        )

    return output
