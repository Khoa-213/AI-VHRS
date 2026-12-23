"""Authentication / authorization dependencies (FR-03, NFR-08)."""
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.net import resolve_client_ip
from app.core.errors import AppError
from app.db.session import get_session
from app.models.account import Account, AccountStatus, RoleCode
from app.repositories.sessions import SessionRepository

# tokenUrl powers the "Authorize" form in Swagger UI (username = email).
_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)
# scope="function": the transaction is committed BEFORE the answer leaves. FastAPI's default ("request", since 0.118) runs
# the code after `yield` once the answer is already sent, so a client could act on data nobody can read yet: the call right
# after a sign-in was refused with 401 (CI 2026-12-22), and a commit that failed had already been answered with 200.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]


@dataclass(frozen=True)
class Principal:
    account: Account
    session_id: uuid.UUID
    agent_robot_id: int | None = None       # set when the request was made with a Robot Agent key: the robot that key belongs to


_JOB_IN_PATH = re.compile(r"/technician/jobs/(\d+)")
_RUN_IN_PATH = re.compile(r"/technician/runs/([^/]+)$")
# SR-05 (audit 2026-11-27): an agent key opened almost every /technician route, so a leaked key could end a job, report an
# incident or submit photos in the technician's name. These are the calls the Robot Agent really makes
# (robot_agent/vhrs_agent/bridge.py); the key opens nothing else.
_AGENT_ROUTES = (
    ("GET", re.compile(r"/technician/jobs/\d+$")),
    ("GET", re.compile(r"/technician/jobs/\d+/package$")),
    ("POST", re.compile(r"/technician/jobs/\d+/(calibration|simulation|events|runs)$")),
    ("PATCH", re.compile(r"/technician/runs/[^/]+$")),
    ("POST", re.compile(r"/technician/jobs/\d+/(runs|pen-moves)/backfill$")),
    ("POST", re.compile(r"/technician/alerts$")),
    ("PUT", re.compile(r"/technician/robots/\d+/heartbeat$")),
)
AGENT_SESSION = uuid.UUID(int=0)       # marks a request made by a Robot Agent acting for the technician of its live job


def _agent_principal(session: Session, token: str, request: Request) -> Principal:
    """A Robot Agent key opens ONLY the technician routes, as the technician who holds the live job on the agent's robot."""
    from app.services.robot_link import agent_identity, technician_for_agent   # late import: services import deps indirectly
    path = request.url.path
    if "/technician/" not in path or "/robot-commands" in path or "/agent-session" in path:
        raise AppError(401, "INVALID_AGENT_KEY", "Khoá agent chỉ dùng cho API kỹ thuật viên.")
    if not any(request.method == method and rx.search(path) for method, rx in _AGENT_ROUTES):
        raise AppError(403, "AGENT_ROUTE_NOT_ALLOWED", "Khoá agent không dùng được cho thao tác này: việc này do kỹ thuật viên làm "
                       "bằng tài khoản của mình.")
    ident = agent_identity(session, token)
    m = _JOB_IN_PATH.search(path)
    acc = _technician_of_run(session, ident, _RUN_IN_PATH.search(path))
    if acc is None:
        acc = _technician_of_backfill(session, ident, _BACKFILL_IN_PATH.search(path))
    if acc is None:
        acc = technician_for_agent(session, ident.robot_id, int(m.group(1)) if m else None, ident.account_id)
    # TP-06: the agent acts AS this technician, so it must stop working the moment the account does (locked, disabled).
    if (acc is None or acc.status != AccountStatus.ACTIVE
            or (acc.locked_until and acc.locked_until > datetime.now(timezone.utc))):
        raise AppError(401, "AGENT_ACCOUNT_INACTIVE", "Tài khoản kỹ thuật viên của job này đã bị khoá hoặc vô hiệu hoá.")
    return Principal(account=acc, session_id=AGENT_SESSION, agent_robot_id=ident.robot_id)


_BACKFILL_IN_PATH = re.compile(r"/technician/jobs/(\d+)/(runs|pen-moves)/backfill$")


def _technician_of_backfill(session: Session, ident, match) -> Account | None:
    """A run recorded only on the workstation, sent later (2026-11-30): its job has usually finished since, so the "live job"
    rule cannot apply. The agent may send it for a job of ITS robot only; a session key still acts only for its own technician."""
    if match is None:
        return None
    from app.models.ops import ProductionJob
    job = session.get(ProductionJob, int(match.group(1)))
    if job is None or job.robot_id != ident.robot_id or (ident.account_id is not None and job.technician_id != ident.account_id):
        return None
    return session.get(Account, job.technician_id)


