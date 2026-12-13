"""Independent pilot: bounded per-chunk calls, never verified evidence."""
import asyncio
import hashlib
import json
import time

from app.evidence_extraction import Extraction, prepare, validate, PROMPT
from app.llm.gateway import BudgetExceeded

ISOLATED_PROMPT = PROMPT + (' This call contains only one source chunk. '
    'Select every relevant partial observation and its necessary context. '
    'A heading or chart coverage is context, not a measured change. '
    'Navigation controls are not methodology. Do not assume scope equivalence.')


async def extract_isolated(requirement, candidates, gateway, *, timeout=240,
                           per_chunk_timeout=75, max_tokens=384, cache=None):
    start = time.monotonic()
    deadline = start + timeout
    payload, index = prepare(requirement, candidates)
    accepted, rejected, calls = [], [], []
    returned = 0
    budget_exhausted = False
    cache = {} if cache is None else cache
    for group in payload['candidates']:
        allowed = {s['id'] for s in group['spans']}
        local = {sid: index[sid] for sid in allowed}
        first = next(iter(local.values()))
        diag = {'source_id': first['source_id'], 'chunk_id': first['chunk_id'],
                'available_spans': len(local)}
        t = time.monotonic()
        remaining = deadline - t
        if budget_exhausted or remaining <= 0:
            calls.append(dict(diag, status='skipped_budget' if budget_exhausted else 'skipped_deadline', seconds=0))
            continue
        body = json.dumps({**payload, 'candidates': [group]}, ensure_ascii=False, separators=(',', ':'))
        # Include exact provenance and configuration; cache only structurally clean responses.
        key = hashlib.sha256(json.dumps([ISOLATED_PROMPT, body, sorted(local.items()),
                    str(getattr(gateway, 'model', 'unknown')), max_tokens], sort_keys=True).encode()).hexdigest()
        try:
            hit = key in cache
            if hit:
                answer = Extraction.model_validate(cache[key])
            else:
                answer = await asyncio.wait_for(gateway.generate_json(
                    ISOLATED_PROMPT, body, Extraction, max_tokens=max_tokens, retries=0),
                    timeout=min(per_chunk_timeout, remaining))
            good, bad = validate(answer, local, candidates)
            returned += len(answer.selections)
            accepted.extend(good)
            rejected.extend(bad)
            if not bad and not hit and good:
                cache[key] = answer.model_dump()
            diag.update(status='completed', cache_hit=hit, selected=len(good), rejected=len(bad))
        except BudgetExceeded:
            budget_exhausted = True
            diag.update(status='budget_exhausted')
        except asyncio.TimeoutError:
            diag.update(status='timeout')
        except Exception as exc:
            diag.update(status='error', error_type=type(exc).__name__, detail=str(exc)[:300])
        calls.append(dict(diag, seconds=round(time.monotonic()-t, 2)))
    # Deduplicate exact spans, not equal values or text from different sources.
    unique = {(a['chunk_id'], a['start'], a['end']): a for a in accepted}
    accepted = list(unique.values())
    selected = {a['span_id'] for a in accepted}
    incomplete = any(c['status'] != 'completed' or c.get('rejected', 0) for c in calls)
    return {'requirement_id': requirement['requirement_id'], 'elapsed_seconds': round(time.monotonic()-start, 2),
            'available_spans': len(index), 'returned_selections': returned,
            'accepted_candidates': accepted, 'rejected_selections': rejected,
            'unselected_source_ids': sorted({r['source_id'] for r in index.values()} - {r['source_id'] for r in accepted}),
            'unselected_shortlist': [dict(r, status='unreviewed_shortlist_only') for sid,r in index.items() if sid not in selected],
            'source_calls': calls, 'budget_exhausted': budget_exhausted, 'incomplete_extraction': incomplete,
            'status': 'partial_extraction' if incomplete else ('candidates_selected' if accepted else 'no_candidates_selected')}
