"""Tests run against the real (Supabase) database. Only rows whose email starts with
'pytest_' are created and they are removed afterwards."""
import functools
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

# U1: a throw-away signing key for this test session, unless the environment already has one (never a real key in tests)
if not os.environ.get("PRODUCTION_SIGNING_KEY"):
    from app.core.production_signing import generate_private_key
    os.environ["PRODUCTION_SIGNING_KEY"] = generate_private_key()
    os.environ["PRODUCTION_SIGNING_KEY_ID"] = "pytest"

# 2026-12-19: the suite keeps few connections open on the shared database. Supabase's session pooler serves 15 clients in
# all (the deployed backend and every developer included); a run that sat on 13 of them blocked everybody else
# (EMAXCONNSESSION). Tests run one request at a time, so ONE pooled connection does the work; the overflow serves the few
# moments a test needs more (a second transaction, the concurrent tests) and is closed as soon as it is returned.
# Explicit DB_POOL_SIZE / DB_MAX_OVERFLOW in the environment (scripts/run_tests_sharded.py sets them) still win.
os.environ.setdefault("DB_POOL_SIZE", "1")
os.environ.setdefault("DB_MAX_OVERFLOW", "3")

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_engine
from app.integrations.mailer import ConsoleMailer
from app.main import app
from tests import db_room

PASSWORD = "Passw0rd!x"
ROLE_ID = {"CUSTOMER": 1, "STAFF": 2, "TECHNICAL_STAFF": 3, "MANAGER": 4, "ADMIN": 5}

# T2 (docs/TEST_SPEEDUP_PLAN.md): scripts/run_tests_sharded.py runs shards at the same time. Each shard writes its rows with its
# own prefix 'pytest_<shard>_' and its cleanup removes only that prefix, so shards never delete each other's data. An ordinary
# session (no VHRS_TEST_SHARD) keeps the prefix 'pytest_' and removes every 'pytest_' row, the shards' leftovers included.
SHARD = os.environ.get("VHRS_TEST_SHARD", "").strip()
assert SHARD == "" or SHARD.isalnum(), "VHRS_TEST_SHARD must be letters / digits"
PREFIX = f"pytest_{SHARD}_" if SHARD else "pytest_"
_LIKE = PREFIX.replace("_", "\\_") + "%"          # e.g. pytest\_s1\_%  (SQL LIKE, '_' escaped)
_TEST_IDS = f"(select id from accounts where email like '{_LIKE}@example.com')"


def fresh_email() -> str:
    """A fresh test account e-mail with this session's prefix."""
    return f"{PREFIX}{uuid.uuid4().hex[:10]}@example.com"


def fresh_code(n: int = 8) -> str:
    """A fresh catalog / robot code with this session's prefix."""
    return PREFIX + uuid.uuid4().hex[:n]


_TEST_ORDERS = f"(select id from orders where customer_id in {_TEST_IDS})"


