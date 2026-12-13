import asyncio
import os
import time

from app.phase5_v23_bridge import verify_requirement

LIMIT = asyncio.Semaphore(1)


async def audit_criteria(diagnostics):

    started = time.monotonic()
    budget = 120
    maximum_calls = 4
    calls = 0

    for criterion in diagnostics:

        audit = {
            "mode": "shadow",
            "observations": [],
            "production_decision_changed": False,
        }

        criterion["v24_audit"] = audit

        requirement = criterion.get("criterion", "")

        if not requirement:
            audit["status"] = "missing_requirement"
            continue

        for span in criterion.get("direct_spans", []):

            remaining = budget - (
                time.monotonic() - started
            )

            if calls >= maximum_calls or remaining <= 5:

                audit["status"] = "budget_exhausted"
                break

            quote = span.get("quote", "")

            if not quote:
                continue

            calls += 1

            try:

                async with LIMIT:

                    result = await asyncio.wait_for(
                        verify_requirement(
                            requirement,
                            quote,
                            timeout=min(remaining, 45)
                        ),
                        timeout=min(remaining, 50)
                    )

            except Exception as exc:

                result = {
                    "status": "error",
                    "error": repr(exc),
                }

            observations = []

            for row in result.get("results", []):

                verification = row.get(
                    "verification", {}
                )

                accepted = (
                    verification.get("accepted") is True
                )

                answer = verification.get("answer")
                start = verification.get("start")
                end = verification.get("end")

                grounded = (
                    accepted
                    and type(start) is int
                    and type(end) is int
                    and 0 <= start < end <= len(quote)
                    and quote[start:end] == answer
                )

                observations.append({

                    "item": row.get("item"),
                    "accepted": bool(grounded),
                    "answer": answer if grounded else None,
                    "start": start if grounded else None,
                    "end": end if grounded else None,
                    "reason": verification.get("reason"),
                    "claim": (
                        verification.get("claim")
                        if grounded else None
                    ),
                    "production_eligible": False,

                })

            audit["observations"].append({

                "source_id": span.get("source_id"),
                "chunk_id": span.get("chunk_id"),
                "span_id": span.get("span_id"),
                "quote": quote,
                "status": result.get("status"),
                "results": observations,

            })

        audit.setdefault("status", "completed")

    return diagnostics
