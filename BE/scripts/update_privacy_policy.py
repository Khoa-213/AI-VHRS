"""Move the stored privacy policy from version 1.0 to 1.1 (owner 2026-12-03: clauses 8 and 9 on the AI check of photos).

`seed_workshop_data.py` only inserts a missing policy, so a database seeded with 1.0 keeps it. This script replaces it with
1.1 only when the stored text is exactly the seeded 1.0 (a policy the owner edited is never overwritten: it says so and
stops). Orders that accepted 1.0 keep their record of it (`orders.privacy_policy_version`). Run from BE/:

    .venv/bin/python scripts/update_privacy_policy.py            # show what would change (default, writes nothing)
    .venv/bin/python scripts/update_privacy_policy.py --apply    # write it (the database in BE/.env)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import get_engine  # noqa: E402
from seed_workshop_data import SETTINGS  # noqa: E402  (scripts/ is on the path when run as a script)

NEW = SETTINGS["privacy_policy"][0]
OLD_BODY = NEW["body"].split("\n8. ")[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the new version (default: dry run)")
    args = ap.parse_args()
    with get_engine().begin() as c:
        row = c.execute(text("select value from system_settings where key='privacy_policy'")).first()
        cur = row[0] if row else None
        if not isinstance(cur, dict):
            print("No privacy policy stored: run seed_workshop_data.py, which inserts version", NEW["version"])
            return 1
        if cur.get("version") == NEW["version"] and cur.get("body") == NEW["body"]:
            print("Already version", NEW["version"], "- nothing to do")
            return 0
        if cur.get("version") != "1.0" or cur.get("body") != OLD_BODY:
            print("The stored policy is not the seeded 1.0 (version", repr(cur.get("version")), "): edited by someone, "
                  "not overwritten. Add clauses 8 and 9 by hand if they are wanted.")
            return 2
        print("Stored: 1.0 (seeded text). New:", NEW["version"], "with:")
        print("\n".join(NEW["body"].split("\n")[7:]))
        if not args.apply:
            print("Dry run: nothing written. Add --apply to write it.")
            return 0
        c.execute(text("update system_settings set value = cast(:v as jsonb) where key='privacy_policy'"),
                  {"v": json.dumps(NEW, ensure_ascii=False)})
        print("Written: privacy_policy", NEW["version"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