def _cleanup() -> None:
    with get_engine().begin() as c:
        # audit rows about test orders / their quotations / sketches (written by the system or by staff)
        c.execute(text(f"""delete from audit_logs where
            (entity_type = 'payment' and entity_id in (select id from payments where order_id in {_TEST_ORDERS}))
            or (entity_type = 'production_job' and entity_id in (select id from production_jobs where order_id in {_TEST_ORDERS}))
            or (entity_type = 'order' and entity_id in {_TEST_ORDERS})
            or (entity_type = 'quotation' and entity_id in (select id from quotations where order_id in {_TEST_ORDERS}))
            or (entity_type = 'sketch' and entity_id in (select id from sketches where order_id in {_TEST_ORDERS}))
            or (entity_type = 'production_snapshot' and entity_id in (select id from production_snapshots where order_id in {_TEST_ORDERS}))
            or (entity_type = 'shipment' and entity_id in (select id from shipments where order_id in {_TEST_ORDERS}))
            or (entity_type = 'incident' and entity_id in (select id from incidents where reported_by in {_TEST_IDS}
                 or robot_id in (select id from robots where code like '{_LIKE}')))"""))
        # orders (cascade: inputs, sketches, quotations, messages, status_histories) before accounts;
        # test catalog rows after the orders
        # payments / production jobs do not cascade from orders; jobs must go before the test robots
        c.execute(text(f"delete from shipments where order_id in {_TEST_ORDERS}"))   # no cascade from orders
        # U1 snapshots reference payments, quotations and sketches without cascade; jobs reference them: unlink, then delete
        c.execute(text(f"update production_jobs set snapshot_id = null where order_id in {_TEST_ORDERS} and snapshot_id is not null"))
        c.execute(text(f"delete from production_snapshots where order_id in {_TEST_ORDERS}"))
        c.execute(text(f"delete from sketch_approvals where order_id in {_TEST_ORDERS}"))
        c.execute(text(f"delete from sketch_regions where sketch_id in (select id from sketches where order_id in {_TEST_ORDERS})"))
        c.execute(text(f"delete from payments where order_id in {_TEST_ORDERS}"))
        # product_photos.job_id does not cascade, so photos go before their jobs
        c.execute(text(f"delete from quality_evaluations where created_by in {_TEST_IDS} or order_id in {_TEST_ORDERS}"))   # before the photos
        c.execute(text(f"delete from product_photos where order_id in {_TEST_ORDERS}"))
        # robot_alerts / robot_runs (migration 0008) reference jobs, robots and accounts without cascade; alerts go first
        _jobs_of_tests = (f"(select id from production_jobs where order_id in {_TEST_ORDERS} "
                          f"or robot_id in (select id from robots where code like '{_LIKE}'))")
        c.execute(text(f"delete from robot_alerts where job_id in {_jobs_of_tests} or acknowledged_by in {_TEST_IDS} "
                       f"or resolved_by in {_TEST_IDS} or robot_id in (select id from robots where code like '{_LIKE}')"))
        c.execute(text(f"delete from robot_runs where job_id in {_jobs_of_tests} or created_by in {_TEST_IDS} "
                       f"or authorized_by in {_TEST_IDS} or robot_id in (select id from robots where code like '{_LIKE}')"))
        c.execute(text(f"delete from robot_commands where created_by in {_TEST_IDS} or job_id in {_jobs_of_tests} "
                       f"or robot_id in (select id from robots where code like '{_LIKE}')"))
        # 0033 stock ledger: the rows of test materials (no FK on the item), then the test Managers' empty receipts
        c.execute(text(f"""delete from stock_movements where
            (item_kind = 'PAPER' and item_id in (select id from paper_types where code like '{_LIKE}'))
            or (item_kind = 'PEN' and item_id in (select id from pen_types where code like '{_LIKE}'))
            or (item_kind = 'INK' and item_id in (select i.id from ink_colors i join pen_types p on p.id = i.pen_type_id
                                                   where p.code like '{_LIKE}'))"""))
        c.execute(text(f"delete from stock_receipts r where created_by in {_TEST_IDS} "
                       "and not exists (select 1 from stock_movements m where m.receipt_id = r.id)"))
        c.execute(text(f"delete from robot_agents where created_by in {_TEST_IDS} "
                       f"or robot_id in (select id from robots where code like '{_LIKE}')"))
        c.execute(text(f"delete from audit_logs where entity_type = 'alert_catalog' and actor_id in {_TEST_IDS}"))
        c.execute(text(f"update alert_catalog set updated_by = null where updated_by in {_TEST_IDS}"))
        c.execute(text(f"delete from production_jobs where order_id in {_TEST_ORDERS}"))
        c.execute(text(f"delete from orders where customer_id in {_TEST_IDS}"))
        c.execute(text(f"delete from production_jobs where robot_id in (select id from robots where code like '{_LIKE}')"))
        # incidents reference robots and accounts without cascade (job_events/calibrations went with their jobs)
        c.execute(text(f"delete from incidents where reported_by in {_TEST_IDS} "
                       f"or robot_id in (select id from robots where code like '{_LIKE}')"))
        # U6 material profiles: of test materials / robots, or measured / verified by a test account
        _test_profiles = (f"(select id from material_profiles where robot_id in (select id from robots where code like '{_LIKE}') "
                          f"or paper_type_id in (select id from paper_types where code like '{_LIKE}') "
                          f"or pen_type_id in (select id from pen_types where code like '{_LIKE}') "
                          f"or measured_by in {_TEST_IDS} or verified_by in {_TEST_IDS})")
        c.execute(text(f"update sketches set render_profile_id = null where render_profile_id in {_test_profiles}"))
        c.execute(text(f"delete from material_profiles where id in {_test_profiles}"))
        # 0045: Hall force calibrations of test robots, or recorded by a test account
        c.execute(text(f"delete from gripper_calibrations where calibrated_by in {_TEST_IDS} "
                       f"or robot_id in (select id from robots where code like '{_LIKE}')"))
        c.execute(text(f"delete from stroke_workers where name like '{_LIKE}'"))     # 0047; writing_orders go with their sketches
        c.execute(text(f"delete from robots where code like '{_LIKE}'"))
        c.execute(text(f"delete from handwriting_styles where owner_id in {_TEST_IDS}"))
        # a test may have saved a new PricingConfig version: drop those and re-activate the last real one
        c.execute(text(f"delete from pricing_configs where created_by in {_TEST_IDS}"))
        c.execute(text("update pricing_configs set is_active = true where version = (select max(version) from pricing_configs) "
                       "and not exists (select 1 from pricing_configs where is_active)"))
        # The test catalog is publicly visible while the suite runs, so a REAL customer may have ordered one of its
        # items. Never delete those (FK violation would abort the whole cleanup): switch them off and rename them so
        # they are no longer treated as test data. Their order stays untouched.
        c.execute(text(f"update pen_types set code='orphan_'||code, is_active=false where code like '{_LIKE}' "
                       "and id in (select pen_type_id from orders where pen_type_id is not null)"))
        c.execute(text(f"update paper_types set code='orphan_'||code, is_active=false where code like '{_LIKE}' "
                       "and id in (select paper_type_id from orders where paper_type_id is not null)"))
        c.execute(text(f"update templates set code='orphan_'||left(code, 30), is_active=false where code like '{_LIKE}' "
                       "and id in (select template_id from order_inputs where template_id is not null)"))
        c.execute(text("delete from paper_pen_compats where paper_type_id in "
                       f"(select id from paper_types where code like '{_LIKE}')"))
        c.execute(text(f"delete from ink_colors where pen_type_id in (select id from pen_types where code like '{_LIKE}')"))
        c.execute(text(f"delete from pen_types where code like '{_LIKE}'"))
        c.execute(text(f"delete from paper_types where code like '{_LIKE}'"))
        c.execute(text(f"delete from templates where code like '{_LIKE}'"))
        c.execute(text(f"delete from audit_logs where actor_id in {_TEST_IDS} "
                       f"or (entity_type = 'account' and entity_id in {_TEST_IDS})"))
        c.execute(text(f"delete from showcase_posts where posted_by in {_TEST_IDS}"))   # Phase 5c; reviews go with their orders
        c.execute(text(f"update accounts set created_by = null where created_by in {_TEST_IDS}"))
        c.execute(text(f"update system_settings set updated_by = null where updated_by in {_TEST_IDS}"))   # Admin tests write no-op values
        if not SHARD:
            c.execute(text(f"delete from accounts where email like '{_LIKE}@example.com'"))
            return
        # T2 shard: a row of ANOTHER prefix (another shard, maybe still running) can still point at one of our accounts
        # (seen 2026-11-21: another prefix's order assigned to / accepted by our Staff). Never touch that row: keep the
        # account, log who points at it, and let the serial phase's ordinary cleanup (every 'pytest_' row) remove both.
        sp = c.begin_nested()
        try:
            c.execute(text(f"delete from accounts where email like '{_LIKE}@example.com'"))
            sp.commit()
            return
        except IntegrityError:
            sp.rollback()
        kept = []
        for (aid,) in c.execute(text(f"select id from accounts where email like '{_LIKE}@example.com'")).all():
            one = c.begin_nested()
            try:
                c.execute(text("delete from accounts where id = :i"), {"i": aid})
                one.commit()
            except IntegrityError:
                one.rollback()
                kept.append((aid, [tuple(r) for r in c.execute(text(
                    "select o.id, o.code, o.order_status::text, a.email from orders o join accounts a on a.id = o.customer_id "
                    "where :i in (o.assigned_staff_id, o.assigned_by)"), {"i": aid}).all()]))
        log = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".test_progress", "cross_shard.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{PREFIX}: kept {kept}\n")


