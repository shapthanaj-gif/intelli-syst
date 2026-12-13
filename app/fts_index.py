
"""SQLite full-text candidate discovery."""

import logging
import re

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

logger = logging.getLogger(__name__)


def initialize_fts(engine):

    if engine.dialect.name != "sqlite":
        return False

    try:
        with engine.begin() as db:

            db.execute(text("BEGIN IMMEDIATE"))

            exists = db.execute(text("""
                SELECT 1 FROM sqlite_master
                WHERE type = 'table'
                AND name = 'content_chunks_fts'
            """)).scalar()

            db.execute(text("""
                CREATE VIRTUAL TABLE IF NOT EXISTS
                content_chunks_fts USING fts5(
                    content,
                    content='content_chunks',
                    content_rowid='rowid',
                    tokenize='unicode61'
                )
            """))

            db.execute(text("""
                CREATE TRIGGER IF NOT EXISTS chunks_fts_insert
                AFTER INSERT ON content_chunks
                BEGIN
                    INSERT INTO content_chunks_fts(
                        rowid, content
                    )
                    VALUES (new.rowid, new.content);
                END
            """))

            db.execute(text("""
                CREATE TRIGGER IF NOT EXISTS chunks_fts_delete
                AFTER DELETE ON content_chunks
                BEGIN
                    INSERT INTO content_chunks_fts(
                        content_chunks_fts, rowid, content
                    )
                    VALUES ('delete', old.rowid, old.content);
                END
            """))

            db.execute(text("""
                CREATE TRIGGER IF NOT EXISTS chunks_fts_update
                AFTER UPDATE ON content_chunks
                BEGIN
                    INSERT INTO content_chunks_fts(
                        content_chunks_fts, rowid, content
                    )
                    VALUES ('delete', old.rowid, old.content);

                    INSERT INTO content_chunks_fts(
                        rowid, content
                    )
                    VALUES (new.rowid, new.content);
                END
            """))

            if not exists:
                db.execute(text("""
                    INSERT INTO content_chunks_fts(
                        content_chunks_fts
                    )
                    VALUES ('rebuild')
                """))

        return True

    except OperationalError as exc:

        if "no such module: fts5" in str(exc).lower():
            logger.warning(
                "FTS5 unavailable; existing retrieval retained"
            )
            return False

        raise


def build_match_query(query):

    terms = re.findall(
        r"[^\W_]+",
        query.casefold()
    )

    terms = list(dict.fromkeys(terms))

    return " OR ".join(
        '"' + term + '"'
        for term in terms[:128]
    )


def search_fts(db, research_id, query, k=100):

    if db.bind.dialect.name != "sqlite":
        return []

    if k <= 0:
        return []

    match = build_match_query(query)

    if not match:
        return []

    available = db.execute(text("""
        SELECT 1 FROM sqlite_master
        WHERE type = 'table'
        AND name = 'content_chunks_fts'
    """)).scalar()

    if not available:
        return []

    rows = db.execute(text("""
        SELECT
            c.chunk_id,
            c.source_id,
            c.document_id,
            bm25(content_chunks_fts) AS bm25_score

        FROM content_chunks_fts

        JOIN content_chunks c
            ON c.rowid = content_chunks_fts.rowid

        WHERE content_chunks_fts MATCH :query
          AND c.research_id = :rid

        ORDER BY bm25_score ASC, c.chunk_id ASC

        LIMIT :limit
    """), {
        "query": match,
        "rid": research_id,
        "limit": k
    }).mappings().all()

    return [dict(row) for row in rows]
