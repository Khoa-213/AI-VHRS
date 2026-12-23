"""Bring the database to this version's schema before the server starts: `python -m app.db.migrate` (Dockerfile CMD).

Why (2026-12-22): the deploy of PR #273 went live without migration 0046, and for an hour every screen that lists jobs
answered 500 because the code read columns the database did not have. Exit code 0 = the server may start; anything else = it
must not, and Render keeps the previous version running.

* One connection only: Supabase's session pooler allows 15 clients, and two versions overlap during a deploy.
* An advisory lock: two instances starting together never migrate at the same time.
* A database that cannot be reached (or a table that is locked) is tried again for about a minute.
* A database NEWER than this code (a rollback in the Render dashboard) is left as it is and the server starts: migrations are
  additive, and Alembic would otherwise fail with "Can't locate revision".
"""
import logging
import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app.core.config import env_settings
from app.db.session import connect_args

log = logging.getLogger("app.migrate")

ROOT = Path(__file__).resolve().parents[2]
LOCK_KEY = 2026122201          # any constant, used by nothing else
LOCK_TIMEOUT_MS = 15000        # an ALTER waiting for a busy table blocks every reader behind it: give up and try again
ATTEMPTS = 6
WAIT_S = 10


def upgrade(url: str, cfg: Config | None = None) -> str:
    """-> "current" | "upgraded" | "newer" (the database is ahead of this code)."""
    if cfg is None:
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "migrations"))
    s = env_settings()
    engine = create_engine(url, poolclass=NullPool, connect_args=connect_args(s.db_connect_timeout_s, s.db_tcp_user_timeout_ms))
    with engine.connect() as c:
        c.execute(text(f"SET lock_timeout = {LOCK_TIMEOUT_MS}"))
        c.execute(text("select pg_advisory_lock(:k)"), {"k": LOCK_KEY})
        c.commit()
        try:
            scripts = ScriptDirectory.from_config(cfg)
            known = {r.revision for r in scripts.walk_revisions()}
            before = set(MigrationContext.configure(c).get_current_heads())
            c.commit()
            if before - known:
                log.warning("the database is at %s, which this version does not know (rollback?): left as it is", sorted(before))
                return "newer"
            if before == set(scripts.get_heads()):
                log.info("the database is up to date (%s)", ", ".join(sorted(before)))
                return "current"
            log.info("migrating the database from %s to %s", sorted(before) or "empty", scripts.get_heads())
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")
            c.commit()
            log.info("the database is migrated")
            return "upgraded"
        finally:
            c.rollback()
            c.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            c.commit()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for attempt in range(1, ATTEMPTS + 1):
        try:
            upgrade(env_settings().sqlalchemy_url)
            return 0
        except OperationalError as exc:            # unreachable, too many clients, lock timeout
            log.warning("attempt %s of %s: %s", attempt, ATTEMPTS, str(exc.orig).strip()[:300])
            if attempt < ATTEMPTS:
                time.sleep(WAIT_S)
        except Exception:                          # noqa: BLE001 - the migration itself is wrong: trying again cannot help
            log.exception("the migration failed: this version does not start")
            return 1
    log.error("the database could not be migrated: this version does not start")
    return 1


if __name__ == "__main__":
    sys.exit(main())