# How many connections the session really opened and held (printed at the end of the run, and in the shard logs).
_CONN = {"peak_open": 0, "peak_out": 0, "connects": 0}


def _watch_pool() -> None:
    engine = get_engine()

    @event.listens_for(engine, "connect")
    def _opened(*_):                                           # noqa: ANN002
        _CONN["connects"] += 1

    @event.listens_for(engine, "checkout")
    def _out(*_):                                              # noqa: ANN002  the pool's own counts, read at every checkout
        out = engine.pool.checkedout()
        _CONN["peak_out"] = max(_CONN["peak_out"], out)
        _CONN["peak_open"] = max(_CONN["peak_open"], out + engine.pool.checkedin())


_watch_pool()


def pytest_terminal_summary(terminalreporter):                 # noqa: ANN001
    s = get_settings()
    lock = 0 if os.environ.get("VHRS_TEST_RUNNER_LOCK") == "1" else 1
    terminalreporter.write_line(
        f"DB connections: pool {s.db_pool_size} + overflow {s.db_max_overflow}; opened {_CONN['connects']} in all, "
        f"at most {_CONN['peak_open']} open and {_CONN['peak_out']} in use at once"
        + (" (+1 for the suite lock)" if lock else ""))


# An ordinary session deletes ALL 'pytest_' rows at its start and end (a shard only its own prefix, see above), so two sessions on the same database destroy each other's
# data mid-test (2026-11-17: 6 U6/U8 tests failed with 422 / 409 / missing ids that way). A session-level Postgres advisory
# lock lets only one session in; a second one stops at once instead of corrupting the first. The lock dies with its
# connection, so a killed run never leaves it behind. Needs a session-mode connection (Supabase session pooler, local DB).
_SUITE_LOCK_KEY = 0x56485253   # "VHRS"


