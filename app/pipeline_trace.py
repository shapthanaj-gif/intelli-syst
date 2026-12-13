"""Opt-in bounded local research diagnostics. Never changes research decisions."""
import os
import json
import logging

def emit(stage, **data):
    if os.getenv("AXIO_PIPELINE_TRACE") != "1":
        return
    try:
        logging.getLogger("axio.pipeline").info(
            "AXIO_TRACE %s %s", stage,
            json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":")))
    except Exception:
        logging.getLogger("axio.pipeline").exception("Trace serialization failed")

def rows(stage, items, **context):
    if os.getenv("AXIO_PIPELINE_TRACE") != "1":
        return
    emit(stage, count=len(items), **context)
    for item in items:
        row = item if isinstance(item, dict) else item.model_dump(mode="json")
        meta = row.get("metadata") or {}
        text = row.get("text", "")
        emit(stage+"_row", **context, source_id=row.get("source_id"),
             chunk_id=row.get("chunk_id"), url=meta.get("source_url") or row.get("url"),
             section=meta.get("section"), score=row.get("score"),
             text_length=len(text), text=text[:6000], truncated=len(text)>6000)
