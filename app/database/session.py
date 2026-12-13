from contextlib import contextmanager
from typing import Generator, Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config.settings import get_settings

_ENGINE = None
_SESSION_FACTORY = None


def get_engine(database_url: Optional[str] = None):
    global _ENGINE
    url = database_url or get_settings().database_url
    if _ENGINE is not None and database_url is None:
        return _ENGINE

    is_sqlite = url.startswith("sqlite")
    kwargs = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs["pool_size"] = 20
        kwargs["max_overflow"] = 30
        kwargs["pool_recycle"] = 1800

    engine = create_engine(url, **kwargs)
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA busy_timeout=30000;")
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.close()

            from app.exact_token_index import register_token_function
            register_token_function(dbapi_conn, _)

    if database_url is None:
        _ENGINE = engine
    return engine


def get_session_factory(database_url: Optional[str] = None) -> sessionmaker:
    global _SESSION_FACTORY
    if _SESSION_FACTORY is not None and database_url is None:
        return _SESSION_FACTORY
    engine = get_engine(database_url)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    if database_url is None:
        _SESSION_FACTORY = factory
    return factory


@contextmanager
def get_db_session(database_url: Optional[str] = None, *, write: bool = False) -> Generator[Session, None, None]:
    factory = get_session_factory(database_url)
    session = factory()
    try:
        if write and session.bind.dialect.name == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(database_url: Optional[str] = None) -> None:
    from app.database.models import Base

    engine = get_engine(database_url)
    Base.metadata.create_all(bind=engine)

    if engine.dialect.name == "sqlite":
        from app.fts_index import initialize_fts
        initialize_fts(engine)

        from app.exact_token_index import initialize_exact_index
        initialize_exact_index(engine)



def reset_db_engine() -> None:
    global _ENGINE, _SESSION_FACTORY
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = None
    _SESSION_FACTORY = None