@pytest.fixture(scope="session", autouse=True)
def _db_clean():
    if os.environ.get("VHRS_TEST_RUNNER_LOCK") == "1":     # scripts/run_tests_sharded.py holds the suite lock for its shards
        _cleanup()
        yield
        _cleanup()
        return
    # its own connection, outside the pool: held for the whole session, it must not take the pool's only place
    lock_engine = create_engine(get_settings().sqlalchemy_url, poolclass=NullPool)
    lock = lock_engine.connect()
    if not lock.execute(text("select pg_try_advisory_lock(:k)"), {"k": _SUITE_LOCK_KEY}).scalar():
        lock.close()
        pytest.exit("Another pytest session is already running on this database; wait for it to finish "
                    "(two sessions delete each other's pytest_ data).", returncode=3)
    lock.commit()
    space = db_room.room(lock)                             # never push the shared pooler over its limit (tests/db_room.py)
    need = get_settings().db_pool_size + 1                 # the pooled connection(s) and one overflow
    if space is not None and space[1] < need:
        lock.close()
        pytest.exit(db_room.full_message(space[0], need), returncode=4)
    lock.commit()
    try:
        _cleanup()
        yield
        _cleanup()
    finally:
        # 2026-11-19: Supabase closed this connection after ~5 h idle and the unlock raised a teardown ERROR on the last
        # test of an otherwise green run. A dead connection has already released its session lock, so ignore that.
        try:
            lock.execute(text("select pg_advisory_unlock(:k)"), {"k": _SUITE_LOCK_KEY})
        except OperationalError:
            pass
        finally:
            lock.close()
            lock_engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _switches_in_memory():
    """Runtime switches (Admin -> System) are read from an empty in-memory store while the suite runs, so every test sees the
    environment's defaults. 2026-12-03: an admin turned `motion_validation_required` on in the shared database (2026-11-29) and
    91 tests that calibrate without the motion block failed with SIMULATION_FAILED. Tests that need overrides still swap in
    their own MemoryStore; `test_runtime_switches.py` checks DbStore on a prefix no server reads."""
    from app.core import runtime_switches as rs
    old = rs.use_store(rs.MemoryStore())
    yield
    rs.use_store(old)


