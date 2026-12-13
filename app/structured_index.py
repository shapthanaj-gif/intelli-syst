
"""Research-scoped structured observation indexing."""

import hashlib
import json
import math
import re

from sqlalchemy import select
from app.database.models import StructuredRecordRow
from app.database.session import get_db_session

MAX_RECORDS = 5000
MAX_RECORD_BYTES = 32768


def serialize(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False
    )


def build_records(document):

    metadata = document.extraction_metadata
    records = []
    omitted = 0

    def add(kind, payload):
        nonlocal omitted

        try:
            text = serialize(payload)
        except (ValueError, TypeError, RecursionError):
            omitted += 1
            return

        if (
            len(records) >= MAX_RECORDS
            or len(text.encode("utf-8")) > MAX_RECORD_BYTES
        ):
            omitted += 1
            return

        records.append({
            "record_type": kind,
            "payload": payload,
            "searchable_text": text,
            "verification_status": "unverified"
        })

    # Chart observations: preserve explicit relationships.

    for chart in metadata.chart_data or []:

        for point in chart.get("points", []):

            value = point.get("value")

            if isinstance(value, bool):
                continue

            if not isinstance(value, (int, float)):
                continue

            if isinstance(value, float) and not math.isfinite(value):
                continue

            add("chart_point", {
                "chart_type": chart.get("chart_type"),
                "series_name": chart.get("series_name"),
                "unit": chart.get("unit"),
                "label": point.get("label"),
                "value": value,
                "script_id": chart.get("script_id"),
                "script_index": chart.get("script_index"),
                "extraction_method": "structured_chart_data"
            })

    # Embedded JSON: retain fields from the same object.

    def walk(value, path, origin, depth=0):

        nonlocal omitted

        if depth > 40 or len(records) >= MAX_RECORDS:
            omitted += 1
            return

        if isinstance(value, dict):

            fields = {
                k: v for k, v in value.items()
                if not isinstance(v, (dict, list))
            }

            if fields:
                add("embedded_json", {
                    "path": path,
                    "fields": fields,
                    **origin
                })

            for key, child in value.items():

                if isinstance(child, (dict, list)):

                    escaped = key.replace(
                        "~", "~0"
                    ).replace("/", "~1")

                    walk(
                        child,
                        path + "/" + escaped,
                        origin,
                        depth + 1
                    )

        elif isinstance(value, list):

            for index, child in enumerate(value):

                walk(
                    child,
                    path + "/" + str(index),
                    origin,
                    depth + 1
                )

        else:

            add("embedded_json", {
                "path": path,
                "value": value,
                **origin
            })

    for item in metadata.embedded_data or []:

        walk(item.get("data"), "$", {
            "script_id": item.get("script_id"),
            "script_index": item.get("script_index"),
            "extraction_method": "embedded_json"
        })

    # SVG labels: never infer numerical relationships.

    for svg in metadata.svg_data or []:

        for label in svg.get("labels", []):

            add("svg_label", {
                "svg_id": svg.get("svg_id"),
                "svg_index": svg.get("svg_index"),
                "label": label,
                "titles": svg.get("titles", []),
                "numeric_relationships_verified": False,
                "extraction_method": "svg_text"
            })

    # OCR: preserve text without claiming verified accuracy.

    ocr = metadata.image_ocr or {}

    if ocr.get("text"):

        for line_number, line in enumerate(
            ocr["text"].splitlines(), 1
        ):

            if not line.strip():
                continue

            add("image_ocr", {
                "text": line,
                "line_number": line_number,
                "mean_confidence": ocr.get("mean_confidence"),
                "confidence_scope": "whole_image",
                "language": ocr.get("language"),
                "numeric_relationships_verified": False,
                "extraction_method": "tesseract_ocr"
            })

    return records, omitted


def persist_structured_records(db, output):

    warnings = []
    seen = set()

    for document in output.documents:

        records, omitted = build_records(document)

        if omitted:

            warnings.append(
                "Structured index incomplete: "
                + document.document_id
                + "; omitted records or branches="
                + str(omitted)
            )

        for record in records:

            payload = {
                "research_id": output.research_id,
                "source_id": document.source_id,
                "document_id": document.document_id,
                "document_version": document.document_version,
                "source_url": document.source_metadata.source_url,
                "parent_source_id": (
                    document.extraction_metadata.parent_source_id
                ),
                "query_ids": document.query_ids,
                "subtopic_ids": document.subtopic_ids,
                "requirement_ids": document.requirement_ids,
                "record_type": record["record_type"],
                "verification_status": "unverified",
                "payload": record["payload"]
            }

            record_id = hashlib.sha256(
                serialize(payload).encode("utf-8")
            ).hexdigest()

            if record_id in seen:
                continue

            seen.add(record_id)

            if db.get(StructuredRecordRow, record_id) is None:

                db.add(StructuredRecordRow(
                    record_id=record_id,
                    research_id=output.research_id,
                    document_id=document.document_id,
                    source_id=document.source_id,
                    record_type=record["record_type"],
                    searchable_text=record["searchable_text"],
                    verification_status="unverified",
                    record_json=payload
                ))

    return warnings


def tokenize(text):
    return set(re.findall(
        r"[+-]?[0-9]+(?:[.][0-9]+)?|[^\W\d_]+",
        text.casefold()
    ))


def retrieve_structured(
    research_id,
    query,
    k=10,
    record_type=None
):

    if k <= 0:
        return []

    words = tokenize(query)

    if not words:
        return []

    matches = []

    with get_db_session() as db:

        statement = select(
            StructuredRecordRow
        ).where(
            StructuredRecordRow.research_id == research_id
        )

        if record_type:

            statement = statement.where(
                StructuredRecordRow.record_type == record_type
            )

        statement = statement.execution_options(
            yield_per=200
        )

        for row in db.scalars(statement):

            terms = tokenize(row.searchable_text)
            overlap = words & terms

            if not overlap:
                continue

            score = len(overlap) / len(words)

            matches.append({
                "record_id": row.record_id,
                "source_id": row.source_id,
                "document_id": row.document_id,
                "record_type": row.record_type,
                "verification_status": "unverified",
                "evidence_eligible": False,
                "metadata": row.record_json,
                "score": score
            })

            # Bound retained candidate memory.
            if len(matches) >= max(100, k * 4):

                matches.sort(
                    key=lambda x: (
                        -x["score"],
                        x["record_id"]
                    )
                )

                matches = matches[:k]

    matches.sort(
        key=lambda x: (
            -x["score"],
            x["record_id"]
        )
    )

    return matches[:k]
