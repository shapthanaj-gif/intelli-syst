import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import (Chunk, Document, FailureRecord, Handoff, Phase3Output, ProcessingSummary)

DB_PATH = "data/research.db"
ORIGINALS = Path("data/originals")
EXT = {"html": ".html", "pdf": ".pdf", "rss": ".xml", "json": ".json", "text": ".txt"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS research (
    research_id TEXT PRIMARY KEY, topic TEXT, objective TEXT,
    phase_status TEXT, summary_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS sources (
    research_id TEXT, source_id TEXT, url TEXT, title TEXT, domain TEXT, priority TEXT,
    source_category TEXT, queries_json TEXT, subtopics_json TEXT, requirements_json TEXT,
    acquisition_status TEXT, error_type TEXT, original_path TEXT,
    PRIMARY KEY (research_id, source_id));
CREATE TABLE IF NOT EXISTS documents (
    research_id TEXT, document_id TEXT, source_id TEXT, content_type TEXT, title TEXT,
    final_url TEXT, content_hash TEXT, text TEXT, doc_json TEXT,
    PRIMARY KEY (research_id, document_id));
CREATE TABLE IF NOT EXISTS chunks (
    research_id TEXT, chunk_id TEXT, document_id TEXT, source_id TEXT, section TEXT,
    text TEXT, chunk_json TEXT,
    PRIMARY KEY (research_id, chunk_id));
CREATE TABLE IF NOT EXISTS failures (
    research_id TEXT, source_id TEXT, status TEXT, error_type TEXT,
    next_action TEXT, failure_json TEXT);
"""

TABLES = ("research", "sources", "documents", "chunks", "failures")


def connect():
    os.makedirs("data", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def save_phase3(handoff, batch, results, output: Phase3Output):
    rid = handoff.research_id
    conn = connect()
    status_by_source = {t.source_id: t.status for t in batch.tasks}
    rejected = {r["source_id"]: r["reason"] for r in batch.rejected}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with conn:
        for t in TABLES:
            conn.execute(f"DELETE FROM {t} WHERE research_id=?", (rid,))

        conn.execute("INSERT INTO research VALUES (?,?,?,?,?,?)",
                     (rid, handoff.research_topic, handoff.research_objective, output.phase_status,
                      output.processing_summary.model_dump_json(), now))

        for s in handoff.sources:
            res = results.get(s.source_id, {})
            raw, det = res.get("raw"), res.get("detection")
            path = None
            if raw is not None and raw.body and det and res.get("status") in ("success", "partial_success"):
                p = ORIGINALS / rid / f"{s.source_id}{EXT.get(det['detected_source_type'], '.bin')}"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(raw.body)
                path = str(p)
            conn.execute(
                "INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, s.source_id, s.url, s.title, s.domain, s.priority, s.source_category,
                 json.dumps(s.associated_queries), json.dumps(s.associated_subtopics),
                 json.dumps(s.associated_requirements),
                 status_by_source.get(s.source_id, "rejected"),
                 res.get("error_type") or rejected.get(s.source_id), path))

        for d in output.documents:
            conn.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
                         (rid, d.document_id, d.source_id, d.content_type, d.source_metadata.title,
                          d.source_metadata.final_url, d.content_hash, d.document_content.text,
                          d.model_dump_json()))

        for c in output.chunks:
            conn.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)",
                         (rid, c.chunk_id, c.document_id, c.source_id, c.metadata.section,
                          c.text, c.model_dump_json()))

        for f in output.failures:
            conn.execute("INSERT INTO failures VALUES (?,?,?,?,?,?)",
                         (rid, f.source_id, f.acquisition_status, f.error_type,
                          f.next_action, f.model_dump_json()))
    conn.close()


def load_phase3(research_id: str):
    conn = connect()
    row = conn.execute("SELECT phase_status, summary_json FROM research WHERE research_id=?",
                       (research_id,)).fetchone()
    if not row:
        conn.close()
        return None
    docs = [Document.model_validate_json(r[0]) for r in conn.execute(
        "SELECT doc_json FROM documents WHERE research_id=? ORDER BY document_id", (research_id,))]
    chunks = [Chunk.model_validate_json(r[0]) for r in conn.execute(
        "SELECT chunk_json FROM chunks WHERE research_id=? ORDER BY chunk_id", (research_id,))]
    fails = [FailureRecord.model_validate_json(r[0]) for r in conn.execute(
        "SELECT failure_json FROM failures WHERE research_id=?", (research_id,))]
    conn.close()
    return Phase3Output(
        research_id=research_id, phase_status=row[0],
        processing_summary=ProcessingSummary(**json.loads(row[1])),
        documents=docs, chunks=chunks, failures=fails,
        handoff=Handoff(next_phase="PHASE_4", status="ready" if docs else "not_ready"))


def table_counts(research_id: str) -> dict:
    conn = connect()
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE research_id=?", (research_id,)).fetchone()[0]
              for t in TABLES}
    conn.close()
    return counts