@pytest.fixture(scope="session", autouse=True)
def _all_order_types_open(_db_clean):
    """The seed restricts customers to OT-1/OT-3 (LI-10); tests exercise every type, so the restriction is
    lifted while the suite runs and put back afterwards. Under scripts/run_tests_sharded.py the runner does it once for all
    shards (VHRS_TEST_ORDER_TYPES_OPEN=1), since one shard putting it back would close it under the others."""
    # AI-10 (audit 2026-11-27): the database row is no longer removed. Removing it opened OT-2 to the REAL customers of the
    # database for the whole run, and a killed run left it open. Only this process is told to accept every type.
    from app.domain import order_types
    order_types.override_for_this_process(("OT1_COPY_RESTORE", "OT2_LEARNED_STYLE", "OT3_TEMPLATE"))
    yield
    order_types.override_for_this_process(None)


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    from app.core.ratelimit import limiter
    limiter.reset()
    yield


@pytest.fixture(autouse=True)
def _no_real_provider_credentials(monkeypatch):
    """The tests must never reach a real payment gateway or carrier. `BE/.env` may hold real keys (payOS, VNPay sandbox...): without
    this, a test that expects "not configured" would call the real API (a payOS test once created a real payment link), and the
    gateway-list tests would depend on whoever runs them. Tests that need a provider switch it on explicitly or use test doubles."""
    from app.core.config import get_settings
    s = get_settings()
    for name in ("payos_client_id", "payos_api_key", "payos_checksum_key", "vnpay_tmn_code", "vnpay_hash_secret",
                 "momo_partner_code", "momo_access_key", "momo_secret_key", "ghn_token", "ghn_shop_id", "carrier_webhook_secret"):
        monkeypatch.setattr(s, name, None)
    # e-mail: never reach a real SMTP server (alerts go to every active Manager, and the database holds real people)
    for name in ("smtp_host", "smtp_user", "smtp_password", "smtp_from"):
        monkeypatch.setattr(s, name, None)
    # U5: never call a real LLM (BE/.env may hold a Gemini / Claude / OpenAI key); assistant tests use scripted providers
    for name in ("anthropic_api_key", "openai_api_key", "gemini_api_key"):
        monkeypatch.setattr(s, name, None)
    # D01: test payments are off by default (a real deployment refuses them); this suite pays with the mock gateway everywhere.
    # tests/test_audit_payments.py switches it off to check the refusal.
    monkeypatch.setattr(s, "allow_test_payments", True)
    # test accounts have no phone: without this every sign-in adds an "add your phone" notification and the tests that
    # count notifications would depend on it. tests/test_phone_reminders.py switches it on.
    monkeypatch.setattr(s, "phone_reminders_enabled", False)
    # Firebase phone proofs: never fetch Google's certificates from a test (tests/test_firebase_phone.py uses its own key)
    monkeypatch.setattr(s, "firebase_project_id", None)
    # stroke order (2026-12-23): on by default, but no sketch of the suite may become a job a real GPU machine takes, and no
    # finalize may wait for one. tests/test_writing_order.py sets a key and its own model revision.
    monkeypatch.setattr(s, "stroke_worker_key", None)
    from app.integrations.mailer import ConsoleMailer
    ConsoleMailer.outbox.clear()
    # the notification stream would otherwise stay open for 30 minutes (TestClient reads the whole body)
    from app.api.v1 import notifications as notification_api
    monkeypatch.setattr(notification_api, "MAX_STREAM_S", 0.5)
    monkeypatch.setattr(notification_api, "HEARTBEAT_S", 0.2)


