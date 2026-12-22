"""The migration step before the server starts (app/db/migrate.py, 2026-12-22). Nothing here changes the schema: the test
database may be a shared one."""
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy.exc import OperationalError

from app.core.config import env_settings
from app.db import migrate


class _At:
    """Stands in for alembic's MigrationContext: the database says it is at `heads`."""
    heads: tuple[str, ...] = ()

    @classmethod
    def configure(cls, _connection):
        return cls()

    def get_current_heads(self):
        return self.heads


@pytest.fixture
def upgrades(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(migrate, "MigrationContext", _At)
    monkeypatch.setattr(command, "upgrade", lambda cfg, rev: calls.append(rev))
    monkeypatch.setattr(migrate.time, "sleep", lambda _s: None)
    return calls


def _head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config()
    cfg.set_main_option("script_location", str(migrate.ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def test_a_database_behind_the_code_is_upgraded(upgrades, monkeypatch):
    monkeypatch.setattr(_At, "heads", ("0045",))
    assert migrate.upgrade(env_settings().sqlalchemy_url) == "upgraded" and upgrades == ["head"]


def test_nothing_runs_when_the_database_is_current(upgrades, monkeypatch):
    monkeypatch.setattr(_At, "heads", (_head(),))
    assert migrate.upgrade(env_settings().sqlalchemy_url) == "current" and upgrades == []


def test_a_rollback_starts_on_a_newer_database(upgrades, monkeypatch):
    monkeypatch.setattr(_At, "heads", ("9999",))
    assert migrate.upgrade(env_settings().sqlalchemy_url) == "newer" and upgrades == []
    assert migrate.main() == 0


def test_an_unreachable_database_is_tried_again_then_stops_the_start(upgrades, monkeypatch):
    tries = []

    def full(_url):
        tries.append(1)
        if len(tries) < 3:
            raise OperationalError("connect", {}, Exception("max clients reached"))
    monkeypatch.setattr(migrate, "upgrade", full)
    assert migrate.main() == 0 and len(tries) == 3

    def never(_url):
        tries.append(1)
        raise OperationalError("connect", {}, Exception("max clients reached"))
    tries.clear()
    monkeypatch.setattr(migrate, "upgrade", never)
    assert migrate.main() == 1 and len(tries) == migrate.ATTEMPTS


def test_a_broken_migration_stops_the_start_at_once(upgrades, monkeypatch):
    tries = []

    def broken(_url):
        tries.append(1)
        raise RuntimeError("bad SQL")
    monkeypatch.setattr(migrate, "upgrade", broken)
    assert migrate.main() == 1 and len(tries) == 1


def test_the_image_migrates_before_it_serves():
    cmd = (Path(migrate.ROOT) / "Dockerfile").read_text(encoding="utf-8").splitlines()[-1]
    assert "python -m app.db.migrate && exec uvicorn" in cmd
