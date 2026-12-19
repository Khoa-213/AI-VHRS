"""Room left on the shared database's connection pooler, so a test run never takes the places the live site needs.

Supabase's session pooler (port 5432 of *.pooler.supabase.com) serves a fixed number of clients per database user, 15 here,
shared by the deployed backend, every developer's local backend and the tests. When it is full the next client is refused
(EMAXCONNSESSION), whoever it is. 2026-12-19: a sharded run filled it; and with 14 places already taken by other clients
even one ordinary test session made requests fail. So before a run starts it counts the clients and stops, or runs fewer
shards, instead of pushing the pooler over its limit.

    VHRS_POOLER_LIMIT    the pooler's client limit (Supabase dashboard -> Database -> Connection pooling -> Pool Size), default 15
    VHRS_POOLER_RESERVE  places always left for the others, default 2
    VHRS_POOLER_IGNORE=1 skip the check
"""
import os

from sqlalchemy import text
from sqlalchemy.engine import Connection

LIMIT = int(os.environ.get("VHRS_POOLER_LIMIT", "15"))
RESERVE = int(os.environ.get("VHRS_POOLER_RESERVE", "2"))
_COUNT = text("select count(*) from pg_stat_activity where datname = current_database() and usename = current_user "
              "and application_name = 'Supavisor'")


def in_use(conn: Connection) -> int | None:
    """Clients on the pooler for our database user, this connection included. None = the database is not behind Supabase's
    pooler (a local Postgres): nothing to protect."""
    if os.environ.get("VHRS_POOLER_IGNORE") == "1":
        return None
    return conn.execute(_COUNT).scalar() or None


def room(conn: Connection) -> tuple[int, int] | None:
    """(clients now, places a test run may still take) or None when there is no pooler to protect."""
    used = in_use(conn)
    return None if used is None else (used, LIMIT - RESERVE - used)


def full_message(used: int, need: int) -> str:
    return (f"Supabase's connection pooler holds {used} connections for a limit of {LIMIT} (this one included; a connection "
            f"just closed is still counted for a few minutes); the tests need {need} more and "
            f"{RESERVE} stay free for the live site and the other developers. Not started. Wait until others disconnect, raise "
            "the pooler's Pool Size in the Supabase dashboard (then set VHRS_POOLER_LIMIT), or run on the local test database.")


def _main() -> int:
    """`python -m tests.db_room` prints the room now; `--wait MINUTES` polls every 5 minutes until `--need` places are free
    (exit 0) or the time is up (exit 2). Each look is one short connection."""
    import argparse
    import time

    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.pool import NullPool

    from app.core.config import get_settings

    ap = argparse.ArgumentParser(description=_main.__doc__)
    ap.add_argument("--wait", type=float, default=0, help="minutes to keep looking")
    ap.add_argument("--need", type=int, default=7, help="places the run needs (sharded runner: 3 x 2 + 1)")
    ap.add_argument("--every", type=float, default=300, help="seconds between looks")
    args = ap.parse_args()
    engine = create_engine(get_settings().sqlalchemy_url, poolclass=NullPool)
    deadline = time.time() + args.wait * 60
    while True:
        try:
            with engine.connect() as conn:
                space = room(conn)
            state = "no pooler to protect" if space is None else f"{space[0]} of {LIMIT} in use, room for {space[1]}"
            ok = space is None or space[1] >= args.need
        except OperationalError as exc:                      # the pooler refused even this one connection
            state, ok = f"refused ({str(exc.orig).splitlines()[0][:80]})", False
        if ok or time.time() >= deadline:
            print(f"pooler: {state}; need {args.need}: {'ROOM' if ok else 'FULL'}", flush=True)
            return 0 if ok else 2
        time.sleep(args.every)


if __name__ == "__main__":
    raise SystemExit(_main())
