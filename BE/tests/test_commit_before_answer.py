"""The request's transaction is committed before the answer leaves (app/api/deps.py SessionDep, 2026-12-22). No database."""
import asyncio

from fastapi import FastAPI

from app.api.deps import SessionDep
from app.db import session as db_session


def _call(monkeypatch, *, commit_fails: bool = False) -> list[str]:
    """Runs one request through the real SessionDep and get_session; returns what happened, in order."""
    seen: list[str] = []

    class FakeSession:
        def commit(self):
            seen.append("commit")
            if commit_fails:
                raise RuntimeError("the database refused the commit")

        def rollback(self):
            seen.append("rollback")

        def close(self):
            seen.append("close")

    monkeypatch.setattr(db_session, "_factory", lambda: FakeSession)
    app = FastAPI()

    @app.post("/save")
    def save(session: SessionDep) -> dict[str, bool]:
        return {"saved": True}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            seen.append(f"answer {message['status']}")

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/save", "raw_path": b"/save", "root_path": "", "query_string": b"", "headers": [],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    try:
        asyncio.run(app(scope, receive, send))
    except RuntimeError:
        seen.append("error")
    return seen


def test_the_commit_comes_before_the_answer(monkeypatch):
    assert _call(monkeypatch) == ["commit", "close", "answer 200"]


def test_a_failed_commit_is_never_answered_as_a_success(monkeypatch):
    seen = _call(monkeypatch, commit_fails=True)
    assert "answer 200" not in seen
    assert seen[:3] == ["commit", "rollback", "close"]
