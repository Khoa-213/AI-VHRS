"""Engine / session factory. One transaction per request (commit on success)."""
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    # Small pool: Supabase's session pooler caps concurrent clients (DB_POOL_SIZE / DB_MAX_OVERFLOW).
    s = get_settings()
    engine = create_engine(s.sqlalchemy_url, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow, pool_pre_ping=True,
                           pool_timeout=s.db_pool_timeout_s, pool_recycle=s.db_pool_recycle_s,
                           connect_args=connect_args(s.db_connect_timeout_s, s.db_tcp_user_timeout_ms))
    sets = session_settings(s.db_lock_timeout_ms, s.db_statement_timeout_ms)
    if sets:
        # Set on every new connection with a plain SET (not a startup option: connection poolers refuse unknown startup
        # parameters). Session-level, so it needs the session pooler / a direct connection, which this backend uses.
        @event.listens_for(engine, "connect")
        def _timeouts(dbapi_connection, _record) -> None:                # noqa: ANN001
            prev = dbapi_connection.autocommit
            dbapi_connection.autocommit = True
            try:
                with dbapi_connection.cursor() as cur:
                    for stmt in sets:
                        cur.execute(stmt)
            finally:
                dbapi_connection.autocommit = prev
    return engine


def connect_args(connect_timeout_s: int, tcp_user_timeout_ms: int) -> dict[str, int]:
    """libpq options (S6): give up connecting, and drop a connection whose peer went silent, in seconds instead of minutes."""
    args = {"keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3}
    if connect_timeout_s > 0:
        args["connect_timeout"] = int(connect_timeout_s)
    if tcp_user_timeout_ms > 0:
        args["tcp_user_timeout"] = int(tcp_user_timeout_ms)
    return args


def session_settings(lock_timeout_ms: int, statement_timeout_ms: int) -> list[str]:
    """The SET statements run on each new connection (0 = leave the server's default, which waits for ever)."""
    return [f"SET {name} = {int(ms)}" for name, ms in (("lock_timeout", lock_timeout_ms), ("statement_timeout", statement_timeout_ms))
            if ms > 0]


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    session = _factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_actor(session: Session, account_id: int | None, reason: str | None = None) -> None:
    """Expose the acting account / reason to the DB triggers (status_histories, BR-16). One statement: each round trip to
    Supabase costs ~60 ms from the dev machine (docs/TEST_SPEEDUP_PLAN.md)."""
    session.execute(text("select set_config('app.current_account_id', :a, true), set_config('app.status_reason', :r, true)"),
                    {"a": "" if account_id is None else str(account_id), "r": reason or ""})
