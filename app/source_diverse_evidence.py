
import re
from app.evidence_rerank import relevance, terms
from app.measurement_candidates import mentions
from app.evidence_hygiene import substantive_lines

def select_candidates(rows, req, limit=4):
    question = req.get("description", "")
    focus = terms(question)

    numeric = bool(re.search(
        r"\b(price|prices|cost|rate|rates|number|amount|"
        r"percentage|population|income|salary|growth|"
        r"yield|temperature|distance|quantity|value|"
        r"values|statistics)\b",
        question, re.I
    ))

    if limit <= 0:
        return []
    ranked = []
    seen = set()

    for i, row in enumerate(rows):
        cid = row["chunk_id"]

        if cid in seen:
            continue

        seen.add(cid)

        text = "\n".join(substantive_lines(row["text"]))
        if not text.strip():
            continue
        meta = row.get("metadata") or {}

        context = (
            str(meta.get("title") or "") + " " +
            str(meta.get("section") or "")
        )

        score = (
            relevance(text, question, context)
            + 0.15 / (1 + i)
        )

        if numeric:
            bonuses = []

            for line in text.splitlines():
                if mentions(line, "", limit=8):
                    overlap = len(
                        focus & (terms(line) | terms(context))
                    ) / max(1, len(focus))

                    bonuses.append(0.45 * overlap)

            score += max(bonuses, default=0)

        if score > 0:
            ranked.append((score, -i, row))

    ranked.sort(
        key=lambda x: (x[0], x[1]),
        reverse=True
    )

    selected = []
    sources = set()

    # Prioritize distinct sources.
    for score, _, row in ranked:
        if score <= 0:
            continue

        if row["source_id"] in sources:
            continue

        selected.append(row)
        sources.add(row["source_id"])

        if len(selected) >= limit:
            return selected

    # Fill remaining slots with relevant passages.
    ids = {r["chunk_id"] for r in selected}

    for _, _, row in ranked:
        if row["chunk_id"] not in ids:
            selected.append(row)
            ids.add(row["chunk_id"])

            if len(selected) >= limit:
                break

    return selected