def _technician_of_run(session: Session, ident, match) -> Account | None:
    """Reporting how a run ended (`PATCH /technician/runs/{run_id}`): the agent of the robot the run ran on may always do
    that, whatever became of the job since (finished by a Manager's override, failed, cancelled). Otherwise a result that
    arrives late was refused at the door as "no active job" and the agent kept it for ever. A session key still acts only
    for its own technician. None = not that route, or not this agent's run: the usual rule decides."""
    if match is None:
        return None
    from app.models.ops import ProductionJob, RobotRun
    row = session.execute(select(ProductionJob.technician_id).join(RobotRun, RobotRun.job_id == ProductionJob.id).where(
        RobotRun.run_id == match.group(1), RobotRun.robot_id == ident.robot_id)).first()
    if row is None or (ident.account_id is not None and row[0] != ident.account_id):
        return None
    return session.get(Account, row[0])


def current_principal(request: Request, session: SessionDep, token: Annotated[str | None, Depends(_oauth2)]) -> Principal:
    if token is None:
        raise AppError(401, "NOT_AUTHENTICATED", "Vui lòng đăng nhập.")
    if token.startswith("vhrs_ak_"):
        return _agent_principal(session, token, request)
    payload = security.decode_token(token, security.ACCESS)
    try:
        sid = uuid.UUID(str(payload.get("sid")))
    except ValueError as exc:
        raise AppError(401, "NOT_AUTHENTICATED", "Phiên đăng nhập không còn hiệu lực.") from exc
    # Re-read from DB each request so logout, lock and role changes take effect immediately (account + session: one query).
    acc = SessionRepository(session).active_account(sid, int(payload["sub"]))
    if (acc is None or acc.status != AccountStatus.ACTIVE
            or (acc.locked_until and acc.locked_until > datetime.now(timezone.utc))):
        raise AppError(401, "NOT_AUTHENTICATED", "Phiên đăng nhập không còn hiệu lực.")
    _maintenance_gate(request, acc)
    _password_change_gate(request, acc)
    return Principal(account=acc, session_id=sid)


# 0042 (2026-11-30): an account whose password the Admin chose may only do this until it changes the password
_PASSWORD_CHANGE_OPEN = {("POST", "/api/v1/me/change-password"), ("GET", "/api/v1/me")}


def _password_change_gate(request: Request, acc: Account) -> None:
    if not getattr(acc, "must_change_password", False):
        return
    path = request.url.path.rstrip("/")
    if path.startswith("/api/v1/auth/") or (request.method, path) in _PASSWORD_CHANGE_OPEN:
        return
    # Fable review 2026-11-30: an Admin may reset a technician's password in the middle of a run; PAUSE / STOP and watching
    # the arm must still work until the password is changed (a run command other than a halt is refused by the route below)
    if acc.role.code in (RoleCode.TECHNICAL_STAFF.value, RoleCode.MANAGER.value) and _halts_or_watches(request):
        if request.method == "POST" and any(r.match(request.url.path) for r in _HALT_ROUTES):
            request.state.password_hold = True
        return
    raise AppError(403, "PASSWORD_CHANGE_REQUIRED", "Bạn cần đổi mật khẩu do Admin cấp trước khi dùng hệ thống.",
                   {"change_password": "/api/v1/me/change-password"})


MAINTENANCE_DEFAULT = "Hệ thống đang bảo trì. Vui lòng quay lại sau."
_MAINTENANCE_OPEN = ("/api/v1/auth/",)        # signing out (and the token refresh) must keep working
# Audit FU-01 (2026-11-30): halting a robot never waits for the maintenance to end. These routes create a robot command (the
# kind is only known from the body, so the route itself refuses everything but PAUSE / STOP: `maintenance_allows`) or read
# one back to see that the robot stopped.
_HALT_ROUTES = (re.compile(r"^/api/v1/technician/robot-commands/?$"),
                re.compile(r"^/api/v1/manager/robots/\d+/robot-commands/?$"))
_HALT_READ = re.compile(r"^/api/v1/technician/robot-commands/[^/]+/?$")
# Audit FU-11: watching the robots and answering their alerts never waits either. The desktop app's "press the E-Stop now"
# takeover reads /technician/robot-status; the live view, the 3D scene and the alert list show what the arm is doing.
_WATCH_ROUTES = (
    ("GET", re.compile(r"^/api/v1/(technician|manager)/robot-status/?$")),
    ("GET", re.compile(r"^/api/v1/technician/robots/?$")),
    ("GET", re.compile(r"^/api/v1/(technician|manager)/robots/\d+/(live|scene)/?$")),
    ("POST", re.compile(r"^/api/v1/(technician|manager)/robots/\d+/view-ticket/?$")),
    ("GET", re.compile(r"^/api/v1/(technician|manager)/alerts/?$")),
    ("POST", re.compile(r"^/api/v1/technician/alerts/?$")),
    ("POST", re.compile(r"^/api/v1/(technician|manager)/alerts/\d+/(ack|resolve)/?$")),
    ("GET", re.compile(r"^/api/v1/technician/jobs/\d+/robot-commands/?$")),
    # Fable review 2026-11-30: the desktop app renews the agent's session key every 3 h (it lives 4 h). Refused during a long
    # maintenance window, the agent went offline and a STOP then failed with AGENT_OFFLINE.
    ("POST", re.compile(r"^/api/v1/technician/robots/\d+/agent-session/?$")),
)


