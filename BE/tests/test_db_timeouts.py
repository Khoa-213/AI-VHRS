"""S6 (2026-12-03): a stalled database fails in seconds with 503 DB_UNAVAILABLE instead of hanging a request for 88 s.

The settings are checked on a real Supabase connection; the error mapping on a tiny app that raises what the driver raises.
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.db.session import connect_args, get_engine, session_settings


def test_every_connection_has_the_timeouts():
    s = get_settings()
    with get_engine().connect() as c:
        statement = c.execute(text("select current_setting('statement_timeout')")).scalar()
        lock = c.execute(text("select current_setting('lock_timeout')")).scalar()
    to_ms = {"ms": 1, "s": 1000, "min": 60000}
    def ms(v: str) -> int:
        for unit in ("min", "ms", "s"):
            if v.endswith(unit):
                return int(v[: -len(unit)]) * to_ms[unit]
        return int(v)
    assert ms(statement) == s.db_statement_timeout_ms and ms(lock) == s.db_lock_timeout_ms


def test_the_connection_options():
    a = connect_args(10, 20000)
    assert a["connect_timeout"] == 10 and a["tcp_user_timeout"] == 20000 and a["keepalives"] == 1
    assert "connect_timeout" not in connect_args(0, 0) and "tcp_user_timeout" not in connect_args(0, 0)
    assert session_settings(20000, 60000) == ["SET lock_timeout = 20000", "SET statement_timeout = 60000"]
    assert session_settings(0, 0) == []


class _Canceled(Exception):
    sqlstate = "57014"


class _Lost(Exception):
    sqlstate = None


def _app() -> TestClient:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/slow")
    def slow():
        raise OperationalError("select ...", {}, _Canceled("canceling statement due to statement timeout"))

    @app.get("/lost")
    def lost():
        raise OperationalError("select 1", {}, _Lost("server closed the connection unexpectedly"))

    @app.get("/pool")
    def pool():
        raise PoolTimeoutError("QueuePool limit of size 3 overflow 2 reached")

    return TestClient(app, raise_server_exceptions=False)


def test_a_stalled_database_answers_503_and_may_be_retried():
    c = _app()
    for path in ("/slow", "/lost", "/pool"):
        r = c.get(path)
        assert r.status_code == 503 and r.json()["error"]["code"] == "DB_UNAVAILABLE", (path, r.text)
        assert r.headers["Retry-After"] == "5"