@pytest.fixture(autouse=True)
def _wide_ai_limits(request, monkeypatch):
    """The AI caps are small on purpose since 2026-12-09 (20 messages a customer, 300 model calls and 50 photos a day, a
    30 USD budget): the suite makes more scripted "calls" than that in one day, and on the shared database real spending
    could close the AI under a test. So every test runs with wide caps and no cost limit, unless it is marked
    `real_ai_limits` or sets its own (tests/test_ai_usage.py)."""
    if request.node.get_closest_marker("real_ai_limits"):
        yield
        return
    from app.services import htr_hints, photo_ai, quality_ai
    from app.services.ai import assistant, usage
    monkeypatch.setitem(assistant.SETTINGS_DEFAULTS, "ai_daily_messages_per_customer", 100)
    monkeypatch.setitem(assistant.SETTINGS_DEFAULTS, "ai_daily_model_calls", 1_000_000)
    for defaults in (htr_hints.SETTINGS_DEFAULTS, photo_ai.DEFAULTS, quality_ai.DEFAULTS):
        monkeypatch.setitem(defaults, "htr_daily_pages", 1_000_000)
    monkeypatch.setitem(usage.DEFAULTS, "ai_budget_usd_total", 0)
    monkeypatch.setitem(usage.DEFAULTS, "ai_daily_cost_cap_cents", 0)
    yield


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@functools.lru_cache
def _password_hash(password: str) -> str:
    """bcrypt once per password per session (a fresh hash per account cost ~110 ms each, docs/TEST_SPEEDUP_PLAN.md)."""
    return hash_password(password)


def make_account(role: str = "CUSTOMER", password: str = PASSWORD) -> str:
    email = fresh_email()
    with get_engine().begin() as c:
        c.execute(text("insert into accounts (role_id, email, password_hash, full_name) values (:r,:e,:h,:n)"),
                  {"r": ROLE_ID[role], "e": email, "h": _password_hash(password), "n": f"Test {role}"})
    return email


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def auth(client: TestClient, role: str) -> dict[str, str]:
    email = make_account(role)
    return {"Authorization": f"Bearer {login(client, email)['access_token']}"}


@pytest.fixture
def mailbox():
    ConsoleMailer.outbox.clear()
    return ConsoleMailer.outbox


# ---------------------------------------------------------------------------------------------- the robot's agent
_RUN_AGENT_KEYS: dict[tuple[int, int], str] = {}


def agent_h(jid: int | None = None, *, run: str | None = None) -> dict[str, str]:
    """The Authorization header of the Robot Agent of this job's (or this run's) robot.

    L2 (audit review 2026-11-28): a robot run is opened and closed by the agent with its own key, never with a person's
    login. The tests play the agent: a SESSION key of the job's technician for the job's robot, written straight into the
    table (a key that was used before, so it does not look like another app taking the robot over)."""
    import secrets

    from app.services.robot_link import AGENT_KEY_PREFIX, hash_key
    with get_engine().begin() as c:
        if jid is None:
            jid = c.execute(text("select job_id from robot_runs where run_id = :r"), {"r": run}).scalar()
        row = c.execute(text("select robot_id, technician_id from production_jobs where id = :j"), {"j": jid}).first()
        assert row is not None and row[0] is not None, f"job {jid} has no robot yet"
        who = (int(row[0]), int(row[1]))
        key = _RUN_AGENT_KEYS.get(who)
        alive = key is not None and c.execute(text(
            "select 1 from robot_agents where key_hash = :h and revoked_at is null and expires_at > now()"), {"h": hash_key(key)}).scalar()
        if not alive:
            key = AGENT_KEY_PREFIX + secrets.token_urlsafe(32)
            c.execute(text("""insert into robot_agents (robot_id, key_hash, key_prefix, created_by, kind, account_id, instance_id,
                                                        expires_at, last_seen_at)
                              values (:r, :h, :p, :a, 'SESSION', :a, 'pytest-run-reporter', now() + interval '1 day', now())"""),
                      {"r": who[0], "h": hash_key(key), "p": key[:12], "a": who[1]})
            _RUN_AGENT_KEYS[who] = key
    return {"Authorization": "Bearer " + key}