def _halts_or_watches(request: Request) -> bool:
    """A route that halts a robot, reads a halt back, or watches a robot and its alerts (FU-01, FU-11)."""
    path, method = request.url.path, request.method
    return ((method == "POST" and any(r.match(path) for r in _HALT_ROUTES)) or (method == "GET" and bool(_HALT_READ.match(path)))
            or any(method == m and r.match(path) for m, r in _WATCH_ROUTES))


def _maintenance_gate(request: Request, acc: Account) -> None:
    """The Admin's maintenance switch (2026-11-30): `customers` keeps signed-in customers out, `all` everyone but the Admins.

    Checked here, where the account is known, so it covers every signed-in route at once. Never kept out: the Admin, a robot
    agent (its key does not come through here: a robot in the middle of a page must be able to report), anything without a
    sign-in (payment and carrier callbacks, the public catalogue, signing in itself), the auth routes, and a Technical Staff
    or Manager halting a robot (PAUSE / STOP, audit FU-01) or watching it and answering its alerts (audit FU-11)."""
    from app.core import runtime_switches
    mode = runtime_switches.value("maintenance_mode")
    if mode not in ("customers", "all"):
        return
    role = acc.role.code
    if role == RoleCode.ADMIN.value or (mode == "customers" and role != RoleCode.CUSTOMER.value):
        return
    path = request.url.path
    if path.startswith(_MAINTENANCE_OPEN):
        return
    if getattr(acc, "must_change_password", False) and (request.method, path.rstrip("/")) in _PASSWORD_CHANGE_OPEN:
        return                                      # an Admin-set password can still be changed during the maintenance
    note = runtime_switches.value("maintenance_message")
    if role in (RoleCode.TECHNICAL_STAFF.value, RoleCode.MANAGER.value):
        if request.method == "POST" and any(r.match(path) for r in _HALT_ROUTES):
            request.state.maintenance = {"scope": mode, "note": note}       # the route lets only PAUSE / STOP through
            return
        if request.method == "GET" and _HALT_READ.match(path):
            return
        if any(request.method == m and r.match(path) for m, r in _WATCH_ROUTES):
            return
    raise AppError(503, "MAINTENANCE", note or MAINTENANCE_DEFAULT, {"scope": mode, "note": note})


def maintenance_allows(request: Request, kind: str) -> None:
    """The second half of the FU-01 gate, in the command routes: during maintenance only a halt (PAUSE / STOP) goes through."""
    held = getattr(request.state, "maintenance", None)
    if held is not None and kind not in ("PAUSE", "STOP"):
        raise AppError(503, "MAINTENANCE", held["note"] or MAINTENANCE_DEFAULT,
                       {**held, "allowed": ["PAUSE", "STOP"]})
    if getattr(request.state, "password_hold", False) and kind not in ("PAUSE", "STOP"):
        raise AppError(403, "PASSWORD_CHANGE_REQUIRED", "Bạn cần đổi mật khẩu do Admin cấp trước khi dùng hệ thống.",
                       {"change_password": "/api/v1/me/change-password", "allowed": ["PAUSE", "STOP"]})


PrincipalDep = Annotated[Principal, Depends(current_principal)]


def current_account(principal: PrincipalDep) -> Account:
    return principal.account


CurrentAccount = Annotated[Account, Depends(current_account)]


def require_roles(*codes: str) -> Callable[[Account], Account]:
    def checker(acc: CurrentAccount) -> Account:
        if acc.role.code not in codes:
            raise AppError(403, "FORBIDDEN", "Bạn không có quyền thực hiện thao tác này.")
        return acc
    return checker


async def raw_body(request: Request) -> bytes:
    """The request body, read on the event loop (AR-02).

    A webhook needs the raw bytes (signature) or the parsed JSON, and reading them is the only thing that must be awaited.
    The handler itself is a plain `def`, so FastAPI runs it in the thread pool: the synchronous database work (row locks
    included) no longer stops the one event loop, and with it every other request, while a callback is being processed."""
    return await request.body()


RawBody = Annotated[bytes, Depends(raw_body)]


def client_ip(request: Request) -> str | None:
    """Peer address for audit_logs.ip_address (INET); None when it is not a literal IP."""
    return resolve_client_ip(request)
