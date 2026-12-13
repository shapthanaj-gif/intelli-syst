import hashlib
import inspect
import json
import sys
import unicodedata

from sqlalchemy import event, text


INDEX_VERSION = "2.0"

TRIGGERS = {
    "exact_tokens_insert": """
        CREATE TRIGGER exact_tokens_insert
        AFTER INSERT ON content_chunks
        BEGIN
            DELETE FROM chunk_exact_tokens
            WHERE chunk_id = new.chunk_id;

            INSERT INTO chunk_exact_tokens
            SELECT new.research_id, value, new.chunk_id
            FROM json_each(axio_tokens(new.content));
        END
    """,

    "exact_tokens_delete": """
        CREATE TRIGGER exact_tokens_delete
        AFTER DELETE ON content_chunks
        BEGIN
            DELETE FROM chunk_exact_tokens
            WHERE chunk_id = old.chunk_id;
        END
    """,

    "exact_tokens_update": """
        CREATE TRIGGER exact_tokens_update
        AFTER UPDATE OF content, research_id, chunk_id
        ON content_chunks
        BEGIN
            DELETE FROM chunk_exact_tokens
            WHERE chunk_id = old.chunk_id
               OR chunk_id = new.chunk_id;

            INSERT INTO chunk_exact_tokens
            SELECT new.research_id, value, new.chunk_id
            FROM json_each(axio_tokens(new.content));
        END
    """
}


def tokenizer_signature():

    from app.phase2_search import tokens

    payload = "|".join([
        INDEX_VERSION,
        inspect.getsource(tokens),
        unicodedata.unidata_version,
        str(sys.version_info[:3])
    ])

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


def encode_tokens(content):

    from app.phase2_search import tokens

    return json.dumps(
        sorted(tokens(content)),
        ensure_ascii=False
    )


def register_token_function(connection, record):

    connection.create_function(
        "axio_tokens",
        1,
        encode_tokens,
        deterministic=True
    )


def register_checkout(connection, record, proxy):

    register_token_function(connection, record)


def normalize_sql(sql):

    return " ".join(
        (sql or "").strip().rstrip(";").split()
    )


def index_ready(db):

    tables = set(db.execute(text("""
        SELECT name FROM sqlite_master
        WHERE type = 'table'
    """)).scalars())

    if not {
        "chunk_exact_tokens",
        "exact_index_metadata"
    }.issubset(tables):
        return False

    signature = db.execute(text("""
        SELECT value
        FROM exact_index_metadata
        WHERE key = 'tokenizer_signature'
    """)).scalar()

    if signature != tokenizer_signature():
        return False

    installed = dict(db.execute(text("""
        SELECT name, sql
        FROM sqlite_master
        WHERE type = 'trigger'
        AND tbl_name = 'content_chunks'
    """)).all())

    return all(
        normalize_sql(installed.get(name))
        == normalize_sql(sql)
        for name, sql in TRIGGERS.items()
    )


def rebuild_index(db):

    db.execute(text("""
        DELETE FROM chunk_exact_tokens
    """))

    db.execute(text("""
        INSERT INTO chunk_exact_tokens
        SELECT c.research_id, j.value, c.chunk_id
        FROM content_chunks c,
             json_each(axio_tokens(c.content)) j
    """))

    db.execute(text("""
        INSERT INTO exact_index_metadata(key, value)
        VALUES ('tokenizer_signature', :signature)
        ON CONFLICT(key)
        DO UPDATE SET value = excluded.value
    """), {
        "signature": tokenizer_signature()
    })


def initialize_exact_index(engine):

    if engine.dialect.name != "sqlite":
        return False

    if not event.contains(
        engine, "connect", register_token_function
    ):
        event.listen(
            engine, "connect", register_token_function
        )

    if not event.contains(
        engine, "checkout", register_checkout
    ):
        event.listen(
            engine, "checkout", register_checkout
        )

    with engine.begin() as db:

        register_token_function(
            db.connection.driver_connection, None
        )

        db.execute(text("BEGIN IMMEDIATE"))

        ready = index_ready(db)

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS
            chunk_exact_tokens (
                research_id TEXT NOT NULL,
                token TEXT NOT NULL,
                chunk_id TEXT NOT NULL,
                PRIMARY KEY (
                    research_id, token, chunk_id
                )
            ) WITHOUT ROWID
        """))

        db.execute(text("""
            CREATE INDEX IF NOT EXISTS
            ix_exact_tokens_chunk
            ON chunk_exact_tokens(chunk_id)
        """))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS
            exact_index_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """))

        if not ready:

            for name, sql in TRIGGERS.items():

                db.execute(text(
                    "DROP TRIGGER IF EXISTS " + name
                ))

                db.execute(text(sql))

            rebuild_index(db)

    return True


def exact_candidate_ids(db, research_id, words):

    if db.bind.dialect.name != "sqlite":
        return None

    if not index_ready(db):
        return None

    if not words:
        return set()

    rows = db.execute(text("""
        SELECT DISTINCT chunk_id
        FROM chunk_exact_tokens
        WHERE research_id = :rid
        AND token IN (
            SELECT value FROM json_each(:words)
        )
    """), {
        "rid": research_id,
        "words": json.dumps(sorted(words))
    })

    return set(rows.scalars())


def audit_exact_index(db):

    if not index_ready(db):
        return {
            "valid": False,
            "reason": "index_not_ready"
        }

    missing = db.execute(text("""
        SELECT COUNT(*) FROM (
            SELECT c.research_id, j.value, c.chunk_id
            FROM content_chunks c,
                 json_each(axio_tokens(c.content)) j

            EXCEPT

            SELECT research_id, token, chunk_id
            FROM chunk_exact_tokens
        )
    """)).scalar()

    unexpected = db.execute(text("""
        SELECT COUNT(*) FROM (
            SELECT research_id, token, chunk_id
            FROM chunk_exact_tokens

            EXCEPT

            SELECT c.research_id, j.value, c.chunk_id
            FROM content_chunks c,
                 json_each(axio_tokens(c.content)) j
        )
    """)).scalar()

    return {
        "valid": missing == 0 and unexpected == 0,
        "missing_tokens": missing,
        "unexpected_tokens": unexpected
    }
