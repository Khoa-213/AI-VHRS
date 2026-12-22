"""The Robot Agent as a network service: every action (see the robot in 3D, load a job, check, rehearse, run, pause, stop) is an HTTP call.

Meant to run on the workstation (or, for SIM only, on any machine) and be used from other computers on the LAN with just a browser or any
HTTP client. People log in with their NORMAL system account: the agent checks the bearer token against the backend (`GET /api/v1/me`)
and uses the role the backend reports. Nothing is trusted from the client.

  view       Technical Staff, Manager      state, 3D data, WebSocket
  control    Technical Staff, Manager      pause, resume, stop (software stop only; never a substitute for the physical E-Stop)
  operate    Technical Staff               load / check / dry-run / run a job, confirm a paper change, identify the robot

Running the REAL robot through the API needs three independent things, so a remote caller can never start it alone:
  1. the agent was started with "real" in `modes` (only on the workstation wired to the robot);
  2. REAL was enabled for THAT job for a limited time (an expiring file), at the workstation only: the desktop screen's button
     (`POST /api/jobs/{id}/real-enable`, the technician who loaded the job, no typed YES: owner decision 2026-11-26 c1; the button
     first checks the real robot read-only and refuses with ROBOT_UNREACHABLE when it does not answer) or the CLI
     `python -m vhrs_agent.cli real-enable --job N --minutes M`. No backend command can set it;
  3. the caller sends the plan-bound authorization token (see runner.authorization_token) AND the job passes the dry-run requirement.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
import numpy as np
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.requests import HTTPConnection

from app.services.motion.frame import build_frame, sheet_mismatch, sheet_mismatch_text
from app.services.motion.plan import MotionConfig
from app.services.motion.validate import Workspace, validate

from vhrs_agent import __version__
from vhrs_agent.bridge import BackendBridge, BridgeError
from vhrs_agent.gripper import ForceLimits, GripperPort, SimGripper
from vhrs_agent.backfill import Backfill
from vhrs_agent.ops import CloseOutbox, OpsReporter
from vhrs_agent.port import CommunicationLost, Control, Mode, RobotError, RobotPort, StopRequested
from vhrs_agent.runner import authorization_token, JobRunner, plan_digest, RunRefused, StationLimits, Watchdogs
from vhrs_agent.sim import MockRobot, SimRobot
from vhrs_agent.viewer import ViewerHub, create_app

ROLE_VIEW = {"TECHNICAL_STAFF", "MANAGER"}
ROLE_CONTROL = {"TECHNICAL_STAFF", "MANAGER"}
ROLE_OPERATE = {"TECHNICAL_STAFF"}
# "resume" (resume, paper changed) puts the arm back in motion: the technician only (a Manager may watch and halt, as on the
# backend), and for a REAL run only from this computer (D03 / 1a).
LEVEL_ROLES = {"view": ROLE_VIEW, "control": ROLE_CONTROL, "operate": ROLE_OPERATE, "resume": ROLE_OPERATE}
REAL_ENABLE_MAX_MINUTES = 120
# Refusals from a robot that DID answer (or from agent.json itself): wrong tool slot, work object, model, controller line, TCP,
# missing settings. Shown as ROBOT_CONFIG_MISMATCH, not as a lost connection, so the operator fixes the setup instead of the cable.
ROBOT_CONFIG_CODES = frozenset({"TOOL_MISMATCH", "WOBJ_MISMATCH", "WRONG_ROBOT", "CONTROLLER_UNSUPPORTED", "TCP_OFFSET_MISMATCH",
                                "TCP_CHANGED_ON_CONTROLLER", "INVALID_CONFIG", "UNCONFIGURED", "SDK_MISSING"})
REAL_ENABLE_FILE = "REAL_ENABLED.json"


def _utc(value: Any) -> datetime | None:
    """An ISO time (backend `created_at`, the desktop app's `set_at`) as an aware UTC datetime; a naive one is UTC; junk is None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
LOOPBACK = ("127.0.0.1", "::1", "localhost")       # callers on this computer (D03 / 1a)
FORWARDED = ("x-forwarded-for", "forwarded", "x-real-ip")


def at_workstation(conn: HTTPConnection) -> bool:
    """The caller sits at this computer. A reverse proxy on this computer (TLS in front of the agent) makes every caller look
    local, so a request that carries a forwarding header is never counted as local."""
    host = conn.client.host if conn.client else ""
    return host in LOOPBACK and not any(h in conn.headers for h in FORWARDED)


def host_allowed(host_header: str | None, extra: list[str] | tuple[str, ...] = ()) -> bool:
    """Audit FU-09 (2026-11-30), DNS rebinding: a web page on another site can make the browser send requests to this console
    under the page's own host name. The console answers only to localhost, a bare IP address (127.0.0.1, or the workstation's
    LAN address when it is opened for the LAN) and the names listed in `allowed_hosts`."""
    import ipaddress
    if not host_header:
        return False
    name = host_header.strip().lower()
    if name.startswith("["):                                   # [::1]:8765
        name = name[1:name.find("]")] if "]" in name else name[1:]
    elif name.count(":") == 1:
        name = name.split(":", 1)[0]
    name = name.rstrip(".")
    if name == "localhost" or name in {h.strip().lower().rstrip(".") for h in extra}:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


# ---------------------------------------------------------------------------------------------- configuration
@dataclass
class ServerConfig:
    backend_url: str
    host: str = "127.0.0.1"
    port: int = 8765
    modes: tuple[str, ...] = ("mock", "sim")             # add "real" only on the workstation wired to the robot
    run_dir: Path = Path("runs")
    sim: dict[str, Any] = field(default_factory=lambda: {"tool_offset_mm": 250.0, "table_z_mm": 19.0,
                                                         "start_mm": [-350.0, 0.0, 80.0], "speed_factor": 1.0, "yaw_deg": 0.0})
    fairino: dict[str, Any] | None = None                # {ip, tool_id, orientation_deg[3], servo_cmd_period_s, tcp_offset_mm?}
    watchdogs: dict[str, float] | None = None
    gripper_port: str | None = None                       # COMx of the ESP32 Hall module; "sim:<scenario>" = a pretend device (never for REAL)
    gripper_device_id: str | None = None                  # the ESP32 this workstation expects ("esp32-XXXXXX"); another device on the port is refused
    gripper_calibration_file: str = "gripper_calibration.json"   # Hall -> N profile measured on THIS gripper (next to agent.json)
    gripper_threshold_file: str = "gripper_threshold.json"       # warning / stop levels of the raw signal, used when there is no N profile
    force_relay: bool = True                              # send a copy of the Hall signal to the backend over WebSocket (display for the Manager; never part of the stop rules)
    force_relay_hz: float = 20.0                          # samples a second sent up (the sensor's own rate stays local)
    record_force: bool = False                            # keep every force sample of a writing run as CSV under runs/ (research)
    cors_origins: list[str] = field(default_factory=list)
    tls_certfile: str | None = None
    tls_keyfile: str | None = None
    auth_cache_seconds: float = 30.0
    agent_key: str | None = None                          # per-robot key issued by a Manager; VHRS_AGENT_KEY in the environment wins
    link_loss_grace_s: float = 6.0                        # POLICY default (not a physical value): quiet this long during a write = link lost
    sync_idle_s: float = 1.0
    sync_active_s: float = 0.25
    start_point_mm: list[float] | None = None            # the fixed point the pen returns to (x, y, z in the robot base frame, mm); None = computed from the sheet
    unsensed_gripper: bool = False                        # the owner accepts REAL writing with a plain spring gripper (no force sensor); never a default
    robot_id: int | None = None                           # which robot this workstation drives (session login; needed when the technician has several)
    lan_server: bool = True                               # false: only the outbound link, no local web console / LAN API
    production_public_keys: dict[str, str] | None = None  # U1: {key_id: base64 Ed25519 public key} of the backend (scripts/production_key.py public)
    require_signed_packages: bool = False                 # U1: refuse packages without a signed snapshot (after the legacy jobs are done)
    station_limits: dict[str, float] | None = None        # RB-02: {z_floor_mm, max_press_mm} of THIS workstation; REAL refuses without them
    allowed_hosts: list[str] = field(default_factory=list)   # FU-09: host names (besides localhost and IP addresses) this console answers to
    config_path: Path | None = None                       # the agent.json this config came from: station_limits are read again from it

    @classmethod
    def from_file(cls, path: str | Path) -> "ServerConfig":
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))      # Notepad may add a BOM
        raw = {k: v for k, v in raw.items() if not k.startswith("_")}
        raw["run_dir"] = Path(raw.get("run_dir", "runs"))
        raw["modes"] = tuple(raw.get("modes", ("mock", "sim")))
        raw["config_path"] = Path(path)
        return cls(**raw)


@dataclass
class JobCtx:
    job_id: int
    owner_id: int
    robot_id: int
    pages: list
    package_hash: str
    probes: list
    cfg: MotionConfig
    ws: Workspace
    limits: ForceLimits
    pen_name: str | None
    summary: dict[str, Any]
    loaded_at: float = field(default_factory=time.time)
    calibrated_at: str | None = None       # created_at of the job's calibration (B, 2026-12-08: refused for REAL if older than the TCP)


@dataclass
class Session:
    access: str
    refresh: str | None = None
    obtained: float = field(default_factory=time.monotonic)


class Body(BaseModel):
    model_config = {"extra": "forbid"}


class LoginIn(Body):
    email: str
    password: str = Field(min_length=1, max_length=72)


class ScreenLoginIn(Body):
    code: str = Field(min_length=16, max_length=128)


class ModeIn(Body):
    mode: str = Field(default="sim", pattern="^(mock|sim|real)$")


class TcpSolveIn(Body):
    flange_poses: list[list[float]] = Field(min_length=1, max_length=30)


class TcpWriteIn(Body):
    slot: int = Field(ge=1, le=14)
    xyz_mm: list[float] = Field(min_length=3, max_length=3)
    load_num: int = Field(default=2, ge=0, le=19)
    solve: dict[str, Any] | None = None             # the tcp-solve report, kept in the history file


class TcpRestoreIn(Body):
    entry: str = Field(pattern=r"^[0-9TZ_-]+_slot[0-9]{1,2}\.json$")


class RunIn(Body):
    mode: str = Field(default="sim", pattern="^(mock|sim|real)$")
    authorization: str | None = Field(default=None, max_length=200)
    resume_from: int | None = Field(default=None, ge=0)
    confirm_unknown: bool = False
    restart: bool = Field(default=False, description="Viết lại từ nét đầu trên tờ giấy MỚI sau khi một lần chạy dừng dở")
    speed: float | None = Field(default=None, gt=0, le=1000, description="SIM only: simulation speed factor (1 = real time)")


class HallLevelIn(BaseModel):
    force_n: float = Field(gt=0, le=20, description="Lực tham chiếu đọc trên thiết bị đo (N)")
    direction: str = Field(default="load", pattern="^(load|unload)$")
    check: bool = Field(default=False, description="true = điểm kiểm tra độc lập, không dùng để dựng bảng")


class HallSaveIn(BaseModel):
    sensor_model: str = Field(default="KY-035 (49E) + ADS1115", max_length=80)
    gripper_id: str | None = Field(default=None, max_length=80)
    reference: str = Field(min_length=3, max_length=200, description="Thiết bị đo lực tham chiếu đã dùng (model, độ phân giải)")
    note: str | None = Field(default=None, max_length=500)


class RealEnableIn(Body):
    minutes: int = Field(default=30, ge=1, le=REAL_ENABLE_MAX_MINUTES)
    waive_dry_run: bool = False
    confirm_waive: str | None = Field(default=None, max_length=20, description="SKIP-DRY-RUN when waive_dry_run is true")


class ConfirmIn(Body):
    confirm: str = Field(max_length=20)


class DryRunIn(Body):
    mode: str = Field(default="sim", pattern="^(mock|sim|real)$")
    authorization: str | None = Field(default=None, max_length=200)
    speed: float | None = Field(default=None, gt=0, le=1000)


class AlignIn(Body):
    mode: str = Field(default="sim", pattern="^(mock|sim|real)$")
    authorization: str | None = Field(default=None, max_length=200)
    corner: str | None = Field(default=None, max_length=4, description="TL / TR / BL / BR: the pen-mount pose instead of the start point")


# ---------------------------------------------------------------------------------------------- the service
class AgentService:
    def __init__(self, cfg: ServerConfig, *, transport: httpx.BaseTransport | None = None,
                 downloader: Callable[[str], bytes] | None = None,
                 robot_factory: Callable[[str], RobotPort] | None = None,
                 gripper_factory: Callable[[str, JobCtx, Any], GripperPort | None] | None = None):
        self.cfg, self.transport, self.downloader = cfg, transport, downloader
        self.robot_factory, self.gripper_factory = robot_factory, gripper_factory
        self.hub = ViewerHub(guard=self.guard)
        self.jobs: dict[int, JobCtx] = {}
        self.sessions: dict[str, Session] = {}
        # (code, email, password) set by `serve` when the desktop app started this agent: the app opens the workstation
        # screen with that code so the technician signed in to the app is signed in to the screen too (no second login).
        self.screen_login: tuple[str, str, str, str | None] | None = None   # (code, email, password, the app's refresh token)
        self.screen_password_refused = False        # a refused password is never sent again: 5 refusals lock the account 15 min
        # Email of the technician whose session the backend link holds (desktop app start). Jobs that technician loaded from
        # the app arrive through the link (owner id 0); that technician may switch REAL on for them at this workstation.
        self.link_owner: str | None = None
        self._who: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._busy = False
        self.align_ctl: Control | None = None
        self.current: dict[str, Any] | None = None
        self.last: dict[str, Any] | None = None
        self._kin = None
        self.paper_event = threading.Event()
        self.hub.paper_confirmed = self.paper_event                              # POST /api/paper-changed releases the runner's wait
        cfg.run_dir.mkdir(parents=True, exist_ok=True)
        # A06: run results the backend has not received yet, kept across restarts. A run the previous process left open is
        # reported as UNKNOWN the first time the link works.
        self.closes = CloseOutbox(cfg.run_dir / "pending_closes.json")
        self.closes.recover()
        # 2026-11-30: real work the backend never heard of (a run whose opening did not reach it, a pen move made from this
        # computer's console), sent from the logs here when the link works; see vhrs_agent/backfill.py
        self.backfill = Backfill(cfg.run_dir)
        # L2: the backend takes a run's opening and closing from the agent's own key only, never from a person's login. The
        # backend link sets this (a Manager key, or the session key of the app that started the agent). Without a link the
        # agent cannot report runs: the simulator still runs, the REAL robot refuses to start (it needs the backend record).
        self.run_key: Callable[[], str] | None = None
        # The Hall sensor is opened once for the life of the agent (the screen shows it between runs, runs share it).
        self.hall: Any = None
        self.hall_session: Any = None                 # a calibration being measured (force_watch.CalibrationSession)
        self._hall_opener: Any = None                 # tests put a pretend device here
        self._hall_lock = threading.Lock()

    def flush_closes(self, token: "str | Callable[[], str]") -> int:
        """Send the run results that are still waiting. Called by the backend link after every successful sync."""
        if not self.closes.pending():
            return 0
        return self.closes.flush(self.bridge(token).close_run)

    def flush_backfill(self, token: "str | Callable[[], str]", force: bool = False) -> dict[str, int]:
        """Send what only the workstation's logs hold. Called by the backend link after a successful sync (rate-limited)."""
        return self.backfill.flush(self.bridge(token), force=force)

    # ---- backend
    def bridge(self, token: "str | Callable[[], str]") -> BackendBridge:
        return BackendBridge(self.cfg.backend_url, token, transport=self.transport, downloader=self.downloader,
                             public_keys=self.cfg.production_public_keys, require_signed=self.cfg.require_signed_packages)

    def identify(self, token: str) -> dict[str, Any]:
        key = hashlib.sha256(token.encode()).hexdigest()
        hit = self._who.get(key)
        if hit and time.monotonic() - hit[0] < self.cfg.auth_cache_seconds:
            return hit[1]
        try:
            me = self.bridge(token).root_req("GET", "/me")
        except BridgeError as exc:
            raise ApiError(401, "UNAUTHENTICATED", "Token không hợp lệ hoặc đã hết hạn: đăng nhập lại.") from exc
        except httpx.HTTPError as exc:
            raise ApiError(503, "BACKEND_UNREACHABLE", f"Không gọi được máy chủ: {exc}") from exc
        who = {"id": me["id"], "role": me["role"], "name": me.get("full_name", ""), "email": (me.get("email") or "").lower()}
        self._who[key] = (time.monotonic(), who)
        return who

    @staticmethod
    def token_of(conn: HTTPConnection) -> str:
        auth = conn.headers.get("authorization", "")
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else conn.query_params.get("token", "")
        if not tok:
            raise ApiError(401, "UNAUTHENTICATED", "Cần đăng nhập (Authorization: Bearer <token>).")
        return tok

    def guard(self, level: str, conn: HTTPConnection) -> None:
        who = self.identify(self.token_of(conn))
        if who["role"] not in LEVEL_ROLES.get(level, ROLE_OPERATE):
            raise ApiError(403, "FORBIDDEN", f"Vai trò {who['role']} không được phép ({level}).")
        if level == "resume" and (self.current or {}).get("mode") == "real" and not at_workstation(conn):
            raise ApiError(403, "REAL_ONLY_AT_WORKSTATION", "Robot thật chỉ được cho chạy tiếp từ chính máy trạm nối với robot.")
        conn.state.user = who

    def user(self, request: Request) -> dict[str, Any]:
        self.guard("operate", request)
        return request.state.user

    def provider(self, access: "str | Callable[[], str]") -> Callable[[], str]:
        """The token to use for this user's backend calls; refreshed (if we hold a refresh token) so a long run does not lose it.
        A callable (the link's current session key) is used as it is: it already renews itself."""
        if callable(access):
            return access
        sess = self.sessions.setdefault(hashlib.sha256(access.encode()).hexdigest(), Session(access))

        def current() -> str:
            if sess.refresh and time.monotonic() - sess.obtained > 20 * 60:
                try:
                    out = self.bridge(sess.access).root_req("POST", "/auth/refresh", auth=False, json={"refresh_token": sess.refresh})
                    sess.access, sess.refresh, sess.obtained = out["access_token"], out["refresh_token"], time.monotonic()
                except Exception:                                             # noqa: BLE001 - keep using the old token
                    pass
            return sess.access

        return current

    # ---- technician API proxy: the desktop screen is the technician's only workspace (owner 2026-11-26), it reaches the backend's
    # /technician/* through the agent with the person's own token, so the backend needs no CORS entry for the workstation.
    def proxy_technician(self, method: str, path: str, token: str, *, params: list[tuple[str, str]], content: bytes,
                         content_type: str | None) -> tuple[int, bytes, str]:
        headers = {"Authorization": f"Bearer {self.provider(token)()}"}
        if content_type:
            headers["Content-Type"] = content_type
        br = self.bridge(token)
        try:
            r = br.http.request(method, "/" + path.lstrip("/"), params=params, content=content or None, headers=headers, timeout=60.0)
        except httpx.HTTPError as exc:
            raise ApiError(503, "BACKEND_UNREACHABLE", f"Không gọi được máy chủ: {exc}") from exc
        return r.status_code, r.content, r.headers.get("content-type", "application/json")

    # ---- login proxy: the browser never needs the backend's CORS
    def login(self, email: str, password: str) -> dict[str, Any]:
        try:
            out = self.bridge("").root_req("POST", "/auth/login", auth=False, json={"email": email, "password": password})
        except BridgeError as exc:
            raise ApiError(exc.status, exc.code, "Đăng nhập thất bại.") from exc
        except httpx.HTTPError as exc:
            raise ApiError(503, "BACKEND_UNREACHABLE", f"Không gọi được máy chủ: {exc}") from exc
        return self._screen_session(out)

    def login_refresh(self, refresh_token: str) -> dict[str, Any]:
        """A screen session that continues the app's own login session (`/auth/refresh` keeps its id): no password sent."""
        try:
            out = self.bridge("").root_req("POST", "/auth/refresh", auth=False, json={"refresh_token": refresh_token})
        except BridgeError as exc:
            raise ApiError(exc.status, exc.code, "Phiên đăng nhập của ứng dụng không còn hiệu lực.") from exc
        except httpx.HTTPError as exc:
            raise ApiError(503, "BACKEND_UNREACHABLE", f"Không gọi được máy chủ: {exc}") from exc
        return self._screen_session(out)

    def _screen_session(self, out: dict[str, Any]) -> dict[str, Any]:
        role = out["account"]["role"]
        if role not in ROLE_VIEW:
            raise ApiError(403, "FORBIDDEN", "Chỉ Technical Staff và Manager dùng được bảng điều khiển robot.")
        self.sessions[hashlib.sha256(out["access_token"].encode()).hexdigest()] = Session(out["access_token"], out["refresh_token"])
        return {"access_token": out["access_token"], "role": role, "name": out["account"]["full_name"]}

    def login_with_code(self, code: str) -> dict[str, Any]:
        """The desktop app's one-step sign-in: the code it gave this agent at start, for the account it started it with."""
        sl = self.screen_login
        if sl is None or not hmac.compare_digest(code.encode(), sl[0].encode()):
            raise ApiError(401, "SCREEN_CODE_INVALID", "Mã đăng nhập từ ứng dụng không đúng: đăng nhập bằng tài khoản.")
        if sl[3]:                                   # the app's session first: no password on the wire, nothing to lock the account
            try:
                return self.login_refresh(sl[3])
            except ApiError as exc:
                if exc.status not in (401, 403):
                    raise
        if self.screen_password_refused:
            raise ApiError(401, "LOGIN_FAILED", "Mật khẩu ứng dụng đưa cho agent đã bị từ chối; agent không thử lại để tài khoản không "
                           "bị khoá. Đăng xuất, đăng nhập lại ứng dụng rồi khởi động lại agent.")
        try:
            return self.login(sl[1], sl[2])
        except ApiError as exc:
            if exc.status == 401:
                self.screen_password_refused = True
            raise

    # ---- robots
    def kin(self):
        if self._kin is None:
            from vhrs_agent.kinematics import FR3Kinematics
            self._kin = FR3Kinematics(tool_offset_mm=float(self.cfg.sim["tool_offset_mm"]), table_z_mm=self.cfg.sim.get("table_z_mm"))
        return self._kin

    def make_robot(self, mode: str, speed: float | None) -> RobotPort:
        if mode not in self.cfg.modes:
            raise ApiError(403, "MODE_DISABLED", f"Chế độ {mode.upper()} không được bật trên agent này.", {"enabled": list(self.cfg.modes)})
        if self.robot_factory is not None:
            return self.robot_factory(mode)
        sim = self.cfg.sim
        start = tuple(sim["start_mm"])
        sf = speed if speed is not None else sim.get("speed_factor", 1.0)
        if mode == "mock":
            return MockRobot(start)
        if mode == "sim":
            try:
                from vhrs_agent.sim_pybullet import PyBulletSimRobot
                return PyBulletSimRobot(self.kin(), start, speed_factor=sf, yaw_deg=float(sim.get("yaw_deg", 0.0)))
            except Exception:                                                 # noqa: BLE001 - no PyBullet or no model: timing model only
                return SimRobot(start, speed_factor=sf)
        from vhrs_agent.fairino_robot import FairinoConfig, FairinoRobot
        c = self.fairino_cfg()
        if not c:
            raise ApiError(409, "REAL_NOT_CONFIGURED", "Chưa cấu hình kết nối FAIRINO (ip, tool_id, orientation_deg, servo_cmd_period_s).")
        c["orientation_deg"] = tuple(c["orientation_deg"])
        return FairinoRobot(FairinoConfig(**c))

    def hall_station(self) -> Any:
        """The station's Hall sensor (None when no gripper_port is set). Opened on first use, then kept."""
        if not self.cfg.gripper_port:
            return None
        with self._hall_lock:
            if self.hall is None:
                from vhrs_agent.force_watch import HallStation
                base = self.cfg.config_path.parent if self.cfg.config_path else Path(".")
                self.hall = HallStation(self.cfg.gripper_port, profile_path=base / self.cfg.gripper_calibration_file,
                                        threshold_path=base / self.cfg.gripper_threshold_file,
                                        expected_device=self.cfg.gripper_device_id, opener=self._hall_opener)
                if self.cfg.force_relay and self.cfg.robot_id is not None and self.transport is None:
                    from vhrs_agent.force_relay import ForceRelay, ingest_url
                    self.hall.relay = ForceRelay(ingest_url(self.cfg.backend_url, self.cfg.robot_id),
                                                 lambda: self.run_key() if self.run_key else None, self.hall,
                                                 hz=self.cfg.force_relay_hz)
            return self.hall

    def make_gripper(self, mode: str, ctx: JobCtx, frame: Any) -> GripperPort | None:
        if self.gripper_factory is not None:
            return self.gripper_factory(mode, ctx, frame)
        if mode == "real":
            if not self.cfg.gripper_port:
                if self.cfg.unsensed_gripper:
                    return None                                               # explicit owner choice: no force sensing (see JobRunner.unsensed)
                raise ApiError(409, "GRIPPER_NOT_CONFIGURED", "Chưa cấu hình cổng serial của gripper (gripper_port). "
                               "Gripper thường không cảm biến: đặt \"unsensed_gripper\": true để tự chịu giám sát bằng E-Stop.")
            if self.cfg.gripper_port.startswith("sim:"):
                raise ApiError(409, "GRIPPER_SIMULATED", "gripper_port đang trỏ vào cảm biến mô phỏng (sim:...). Robot thật cần "
                               "cổng COM của ESP32 thật.")
            return self.hall_station().gripper                                # one reader for the whole agent; the runner never closes it

        def depth(p: np.ndarray) -> float:
            rel = np.asarray(p) - frame.origin
            return -(float(rel @ frame.normal) - float(frame.height(rel @ frame.x_axis, rel @ frame.y_axis)))

        return SimGripper(depth, float(ctx.cfg.spring_k_n_per_mm or 0.4), ctx.limits.f_hard, float(ctx.cfg.max_spring_travel_mm or 6.0))

    def _hold(self) -> None:
        """RB-05: take the agent for one robot operation. Checking `_busy` without the lock let a run start between the check and
        the work; the hub then pointed at the other operation's runner and STOP reached a robot that was not connected."""
        with self._lock:
            if self._busy:
                raise ApiError(409, "AGENT_BUSY", "Agent đang chạy một job.", self.current)
            self._busy = True

    def do_identify(self, mode: str) -> dict[str, Any]:
        self._hold()
        try:
            return self._identify(mode)
        finally:
            self._busy = False

    ORIENTATION_WARN_DEG = 3.0      # chosen, not measured: a position read with the pen turned further than this from the writing
                                    # direction is flagged (the reading is still returned)

    def _pen_direction(self, robot: Any) -> dict[str, Any]:
        """Owner 2026-12-08: paper corners are read with the pen however the technician holds it, but written (and dotted) at the
        fixed writing direction. When the tool point of the slot is not exactly the pen tip, a pen turned differently at each corner
        shifts each reading differently (A5 measured 151 mm wide on a 148 mm sheet). Returns the pen's direction now and its angle
        from `fairino.orientation_deg`, so the measure dialog can say so. Empty when the robot does not report a direction."""
        read = getattr(robot, "read_tcp_rpy", None)
        try:
            now = read() if read is not None else None
            want = (self.fairino_cfg() or {}).get("orientation_deg")
        except Exception:                                                     # noqa: BLE001  the position was read; the direction is extra
            return {}
        if now is None or len(now) != 3:
            return {}
        out: dict[str, Any] = {"tcp_rpy_deg": [round(float(v), 3) for v in now]}
        if want is not None and len(want) == 3:
            from vhrs_agent import datum
            r = datum.euler_to_matrix(*[float(v) for v in want]).T @ datum.euler_to_matrix(*[float(v) for v in now])
            off = math.degrees(math.acos(max(-1.0, min(1.0, (float(np.trace(r)) - 1.0) / 2.0))))
            out.update(writing_rpy_deg=[float(v) for v in want], orientation_off_deg=round(off, 2),
                       orientation_limit_deg=self.ORIENTATION_WARN_DEG, orientation_ok=bool(off <= self.ORIENTATION_WARN_DEG))
        return out

    def _identify(self, mode: str) -> dict[str, Any]:
        robot = self.make_robot(mode, None)
        try:
            info = robot.connect()                                            # read-only identification, no motion, no enable
            healthy = robot.heartbeat()
            out = {"info": info.as_dict(), "healthy": healthy, "tcp_mm": [round(float(v), 2) for v in robot.read_tcp()],
                   "joints_deg": robot.read_joints(), **self._pen_direction(robot)}
            if not healthy:                                                   # the same words PREFLIGHT would refuse with
                from vhrs_agent.port import not_ready
                out["not_ready"], out["health"] = not_ready(robot)
            return out
        except RobotError as exc:
            if exc.code in ROBOT_CONFIG_CODES:                                # it answered: the setup on the robot or in agent.json differs
                raise ApiError(409, "ROBOT_CONFIG_MISMATCH", f"Robot có trả lời nhưng chưa khớp cấu hình ({exc.code}): {exc.message}",
                               {"reason": exc.code, "details": exc.details}) from exc
            raise ApiError(502, "ROBOT_UNREACHABLE", f"{exc.code}: {exc.message}", {"reason": exc.code}) from exc
        except Exception as exc:                                              # noqa: BLE001
            raise ApiError(502, "ROBOT_UNREACHABLE", f"{type(exc).__name__}: {exc}") from exc
        finally:
            robot.disconnect()

    def tool_setup(self) -> dict[str, Any]:
        """Read only (2026-12-07, desktop "TCP and pen direction" card): connect to the real controller WITHOUT the tool-slot and
        pen-length checks, read the TCP the operator taught on the controller, and compare it with agent.json. No enable, no
        motion (the connection refuses any). The desktop app writes agent.json itself; the agent uses new values after a restart."""
        if "real" not in self.cfg.modes:
            raise ApiError(403, "MODE_DISABLED", "Agent này không bật chế độ REAL (agent.json, modes): máy này không nối với robot thật.")
        if not self.fairino_cfg() and self.robot_factory is None:
            raise ApiError(409, "REAL_NOT_CONFIGURED", "Chưa cấu hình kết nối FAIRINO (ip, tool_id, orientation_deg, servo_cmd_period_s).")
        self._hold()
        try:
            return self._tool_setup()
        finally:
            self._busy = False

    def _tool_setup(self) -> dict[str, Any]:
        from vhrs_agent import datum
        from vhrs_agent.fairino_robot import TCP_OFFSET_TOL_MM, FairinoConfig, FairinoRobot
        cfg = self.fairino_cfg() or {}
        if self.robot_factory is not None:
            robot = self.robot_factory("inspect")
        else:
            c = {**cfg, "orientation_deg": tuple(cfg["orientation_deg"]), "inspect_only": True}
            robot = FairinoRobot(FairinoConfig(**c))
        read = getattr(robot, "read_tool_setup", None)
        if read is None:
            raise ApiError(409, "TOOL_SETUP_UNSUPPORTED", "Robot này không đọc được TCP (chỉ robot FAIRINO thật).")
        try:
            info = robot.connect()
            got = read()
        except RobotError as exc:
            raise ApiError(502, "ROBOT_UNREACHABLE", f"{exc.code}: {exc.message}", {"reason": exc.code}) from exc
        except Exception as exc:                                              # noqa: BLE001
            raise ApiError(502, "ROBOT_UNREACHABLE", f"{type(exc).__name__}: {exc}") from exc
        finally:
            robot.disconnect()
        want_tool, want_len = cfg.get("tool_id"), cfg.get("tcp_offset_mm")
        want_ori = cfg.get("orientation_deg")
        now_ori = got["tcp_pose"][3:6]
        ori_diff = None
        if want_ori is not None and len(now_ori) == 3:
            r = datum.euler_to_matrix(*want_ori).T @ datum.euler_to_matrix(*now_ori)
            ori_diff = round(math.degrees(math.acos(max(-1.0, min(1.0, (float(np.trace(r)) - 1.0) / 2.0)))), 3)
        len_diff = None if want_len is None else round(abs(got["flange_to_tcp_mm"] - float(want_len)), 2)
        from vhrs_agent.fairino_robot import TOOL_OFFSET_TOL_DEG, TOOL_OFFSET_TOL_MM, tool_offset_diff
        want_off, now_off = cfg.get("tool_offset_mm_deg"), got.get("tool_offset_mm_deg")
        off_ok = None
        if want_off is not None and now_off is not None:
            d_mm, d_deg = tool_offset_diff(want_off, now_off)
            off_ok = d_mm <= TOOL_OFFSET_TOL_MM and d_deg <= TOOL_OFFSET_TOL_DEG
        return {"controller": info.as_dict(), "robot": got, "read_at": time.time(),
                "configured": {"tool_id": want_tool, "tcp_offset_mm": want_len, "orientation_deg": want_ori,
                               "tool_offset_mm_deg": want_off},
                "tolerance_mm": TCP_OFFSET_TOL_MM,
                "checks": {"tool_matches": want_tool is not None and int(want_tool) == got["active_tool_id"],
                           "length_diff_mm": len_diff, "length_matches": len_diff is not None and len_diff <= TCP_OFFSET_TOL_MM,
                           "orientation_diff_deg": ori_diff, "tool_offset_matches": off_ok}}

    # ---- measure the TCP in the desktop app (owner approved 2026-12-08: Q1 write to the controller with backup + read-back +
    # restore, Q2 keep the slot's rx/ry/rz, Q3 >= 4 points with RMS <= 0.3 mm, Q4 the ruler check stays in the card)
    TCP_SOLVE_RMS_MM = 0.3                      # chosen by the owner (Q3), not a robot property
    TCP_HISTORY_KEEP = 50

    def tcp_solve(self, flange_poses: list[list[float]]) -> dict[str, Any]:
        """Pure computation, no robot: the pen tip held on one fixed point at several flange orientations gives the tip in the
        flange frame (pivot least squares, R = Rz @ Ry @ Rx as on the FR3). The other five rotation orders are reported for
        information only (the FR3 order was confirmed 2026-12-01)."""
        from vhrs_agent import datum
        for p in flange_poses:
            if len(p) != 6 or not all(math.isfinite(float(v)) for v in p):
                raise ApiError(422, "INVALID_POSE", "Mỗi điểm phải có 6 số hữu hạn (x, y, z, rx, ry, rz của mặt bích).")
        if len(flange_poses) < 3:
            raise ApiError(422, "PIVOT_TOO_FEW", "Cần ít nhất 4 điểm (nên 6-8) để tính TCP.")
        try:
            best = datum.solve_pivot(flange_poses, "zyx")
            others = [r for r in datum.rank_conventions(flange_poses) if r.convention != "zyx"]
        except datum.DatumError as exc:
            raise ApiError(422, exc.code, exc.message) from exc
        limits = datum.DatumLimits(pivot_rms_mm=self.TCP_SOLVE_RMS_MM)
        checks = datum.check_pivot([best], limits, expected_tcp_mm=None, n_poses=len(flange_poses))
        return {"tcp_mm": [round(v, 3) for v in best.tcp_mm], "tcp_length_mm": round(best.tcp_length_mm, 3),
                "pivot_base_mm": [round(v, 3) for v in best.pivot_base_mm],
                "residuals_mm": [round(v, 3) for v in best.residuals_mm], "rms_mm": round(best.rms_mm, 4),
                "max_mm": round(best.max_mm, 4), "tilt_spread_deg": round(best.tilt_spread_deg, 1),
                "max_tilt_deg": round(best.max_tilt_deg, 1), "condition": round(best.condition, 1), "convention": "zyx",
                "other_orders_rms_mm": {r.convention: round(r.rms_mm, 4) for r in others},
                "checks": [c.__dict__ for c in checks], "ok": all(c.ok for c in checks), "n_points": len(flange_poses)}

    def _tcp_history_dir(self) -> Path:
        d = Path(self.cfg.run_dir) / "tcp_history"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def tcp_history(self) -> dict[str, Any]:
        d = Path(self.cfg.run_dir) / "tcp_history"
        out = []
        for f in sorted(d.glob("*_slot*.json"), reverse=True)[: self.TCP_HISTORY_KEEP] if d.exists() else []:
            try:
                e = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"entry": f.name, "at": e.get("at"), "kind": e.get("kind"), "slot": e.get("slot"),
                        "load_num": e.get("load_num"), "before": e.get("before"), "written": e.get("written"),
                        "by": (e.get("user") or {}).get("email")})
        return {"entries": out}

    def tcp_write(self, slot: int, coord: list[float], load_num: int, who: dict[str, Any], kind: str = "write",
                  solve: dict[str, Any] | None = None, restored_from: str | None = None) -> dict[str, Any]:
        """Writes x, y, z (or all six for a restore) into tool slot `slot` ON THE CONTROLLER, keeping a backup of what was there.
        Never moves the arm: the connection is inspect_only (every motion refused) and may only call SetToolCoord. agent.json is
        not touched here: the desktop card reads the robot again and saves it with its ruler check (Q4)."""
        if "real" not in self.cfg.modes:
            raise ApiError(403, "MODE_DISABLED", "Agent này không bật chế độ REAL (agent.json, modes): máy này không nối với robot thật.")
        cfg = self.fairino_cfg() or {}
        if not cfg and self.robot_factory is None:
            raise ApiError(409, "REAL_NOT_CONFIGURED", "Chưa cấu hình kết nối FAIRINO (ip, tool_id, orientation_deg, servo_cmd_period_s).")
        self._hold()
        try:
            from vhrs_agent.fairino_robot import FairinoConfig, FairinoRobot
            if self.robot_factory is not None:
                robot = self.robot_factory("tool_write")
            else:
                c = {**cfg, "orientation_deg": tuple(cfg["orientation_deg"]), "inspect_only": True, "tool_write": True}
                robot = FairinoRobot(FairinoConfig(**c))
            if getattr(robot, "write_tool_coord", None) is None:
                raise ApiError(409, "TOOL_SETUP_UNSUPPORTED", "Robot này không ghi được tool slot (chỉ robot FAIRINO thật).")
            at = datetime.now(timezone.utc)
            name = f"{at.strftime('%Y%m%dT%H%M%S%fZ')}_slot{int(slot)}.json"
            entry: dict[str, Any] = {"at": at.isoformat(), "kind": kind, "slot": int(slot), "load_num": int(load_num),
                                     "requested": [float(v) for v in coord], "solve": solve, "restored_from": restored_from,
                                     "user": {k: who.get(k) for k in ("id", "email", "name")}}
            try:
                robot.connect()
                got = robot.write_tool_coord(int(slot), coord, int(load_num))
            except RobotError as exc:
                entry.update(error={"code": exc.code, "message": exc.message, "details": getattr(exc, "details", None)})
                (self._tcp_history_dir() / name).write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
                status = 502 if isinstance(exc, CommunicationLost) else 409   # lost mid-write: check the slot on the controller
                raise ApiError(status, exc.code, exc.message, {"details": getattr(exc, "details", None), "entry": name}) from exc
            except ApiError:
                raise
            except Exception as exc:                                          # noqa: BLE001
                raise ApiError(502, "ROBOT_UNREACHABLE", f"{type(exc).__name__}: {exc}") from exc
            finally:
                robot.disconnect()
            entry.update(before=got["before"], written=got["written"], after=got["after"])
            (self._tcp_history_dir() / name).write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True, "entry": name, **got}
        finally:
            self._busy = False

    def tcp_restore(self, entry: str, who: dict[str, Any]) -> dict[str, Any]:
        f = Path(self.cfg.run_dir) / "tcp_history" / entry
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ApiError(404, "TCP_HISTORY_NOT_FOUND", f"Không đọc được bản lưu {entry}.") from exc
        before = e.get("before")
        if not isinstance(before, list) or len(before) != 6:
            raise ApiError(409, "TCP_HISTORY_EMPTY", "Bản lưu này không có số cũ (lần ghi đó không thành).")
        return self.tcp_write(int(e["slot"]), [float(v) for v in before], int(e.get("load_num", 2)), who, kind="restore",
                              restored_from=entry)

    def check_real_robot(self) -> dict[str, Any]:
        """Read-only: connect to the real controller, ask for a heartbeat and the TCP. No enable, no motion.
        Raises ROBOT_UNREACHABLE when the robot does not answer, so the REAL switch is never set for a robot that is not there."""
        r = self.do_identify("real")
        if not r.get("healthy"):
            raise ApiError(502, "ROBOT_UNREACHABLE", r.get("not_ready") or "Robot có kết nối nhưng không trả lời heartbeat: kiểm tra controller rồi thử lại.", r)
        return {"ok": True, "controller": r["info"], "tcp_mm": r["tcp_mm"], "checked_at": time.time()}

    def do_preflight(self, ctx: "JobCtx", mode: str, token: str) -> dict[str, Any]:
        self._hold()
        try:
            return self._preflight(ctx, mode, token)
        finally:
            self._busy = False

    def _preflight(self, ctx: "JobCtx", mode: str, token: str) -> dict[str, Any]:
        runner, robot = self._runner(ctx, mode, None, token)
        try:
            plans, _, digest = runner.preflight(job_id=ctx.job_id, pages=ctx.pages, package_hash=ctx.package_hash, probes=ctx.probes,
                                                cfg=ctx.cfg, ws=ctx.ws, dry_run=True, authorization=None if mode != "real" else "-")
            return {"ok": True, "mode": mode, "plan_digest": digest, "moves": sum(len(p.moves) for p in plans)}
        except RunRefused as exc:
            if mode == "real" and exc.code in ("AUTHORIZATION_REQUIRED",):
                return {"ok": True, "mode": mode, "note": "Các kiểm tra khác đạt; cần mã xác nhận khi chạy thật."}
            return {"ok": False, "code": exc.code, "message": exc.message, "details": exc.details}
        finally:
            robot.disconnect()

    ALIGN_MARGIN_MM = 20.0          # the fixed start: this far in from the sheet's top-left corner,
    ALIGN_EXTRA_CLEARANCE_MM = 0.5  # this much above the pen-up height: the writing moves need pen-up height minus 0.5 mm, and the safe box is often tight above it

    def start_point(self, ctx: "JobCtx") -> np.ndarray:
        """The fixed start of this job: the configured `start_point_mm` (read from the robot's own display), else above the sheet near its
        top-left corner at the pen-up height plus a margin."""
        point = self.cfg.start_point_mm
        if self.cfg.config_path is not None:
            # owner 2026-12-21: read again at every use, like station_limits and the pen TCP, so a waiting point saved in the
            # desktop app (after the robot table moved) applies without restarting the agent; never the value read at start
            try:
                point = json.loads(Path(self.cfg.config_path).read_text(encoding="utf-8-sig")).get("start_point_mm")
            except (OSError, ValueError, AttributeError) as exc:
                raise ApiError(409, "INVALID_CONFIG", "Không đọc được start_point_mm trong agent.json.") from exc
        if point is not None:
            try:
                xyz = np.asarray(point, dtype=np.float64)
            except (TypeError, ValueError):
                xyz = np.asarray([])
            if xyz.shape != (3,) or not np.all(np.isfinite(xyz)):
                raise ApiError(409, "INVALID_CONFIG", "start_point_mm phải có 3 số: x, y, z (mm).")
            return xyz
        frame = build_frame(ctx.probes)
        page = ctx.pages[0]
        u, w = min(self.ALIGN_MARGIN_MM, page.width_mm / 4), min(self.ALIGN_MARGIN_MM, page.height_mm / 4)
        lift = float(ctx.cfg.pen_up_clearance_mm or 0.0) + self.ALIGN_EXTRA_CLEARANCE_MM
        return frame.origin + u * frame.x_axis + w * frame.y_axis + (float(frame.height(u, w)) + lift) * frame.normal

    PEN_MOUNT_CORNERS = ("TL", "TR", "BL", "BR")   # sheet corners: TL = P0, TR towards P1, BL towards P2

    def corner_point(self, ctx: "JobCtx", corner: str, lift_mm: float = 0.0) -> np.ndarray:
        """A corner of the first sheet, `lift_mm` above the paper surface along its normal (0 = on the paper)."""
        frame = build_frame(ctx.probes)
        page = ctx.pages[0]
        u = {"TL": 0.0, "BL": 0.0, "TR": page.width_mm, "BR": page.width_mm}[corner]
        w = {"TL": 0.0, "TR": 0.0, "BL": page.height_mm, "BR": page.height_mm}[corner]
        return frame.origin + u * frame.x_axis + w * frame.y_axis + (float(frame.height(u, w)) + lift_mm) * frame.normal

    def do_align(self, ctx: "JobCtx", mode: str, authorization: str | None, corner: str | None = None) -> dict[str, Any]:
        """Move the arm to the job's fixed start pose (position AND the fixed writing orientation). REAL motion: same site switch and plan-bound
        token as a rehearsal. Refuses when the pen is lower than the pen-up height or the target leaves the safe box.

        With `corner` (TL/TR/BL/BR): the pen-mount pose instead. Up to the pen-up height, across to above that sheet corner, then
        straight down at the plunge speed until the tool point is ON the paper surface, so the technician can fit the pen with its tip
        just touching the paper. `home` / `align-start` lifts it straight up again."""
        if corner is not None:
            corner = str(corner).upper()
            if corner not in self.PEN_MOUNT_CORNERS:
                raise ApiError(422, "INVALID_CORNER", "Góc giấy phải là TL, TR, BL hoặc BR.", {"corner": corner})
        if mode == "real":
            if "real" not in self.cfg.modes:
                raise ApiError(403, "MODE_DISABLED", "Chế độ REAL không được bật trên agent này.")
            self.real_gate(ctx.job_id)
            self.require_calibration_after_tcp(ctx)
            if authorization != authorization_token(ctx.job_id, ctx.summary["plan_digest"]):
                raise ApiError(409, "AUTHORIZATION_REQUIRED", "Chưa có xác nhận của người vận hành cho job và kế hoạch này.")
            if corner is not None:
                self._check_pen_mount(ctx, corner)
        with self._lock:
            if self._busy:
                raise ApiError(409, "AGENT_BUSY", "Agent đang chạy một job khác.", self.current)
            self._busy = True
        robot = None
        try:
            ws = ctx.ws
            target = self.start_point(ctx) if corner is None else self.corner_point(ctx, corner)
            checks = [target] if corner is None else [target, self.corner_point(ctx, corner, self._pen_up_lift(ctx))]
            for point in checks:
                if ws.box_min_mm is None or ws.box_max_mm is None or np.any(point < np.asarray(ws.box_min_mm)) or np.any(point > np.asarray(ws.box_max_mm)):
                    raise ApiError(409, "START_OUTSIDE_WORKSPACE", "Điểm đến nằm ngoài hộp an toàn (hoặc chưa cấu hình hộp).",
                                   {"target_mm": [round(float(v), 2) for v in point]})
            robot = self.make_robot(mode, None)
            robot.connect()
            if mode == "real" and not robot.heartbeat():
                from vhrs_agent.port import not_ready
                raise ApiError(409, "ROBOT_NOT_READY", *not_ready(robot))
            self.current = {"job_id": ctx.job_id, "mode": mode, "align_start": True, "pen_mount": corner, "started_at": time.time()}
            res = self.move_to_start(ctx, robot) if corner is None else self.move_to_corner(ctx, robot, corner)
            return {**res, "mode": mode, "target_mm": [round(float(v), 2) for v in target], **({"corner": corner} if corner else {})}
        finally:
            self.align_ctl = None
            self.current = None
            if robot is not None:
                try:
                    robot.disconnect()
                except Exception:                                        # noqa: BLE001
                    pass
            self._busy = False

    def _check_pen_mount(self, ctx: "JobCtx", corner: str) -> None:
        """The pen-mount move is the one REAL move outside a run that goes DOWN to the paper, to a height computed from the
        hand-typed probe points. It does not pass the runner's preflight, so the same station locks are applied here
        (cross-check 2026-11-28; the locks themselves: RB-02 and TP-09 of the 2026-11 audit)."""
        station = self.station()
        if not (station and station.configured()):
            raise ApiError(409, "STATION_LIMITS_UNCONFIGURED", "Chưa đặt giới hạn cứng của máy trạm trong agent.json (station_limits: "
                           "z_floor_mm, max_press_mm). Không hạ đầu bút xuống mặt giấy khi độ cao chỉ dựa vào điểm dò nhập tay.")
        if len(ctx.probes) < 4:
            raise ApiError(409, "PROBE_CHECK_POINT_REQUIRED", "Hạ bút xuống mặt giấy bằng robot thật cần ít nhất 4 điểm dò: ba điểm "
                           "luôn nằm trên một mặt phẳng nên không phát hiện được điểm nào đo hoặc nhập sai.", {"probes": len(ctx.probes)})
        if build_frame(ctx.probes).mirrored:
            raise ApiError(409, "PROBE_ORDER_MIRRORED", "P0, P1, P2 quay ngược chiều: góc giấy được chọn sẽ là góc khác trên bàn. Kiểm "
                           "tra lại P1 (góc trên-phải) và P2 (góc dưới-trái) rồi hiệu chuẩn lại.")
        for page in ctx.pages:
            wrong = sheet_mismatch(ctx.probes, page.width_mm, page.height_mm)
            if wrong is not None:
                raise ApiError(409, "SHEET_SIZE_MISMATCH", sheet_mismatch_text(wrong, page.paper_size) + " Góc giấy tính ra sẽ không "
                               "nằm trên tờ giấy này: đo lại các góc, hoặc dùng toạ độ đã lưu của loại giấy trong đơn.", wrong)
        z = float(self.corner_point(ctx, corner)[2])
        if z < station.z_floor_mm:
            raise ApiError(409, "BELOW_Z_FLOOR", f"Mặt giấy ở góc {corner} tính ra z = {z:.2f} mm, thấp hơn sàn của máy trạm "
                           f"{station.z_floor_mm:g} mm (station_limits.z_floor_mm). Kiểm tra lại các điểm dò.",
                           {"target_z_mm": round(z, 3), "z_floor_mm": station.z_floor_mm})

    def _pen_up_lift(self, ctx: "JobCtx") -> float:
        return float(ctx.cfg.pen_up_clearance_mm or 0.0) + self.ALIGN_EXTRA_CLEARANCE_MM

    def move_to_corner(self, ctx: "JobCtx", robot: RobotPort, corner: str) -> dict[str, Any]:
        """Pen-mount pose: pen-up height first (lifting straight up when low), across above the corner, then down onto the paper slowly."""
        ws = ctx.ws
        frame = build_frame(ctx.probes)
        above, surface = self.corner_point(ctx, corner, self._pen_up_lift(ctx)), self.corner_point(ctx, corner)
        cur = np.asarray(robot.read_tcp(), dtype=np.float64)
        rel = cur - frame.origin
        clearance = float(rel @ frame.normal) - float(frame.height(rel @ frame.x_axis, rel @ frame.y_axis))
        descend = ctx.cfg.approach_speed_mm_s
        self.align_ctl = Control()
        try:
            if clearance < self._pen_up_lift(ctx) - 1.0:
                way = cur + frame.normal * (self._pen_up_lift(ctx) - clearance)
                if np.any(way < np.asarray(ws.box_min_mm)) or np.any(way > np.asarray(ws.box_max_mm)):
                    raise ApiError(409, "START_OUTSIDE_WORKSPACE", "Điểm nhấc bút lên nằm ngoài hộp an toàn: nhấc bút lên bằng tay.",
                                   {"lift_point_mm": [round(float(v), 2) for v in way]})
                robot.align_to(way, self.align_ctl)
            robot.align_to(above, self.align_ctl)
            res = robot.align_to(surface, self.align_ctl, speed_mm_s=None if descend is None else float(descend))
            return {**res, "on_paper": True, "descent_mm": round(self._pen_up_lift(ctx), 1)}
        except StopRequested as exc:
            raise ApiError(409, "ALIGN_STOPPED", f"Đã dừng khi đưa bút về góc giấy: {exc}") from exc
        except RobotError as exc:
            raise ApiError(409, exc.code, exc.message, exc.details) from exc
        finally:
            self.align_ctl = None

    def move_to_start(self, ctx: "JobCtx", robot: RobotPort) -> dict[str, Any]:
        """With the robot already connected: lift the pen straight up when it is lower than the pen-up height, then go to the fixed start
        pose with the writing orientation. STOP/PAUSE stop it through `align_ctl`. Raises ApiError."""
        ws = ctx.ws
        target = self.start_point(ctx)
        frame = build_frame(ctx.probes)
        cur = np.asarray(robot.read_tcp(), dtype=np.float64)
        rel = cur - frame.origin
        clearance = float(rel @ frame.normal) - float(frame.height(rel @ frame.x_axis, rel @ frame.y_axis))
        pen_up = float(ctx.cfg.pen_up_clearance_mm or 0.0)
        self.align_ctl = Control()
        try:
            lifted = None
            if clearance < pen_up - 0.5:
                # The pen is lower than the pen-up height (even resting on the paper): first straight UP, so that the sideways move
                # to the start can never drag it across the sheet.
                way = cur + frame.normal * (pen_up + self.ALIGN_EXTRA_CLEARANCE_MM - clearance)
                if np.any(way < np.asarray(ws.box_min_mm)) or np.any(way > np.asarray(ws.box_max_mm)):
                    raise ApiError(409, "START_OUTSIDE_WORKSPACE", "Điểm nhấc bút lên nằm ngoài hộp an toàn: nhấc bút lên bằng tay.",
                                   {"lift_point_mm": [round(float(v), 2) for v in way]})
                lifted = robot.align_to(way, self.align_ctl)
            res = robot.align_to(target, self.align_ctl)
            if lifted is not None:
                res = {**res, "lifted_first": True, "lift_mm": round(float(pen_up + self.ALIGN_EXTRA_CLEARANCE_MM - clearance), 1)}
            return res
        except StopRequested as exc:
            raise ApiError(409, "ALIGN_STOPPED", f"Đã dừng khi căn điểm bắt đầu: {exc}") from exc
        except RobotError as exc:
            raise ApiError(409, exc.code, exc.message, exc.details) from exc
        finally:
            self.align_ctl = None

    def return_to_start(self, ctx: "JobCtx", robot: RobotPort, runner: JobRunner) -> dict[str, Any]:
        """After a finished run the pen goes back to the fixed start by itself. A failure here never changes the result of the run; it is
        reported next to it (`return_to_start`) and the operator brings the pen back with `align-start`."""
        try:
            runner._emit(message="Xong. Đang đưa bút về điểm bắt đầu…")
            res = self.move_to_start(ctx, robot)
            runner._emit(message="Xong. Bút đã về điểm bắt đầu.")
            return {"ok": True, **res}
        except ApiError as exc:
            runner._emit(message=f"Xong, nhưng chưa về được điểm bắt đầu ({exc.code}). Dùng align-start.")
            return {"ok": False, "code": exc.code, "message": exc.message}
        except Exception as exc:                                              # noqa: BLE001
            return {"ok": False, "code": "RETURN_FAILED", "message": f"{type(exc).__name__}: {exc}"}

    def need_runner(self) -> JobRunner:
        if self.hub.runner is None or not self._busy:
            raise ApiError(409, "NO_RUN_ACTIVE", "Chưa có job đang chạy.")
        return self.hub.runner

    # ---- REAL gate
    def real_state(self) -> dict[str, Any] | None:
        """The REAL switch as reported to the backend: None when off, broken or expired."""
        f = self.cfg.run_dir / REAL_ENABLE_FILE
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            exp = float(data.get("expires_at", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        if exp < time.time():
            return None
        return {"job_id": data.get("job_id"), "expires_at": exp, "enabled_by": data.get("enabled_by"),
                "waive_dry_run": bool(data.get("waive_dry_run"))}

    def enable_real(self, job_id: int, minutes: int, by: str, *, waive_dry_run: bool = False) -> dict[str, Any]:
        if "real" not in self.cfg.modes:
            raise ApiError(403, "MODE_DISABLED", "Agent này không bật chế độ REAL (agent.json, modes): máy này không nối với robot thật.")
        if self._busy:
            raise ApiError(409, "AGENT_BUSY", "Agent đang chạy: dừng hẳn rồi mới bật REAL (cần kiểm tra kết nối robot trước).", self.current)
        # The switch is only set when the real robot answers right now (owner 2026-11-26): no answer, no REAL.
        check = self.check_real_robot()
        write_real_enable(self.cfg.run_dir, job_id, minutes, by, waive_dry_run=waive_dry_run)
        return {"real_enabled": self.real_state(), "minutes": int(minutes), "robot_check": check}

    def disable_real(self) -> dict[str, Any]:
        (self.cfg.run_dir / REAL_ENABLE_FILE).unlink(missing_ok=True)
        return {"real_enabled": None}

    def disable_real_for(self, job_id: int) -> bool:
        """Turn REAL off after this job finished writing, only when the switch is for this job. True when it was turned off."""
        f = self.cfg.run_dir / REAL_ENABLE_FILE
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("job_id") != job_id:
                return False
        except (OSError, ValueError, AttributeError):
            return False
        f.unlink(missing_ok=True)
        return True

    def reset_progress(self, job_id: int) -> dict[str, Any]:
        """Next run starts from the first stroke (the operator confirmed a NEW blank sheet). Keeps a backup of the old progress."""
        if self._busy:
            raise ApiError(409, "AGENT_BUSY", "Agent đang chạy: dừng hẳn trước khi đặt lại tiến độ.", self.current)
        path = self.cfg.run_dir / f"job{job_id}" / "progress.json"
        if not path.exists():
            return {"reset": False, "reason": "NO_PROGRESS"}
        raw = path.read_text(encoding="utf-8")
        d = json.loads(raw)
        before = {"state": d.get("state"), "completed": d.get("completed")}
        backup = path.with_name(path.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        backup.write_text(raw, encoding="utf-8")
        d.update({"state": "IDLE", "completed": 0, "interrupted": None, "resume_at": 0})
        path.write_text(json.dumps(d, indent=1), encoding="utf-8")
        return {"reset": True, "before": before, "backup": backup.name}

    def job_log(self, job_id: int, tail: int = 200) -> dict[str, Any]:
        # Names contain a random suffix: lexical order is not chronological for
        # multiple runs started within the same second (including refusals).
        files = sorted((self.cfg.run_dir / f"job{job_id}").glob("run-*.jsonl"), key=lambda p: p.stat().st_mtime_ns)
        lines = files[-1].read_text(encoding="utf-8").splitlines()[-max(1, min(int(tail), 2000)):] if files else []
        return {"file": files[-1].name if files else None, "lines": [json.loads(x) for x in lines]}

    def real_gate(self, job_id: int) -> dict[str, Any]:
        f = self.cfg.run_dir / REAL_ENABLE_FILE
        hint = ("Bấm 'Bật REAL' cho job này trên màn hình máy trạm, hoặc chạy: "
                f"python -m vhrs_agent.cli real-enable --job {job_id} --minutes {REAL_ENABLE_MAX_MINUTES}")
        if not f.exists():
            raise ApiError(403, "REAL_NOT_ENABLED_ON_SITE", "Chạy robot thật cần người ở máy trạm bật cho đúng job này. " + hint)
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ApiError(403, "REAL_NOT_ENABLED_ON_SITE", "File bật chạy thật hỏng. " + hint) from exc
        if data.get("job_id") != job_id or float(data.get("expires_at", 0)) < time.time():
            raise ApiError(403, "REAL_NOT_ENABLED_ON_SITE", "Việc bật chạy thật không áp dụng cho job này hoặc đã hết hạn. " + hint)
        return data

    # ---- jobs
    def load_job(self, job_id: int, token: str, who: dict[str, Any]) -> JobCtx:
        br = self.bridge(self.provider(token))
        try:                                                # A06: one more moment to send a run result that is still waiting
            if self.run_key:
                self.flush_closes(self.run_key)
        except Exception:                                   # noqa: BLE001 - reporting an old run must not stop this job from loading
            pass
        try:
            job = br.fetch_job(job_id)
            detail = br.job_detail(job_id)
        except BridgeError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc
        cal = detail.get("calibration")
        if not cal:
            raise ApiError(409, "CALIBRATION_REQUIRED", "Job chưa có hiệu chuẩn hiện hành.")
        pen = job["package"]["pen"]
        if pen is None:
            raise ApiError(409, "PEN_REQUIRED", "Job chưa có bút (hồ sơ lực).")
        block = cal.get("frame_transform") or {}
        cfg = MotionConfig.from_dict({**(block.get("motion") or {}), "f_target_n": pen["f_target_n"], "v_max_mm_s": pen["v_max_mm_s"]})
        ws = Workspace.from_dict(block.get("workspace"))
        limits = ForceLimits(pen["f_min_n"], pen["f_target_n"], pen["f_max_n"], pen["f_hard_n"])
        report, plans = validate(job["pages"], cal["probe_points"], cfg, ws, require_box=False)
        digest = plan_digest(job["hash"], cal["probe_points"], cfg, ws)
        summary = {"job_id": job_id, "order_code": job["package"]["order_code"], "robot_id": detail["robot_id"],
                   "job_status": detail["status"], "pages": len(job["pages"]), "strokes": sum(len(p.strokes) for p in job["pages"]),
                   "package_hash": job["hash"], "plan_digest": digest, "pen": pen["name"],
                   "estimated_seconds": report.stats.get("estimated_seconds"), "validation": report.as_dict(),
                   "authorization_token": authorization_token(job_id, digest), "signed": job.get("signed") is not None}
        ctx = JobCtx(job_id, who["id"], detail["robot_id"], job["pages"], job["hash"], cal["probe_points"], cfg, ws, limits,
                     pen["name"], summary, calibrated_at=cal.get("created_at"))
        self.jobs[job_id] = ctx
        return ctx

    def ctx_for_real(self, job_id: int, who: dict[str, Any]) -> JobCtx:
        """The REAL switch: the technician who loaded the job here, or, for a job loaded from the app (through the link),
        the technician the desktop app started this agent as."""
        ctx = self.jobs.get(job_id)
        by_link = ctx is not None and ctx.owner_id == 0 and bool(self.link_owner) and who.get("email") == self.link_owner
        if ctx is None or (ctx.owner_id != who["id"] and not by_link):
            raise ApiError(409, "JOB_NOT_LOADED", "Hãy tải job trước (LOAD trên máy này) rồi mới bật REAL.")
        return ctx

    def ctx(self, job_id: int, who: dict[str, Any]) -> JobCtx:
        ctx = self.jobs.get(job_id)
        if ctx is None or ctx.owner_id != who["id"]:
            raise ApiError(409, "JOB_NOT_LOADED", "Hãy tải job trước (POST /api/jobs/{id}/load).")
        return ctx

    def progress(self, job_id: int) -> dict[str, Any] | None:
        f = self.cfg.run_dir / f"job{job_id}" / "progress.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def watchdogs(self) -> Watchdogs | None:
        return Watchdogs(**self.cfg.watchdogs) if self.cfg.watchdogs else None

    def station(self) -> StationLimits | None:
        """Read again from agent.json at every check (2026-12-07), so a floor fixed in the desktop app applies without restarting the
        agent. A file that cannot be read or limits that are not two numbers give None: REAL then refuses (STATION_LIMITS_UNCONFIGURED);
        it never falls back to the values read at start."""
        raw = self.cfg.station_limits
        if self.cfg.config_path is not None:
            try:
                raw = json.loads(Path(self.cfg.config_path).read_text(encoding="utf-8-sig")).get("station_limits")
            except (OSError, ValueError, AttributeError):
                return None
        if not raw:
            return None
        try:
            if set(raw) != {"z_floor_mm", "max_press_mm"}:
                return None
            vals = {k: float(v) for k, v in raw.items() if not isinstance(v, bool)}
        except (TypeError, ValueError):
            return None
        if len(vals) != 2 or not all(math.isfinite(v) for v in vals.values()):
            return None
        return StationLimits(**vals)

    TOOL_KEYS = ("tool_id", "tcp_offset_mm", "orientation_deg", "tool_offset_mm_deg")

    def fairino_cfg(self) -> dict[str, Any] | None:
        """The `fairino` block for the next connection (owner 2026-12-08): the pen TCP keys (TOOL_KEYS) are read again from
        agent.json, so a TCP saved in the desktop card applies without restarting the agent; a connection already open keeps
        the values it was made with. The other keys (ip, motion settings) are the ones read at start. A file that cannot be read
        refuses, it never falls back to the TCP read at start."""
        base = dict(self.cfg.fairino) if self.cfg.fairino else None
        if self.cfg.config_path is None or base is None:
            return base
        try:
            fresh = json.loads(Path(self.cfg.config_path).read_text(encoding="utf-8-sig")).get("fairino")
        except (OSError, ValueError, AttributeError) as exc:
            raise ApiError(409, "INVALID_CONFIG", f"Không đọc được agent.json ({type(exc).__name__}): không nối robot thật.") from exc
        if not isinstance(fresh, dict):
            raise ApiError(409, "INVALID_CONFIG", "agent.json không còn khối \"fairino\": không nối robot thật.")
        for k in self.TOOL_KEYS:
            if k in fresh:
                base[k] = fresh[k]
            else:
                base.pop(k, None)
        return base

    def tool_setup_at(self) -> datetime | None:
        """When the desktop card last saved the TCP (`_tool_setup.set_at` of agent.json, read again every time like the station
        limits); None when it never did or the file cannot be read."""
        if self.cfg.config_path is None:
            return None
        try:
            meta = json.loads(Path(self.cfg.config_path).read_text(encoding="utf-8-sig")).get("_tool_setup") or {}
            return _utc(meta.get("set_at"))
        except (OSError, ValueError, AttributeError):
            return None

    def require_calibration_after_tcp(self, ctx: "JobCtx") -> None:
        """B (owner 2026-12-08): corners touched with the old TCP put the new pen tip somewhere else. A job calibrated before the TCP
        was last saved on this workstation is refused for REAL until it is calibrated again (on paper positions measured again)."""
        at = self.tool_setup_at()
        cal = _utc(ctx.calibrated_at)
        if at is not None and cal is not None and cal < at:
            raise ApiError(409, "CALIBRATION_BEFORE_TCP_CHANGE",
                           "Job này hiệu chuẩn trước lần đổi TCP gần nhất trên máy trạm: toạ độ giấy đo bằng TCP cũ. Đo lại toạ độ "
                           "giấy, hiệu chuẩn lại job rồi tải lại.",
                           {"calibrated_at": cal.isoformat(), "tcp_set_at": at.isoformat()})

    # ---- running
    def _runner(self, ctx: JobCtx, mode: str, speed: float | None, token: str, waive_dry_run: bool = False) -> tuple[JobRunner, RobotPort]:
        if mode == "real":
            self.require_calibration_after_tcp(ctx)
        robot = self.make_robot(mode, speed)
        frame = build_frame(ctx.probes)
        gripper = self.make_gripper(mode, ctx, frame)
        br = self.bridge(self.provider(token))
        ops = OpsReporter(self.bridge(self.run_key) if self.run_key else br, robot_id=ctx.robot_id, outbox=self.closes)   # L2
        hall = self.hall if self.hall is not None and gripper is self.hall.gripper else None
        runner = JobRunner(robot, gripper, run_dir=self.cfg.run_dir, limits=ctx.limits, bridge=br, ops=ops,
                           hall=hall, record_force=self.cfg.record_force,
                           watchdogs=self.watchdogs(), wait_for_paper=self._wait_for_paper,
                           unsensed=bool(mode == "real" and gripper is None and self.cfg.unsensed_gripper), waive_dry_run=waive_dry_run,
                           station=self.station())
        tool = float(self.cfg.sim["tool_offset_mm"]) if mode != "real" else float((self.fairino_cfg() or {}).get("tcp_offset_mm") or 0) or None
        self.hub.attach(runner, ctx.pages, frame, ctx.limits, ctx.cfg.press_mm, ctx.cfg.pen_up_clearance_mm or 0.0, ctx.job_id, tool_mm=tool)
        return runner, robot

    def _wait_for_paper(self, page: int) -> bool:
        self.paper_event.clear()
        runner = self.hub.runner
        if runner is not None:
            runner._emit(state="AWAITING_PAPER", message=f"Đặt giấy mới cho trang {page + 1} rồi xác nhận")
            runner._raise("PAPER_CHANGE", {"page": page + 1})
        ok = self.paper_event.wait(timeout=900)
        if runner is not None and ok:
            runner._emit(state="WRITING", message="")
        return ok

    def start(self, ctx: JobCtx, token: str, by: str, *, mode: str, dry_run: bool, authorization: str | None, resume_from: int | None,
              confirm_unknown: bool, speed: float | None, restart: bool = False) -> dict[str, Any]:
        if mode == "real":
            if "real" not in self.cfg.modes:
                raise ApiError(403, "MODE_DISABLED", "Chế độ REAL không được bật trên agent này.")
            if not dry_run and not ctx.summary.get("signed"):
                # A08: `require_signed_packages` (off by default, for jobs older than the signing) must not decide this for REAL
                raise ApiError(409, "PACKAGE_NOT_SIGNED", "Gói job không có chữ ký sản xuất. Robot thật chỉ viết gói đã ký; nhờ "
                               "Quản lý xếp lịch lại job để phát hành gói ký.")
            waive = bool(self.real_gate(ctx.job_id).get("waive_dry_run")) and not dry_run
        else:
            waive = False
        with self._lock:
            if self._busy:
                raise ApiError(409, "AGENT_BUSY", "Agent đang chạy một job khác.", self.current)
            self._busy = True
        try:
            runner, robot = self._runner(ctx, mode, speed, token, waive_dry_run=waive)
        except Exception:
            self._busy = False
            raise
        self.current = {"job_id": ctx.job_id, "mode": mode, "dry_run": dry_run, "started_at": time.time(), "by": by}
        self.last = None
        done = threading.Event()

        def work() -> None:
            try:
                res = runner.run(job_id=ctx.job_id, pages=ctx.pages, package_hash=ctx.package_hash, probes=ctx.probes, cfg=ctx.cfg, ws=ctx.ws,
                                 dry_run=dry_run, authorization=authorization, resume_from=resume_from, confirm_unknown=confirm_unknown,
                                 restart=restart and not dry_run)
                self.last = {"result": {k: v for k, v in res.__dict__.items()}, "job_id": ctx.job_id, "mode": mode, "dry_run": dry_run}
                if res.state in ("DONE", "DRY_RUN_DONE"):                       # finished cleanly: the pen goes back to the fixed start
                    self.last["return_to_start"] = self.return_to_start(ctx, robot, runner)
                if mode == "real" and not dry_run and res.state == "DONE":    # order written: REAL turns itself off (owner 2026-12-09)
                    self.last["real_disabled"] = self.disable_real_for(ctx.job_id)
            except RunRefused as exc:
                self.last = {"refused": {"code": exc.code, "message": exc.message, "details": exc.details}, "job_id": ctx.job_id}
            except Exception as exc:                                          # noqa: BLE001 - never leave the agent stuck busy
                self.last = {"error": f"{type(exc).__name__}: {exc}", "job_id": ctx.job_id}
            finally:
                try:
                    runner.wait_stop_verified()                               # RB-05: the "did it really stop?" check still needs the connection
                    robot.disconnect()
                except Exception:                                             # noqa: BLE001
                    pass
                self.current = None
                self._busy = False
                done.set()

        threading.Thread(target=work, daemon=True, name=f"run-{ctx.job_id}").start()
        end = time.monotonic() + 12.0                                          # report a refusal at once, otherwise say "started"
        while time.monotonic() < end:
            if done.wait(0.05):
                break
            if runner.snap.state not in ("PREFLIGHT", "IDLE", "REFUSED"):
                return {"started": True, "state": runner.snap.state, "mode": mode, "dry_run": dry_run}
        if self.last and "refused" in self.last:
            ref = self.last["refused"]
            raise ApiError(409, ref["code"], ref["message"], ref["details"])
        return {"started": not done.is_set(), "state": runner.snap.state, "last": self.last}


# ---------------------------------------------------------------------------------------------- the web app
def create_server_app(service: AgentService) -> FastAPI:
    app = create_app(service.hub)

    @app.middleware("http")
    async def _host_check(request: Request, call_next):                       # noqa: ANN001 - audit FU-09
        if not host_allowed(request.headers.get("host"), service.cfg.allowed_hosts):
            return JSONResponse({"error": {"code": "HOST_NOT_ALLOWED", "message": "Máy trạm chỉ trả lời khi mở bằng localhost, "
                                 "địa chỉ IP, hoặc tên có trong allowed_hosts của agent.json.", "details": None}}, status_code=421)
        return await call_next(request)

    if service.cfg.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=service.cfg.cors_origins, allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}}, status_code=exc.status)

    from fastapi import HTTPException

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": {"code": f"HTTP_{exc.status_code}", "message": str(exc.detail), "details": None}},
                            status_code=exc.status_code)

    @app.get("/api/agent")
    def agent(request: Request) -> dict[str, Any]:
        sim_model = False
        try:
            from vhrs_agent.kinematics import DEFAULT_URDF
            sim_model = DEFAULT_URDF.exists()
        except Exception:                                                     # noqa: BLE001
            pass
        return {"version": __version__, "auth_required": True, "backend_url": service.cfg.backend_url, "modes": list(service.cfg.modes),
                "busy": service._busy, "current": service.current, "last": service.last, "joint_model_available": sim_model,
                "real_requires": "REAL switch for the job at this workstation + plan authorization token + a finished dry run",
                "real_enabled": service.real_state(),
                # The robot this workstation drives (agent.json robot_id), so the desktop screen can mark "this machine" before a load.
                "robot_id": service.cfg.robot_id}

    # D03 / 1a (owner decision 2026-11-28): the real arm is switched on and put in motion from THIS computer only. The agent
    # listens on 127.0.0.1 by default; these checks hold even when somebody starts it for the LAN (`host: 0.0.0.0`).
    def require_workstation(request: Request) -> None:
        if not at_workstation(request):
            raise ApiError(403, "REAL_ONLY_AT_WORKSTATION", "Robot thật chỉ được bật và cho chạy từ chính máy trạm nối với robot. "
                           "Hãy thao tác trên máy trạm (app desktop, hoặc trang này mở tại máy trạm).")

    def for_caller(request: Request, summary: dict[str, Any]) -> dict[str, Any]:
        """The confirmation code of a REAL run is shown at the workstation only."""
        return summary if at_workstation(request) else {k: v for k, v in summary.items() if k != "authorization_token"}

    # ---- gripper force sensor (Hall + ESP32). Reading is for anyone who may view; calibrating is done at the workstation.
    def hall_or_404() -> Any:
        hall = service.hall_station()
        if hall is None:
            raise ApiError(404, "GRIPPER_NOT_CONFIGURED", "Máy trạm này chưa cấu hình cảm biến lực (gripper_port trong agent.json).")
        return hall

    def force_limits_now() -> Any:
        cur = service.current
        ctx = service.jobs.get(cur["job_id"]) if cur else None
        return ctx.limits if ctx else None

    @app.get("/api/gripper")
    def gripper_status(request: Request, after_seq: int | None = None, series: bool = True) -> dict[str, Any]:
        service.guard("view", request)
        hall = service.hall_station()
        if hall is None:
            return {"configured": False, "unsensed_gripper": service.cfg.unsensed_gripper, "state": "NO_SENSOR"}
        lim = force_limits_now()
        out = {"configured": True, "unsensed_gripper": False, **hall.status(lim),
               "limits": None if lim is None else {"f_min_n": lim.f_min, "f_target_n": lim.f_target, "f_max_n": lim.f_max, "f_hard_n": lim.f_hard},
               "calibrating": service.hall_session.summary() if service.hall_session else None}
        if series:
            out["series"] = hall.series(after_seq)                            # [t_unix, seq, signal, force_n | null, flags]
        return out

    def calibration_call(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        from vhrs_agent.gripper import CalibrationError
        try:
            return fn()
        except CalibrationError as exc:
            raise ApiError(409, exc.code, exc.message) from exc

    def session_or_409() -> Any:
        if service.hall_session is None:
            raise ApiError(409, "NO_CALIBRATION_SESSION", "Chưa bắt đầu phiên hiệu chuẩn cảm biến lực.")
        return service.hall_session

    @app.post("/api/gripper/calibration/start")
    def gripper_cal_start(request: Request) -> dict[str, Any]:
        require_workstation(request)
        who = service.user(request)
        if service._busy:
            raise ApiError(409, "AGENT_BUSY", "Không hiệu chuẩn cảm biến lực khi robot đang chạy một job.")
        from vhrs_agent.force_watch import CalibrationSession

        def go() -> dict[str, Any]:
            service.hall_session = CalibrationSession(hall_or_404(), str(who.get("name") or who.get("id")))
            return service.hall_session.summary()
        return calibration_call(go)

    @app.post("/api/gripper/calibration/rest")
    def gripper_cal_rest(request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        sess = session_or_409()
        return calibration_call(lambda: {**sess.capture_rest(), "session": sess.summary()})

    @app.post("/api/gripper/calibration/level")
    def gripper_cal_level(body: HallLevelIn, request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        sess = session_or_409()
        return calibration_call(lambda: {**sess.capture_level(body.force_n, body.direction, body.check), "session": sess.summary()})

    @app.delete("/api/gripper/calibration/level/{index}")
    def gripper_cal_remove(index: int, request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        sess = session_or_409()

        def go() -> dict[str, Any]:
            sess.remove_level(index)
            return sess.summary()
        return calibration_call(go)

    @app.post("/api/gripper/calibration/save")
    def gripper_cal_save(body: HallSaveIn, request: Request) -> dict[str, Any]:
        """Builds the profile from what was measured. Refused (nothing saved) when the measurements do not meet the criteria."""
        require_workstation(request)
        service.user(request)
        sess = session_or_409()
        if service._busy:
            raise ApiError(409, "AGENT_BUSY", "Không đổi hồ sơ hiệu chuẩn khi robot đang chạy một job.")

        def go() -> dict[str, Any]:
            profile, quality = sess.build({"sensor_model": body.sensor_model, "gripper_id": body.gripper_id,
                                           "reference": body.reference, "note": body.note})
            hall_or_404().save_profile(profile)
            service.hall_session = None
            return {"saved": True, "version": profile.version, "quality": quality, "profile": profile.as_dict(),
                    "backend": sync_profile(request, profile.as_dict())}
        return calibration_call(go)

    def sync_profile(request: Request, profile: dict[str, Any]) -> dict[str, Any]:
        """Tell the backend which profile this robot now converts with. The profile is already in force HERE whatever the answer:
        the workstation never waits for the cloud to know its own sensor."""
        if service.cfg.robot_id is None:
            return {"synced": False, "error": "agent.json chưa có robot_id"}
        try:
            row = service.bridge(service.provider(service.token_of(request))).gripper_calibration(service.cfg.robot_id, profile)
            return {"synced": True, "id": row.get("id")}
        except Exception as exc:                                              # noqa: BLE001 - offline, or a backend older than 0045
            return {"synced": False, "error": str(exc)}

    @app.post("/api/gripper/calibration/sync")
    def gripper_cal_sync(request: Request) -> dict[str, Any]:
        """Send the profile in use to the backend again (after a save made while the link was down)."""
        service.user(request)
        hall = hall_or_404()
        if hall.gripper.profile is None or hall.simulated:
            raise ApiError(409, "CALIBRATION_REQUIRED", "Chưa có hồ sơ hiệu chuẩn thật để gửi.")
        return sync_profile(request, hall.gripper.profile.as_dict())

    @app.delete("/api/gripper/calibration")
    def gripper_cal_cancel(request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        service.hall_session = None
        return {"cancelled": True}

    @app.get("/api/real")
    def real(request: Request) -> dict[str, Any]:
        service.guard("view", request)
        return {"real_enabled": service.real_state(), "real_available": "real" in service.cfg.modes,
                "max_minutes": REAL_ENABLE_MAX_MINUTES}

    @app.post("/api/jobs/{job_id}/real-enable")
    def real_enable(job_id: int, body: RealEnableIn, request: Request) -> dict[str, Any]:
        require_workstation(request)
        who = service.user(request)
        service.ctx_for_real(job_id, who)                                     # the technician who loaded this job here
        if body.waive_dry_run and body.confirm_waive != "SKIP-DRY-RUN":
            raise ApiError(422, "CONFIRM_REQUIRED", "Bỏ chạy thử nhấc bút: gửi confirm_waive = SKIP-DRY-RUN (bút chạm giấy ngay nét đầu).")
        return service.enable_real(job_id, body.minutes, "desktop:" + str(who.get("name") or who.get("id")),
                                   waive_dry_run=body.waive_dry_run)

    @app.delete("/api/real-enable")
    def real_disable(request: Request) -> dict[str, Any]:
        service.guard("control", request)                                     # anyone who may stop the robot may also turn REAL off
        return service.disable_real()

    @app.post("/api/jobs/{job_id}/reset-progress")
    def reset_progress(job_id: int, body: ConfirmIn, request: Request) -> dict[str, Any]:
        who = service.user(request)
        service.ctx(job_id, who)
        if body.confirm != "NEW_SHEET":
            raise ApiError(422, "CONFIRM_REQUIRED", "Gửi confirm = NEW_SHEET: tờ giấy là tờ MỚI, trắng, kẹp đúng vị trí cũ.")
        return service.reset_progress(job_id)

    @app.api_route("/api/technician/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def technician_proxy(path: str, request: Request) -> Response:
        service.guard("view", request)                                        # the backend checks the technician role itself
        status, content, ctype = service.proxy_technician(
            request.method, path, service.token_of(request), params=list(request.query_params.multi_items()),
            content=await request.body(), content_type=request.headers.get("content-type"))
        return Response(content=content, status_code=status, media_type=ctype)

    @app.post("/api/login")
    def login(body: LoginIn) -> dict[str, Any]:
        return service.login(body.email, body.password)

    @app.post("/api/screen-login")
    def screen_login(body: ScreenLoginIn) -> dict[str, Any]:
        return service.login_with_code(body.code)

    @app.get("/api/my-jobs")
    def my_jobs(request: Request) -> Any:
        service.guard("view", request)
        token = service.token_of(request)
        try:
            return service.bridge(service.provider(token))._req("GET", "/jobs", params={"page_size": 50})
        except BridgeError as exc:
            raise ApiError(exc.status, exc.code, str(exc)) from exc

    @app.post("/api/robot/identify")
    def identify(body: ModeIn, request: Request) -> dict[str, Any]:
        service.user(request)
        return service.do_identify(body.mode)

    @app.post("/api/robot/tool-setup")
    def tool_setup(request: Request) -> dict[str, Any]:
        require_workstation(request)                                         # the robot's own setup: read at the workstation only
        service.user(request)
        return service.tool_setup()

    @app.post("/api/robot/tcp-solve")
    def tcp_solve(body: TcpSolveIn, request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        return service.tcp_solve(body.flange_poses)

    @app.post("/api/robot/tcp-write")
    def tcp_write(body: TcpWriteIn, request: Request) -> dict[str, Any]:
        require_workstation(request)                                         # writes the robot's own setup: workstation only
        who = service.user(request)
        return service.tcp_write(body.slot, body.xyz_mm, body.load_num, who, solve=body.solve)

    @app.get("/api/robot/tcp-history")
    def tcp_history(request: Request) -> dict[str, Any]:
        require_workstation(request)
        service.user(request)
        return service.tcp_history()

    @app.post("/api/robot/tcp-restore")
    def tcp_restore(body: TcpRestoreIn, request: Request) -> dict[str, Any]:
        require_workstation(request)
        who = service.user(request)
        return service.tcp_restore(body.entry, who)

    @app.post("/api/jobs/{job_id}/load")
    def load(job_id: int, request: Request) -> dict[str, Any]:
        who = service.user(request)
        return for_caller(request, service.load_job(job_id, service.token_of(request), who).summary)

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: int, request: Request) -> dict[str, Any]:
        who = service.user(request)
        ctx = service.ctx(job_id, who)
        return {**for_caller(request, ctx.summary), "progress": service.progress(job_id), "busy": service._busy, "current": service.current,
                "last": service.last}

    @app.post("/api/jobs/{job_id}/preflight")
    def preflight(job_id: int, body: ModeIn, request: Request) -> dict[str, Any]:
        who = service.user(request)
        ctx = service.ctx(job_id, who)
        return service.do_preflight(ctx, body.mode, service.token_of(request))

    @app.post("/api/jobs/{job_id}/dry-run", status_code=202)
    def dry_run(job_id: int, body: DryRunIn, request: Request) -> dict[str, Any]:
        if body.mode == "real":
            require_workstation(request)
        who = service.user(request)
        return service.start(service.ctx(job_id, who), service.token_of(request), who["name"], mode=body.mode, dry_run=True, authorization=body.authorization,
                             resume_from=None, confirm_unknown=False, speed=body.speed)

    @app.post("/api/jobs/{job_id}/run", status_code=202)
    def run(job_id: int, body: RunIn, request: Request) -> dict[str, Any]:
        if body.mode == "real":
            require_workstation(request)
        who = service.user(request)
        return service.start(service.ctx(job_id, who), service.token_of(request), who["name"], mode=body.mode, dry_run=False, authorization=body.authorization,
                             resume_from=body.resume_from, confirm_unknown=body.confirm_unknown, speed=body.speed,
                             restart=body.restart)

    @app.post("/api/jobs/{job_id}/align-start")
    def align_start(job_id: int, body: AlignIn, request: Request) -> dict[str, Any]:
        """Bring the pen to the job's start point (or, with `corner`, down to that sheet corner for mounting the pen), from this
        computer. The backend takes a REAL ALIGN_START only from the app that started the agent (D03 / 1a); an agent started by
        hand moves the real arm through this local route instead."""
        if body.mode == "real":
            require_workstation(request)
        who = service.user(request)
        # this route never goes through the backend: the move is written here, and sent later (backfill)
        started, rec = time.time(), {"move_id": f"{time.strftime('%Y%m%d-%H%M%S')}-j{job_id}-{uuid.uuid4().hex[:6]}",
                                     "job_id": job_id, "mode": body.mode.upper(), "corner": (body.corner or None) and str(body.corner).upper(),
                                     "by": who.get("name") if isinstance(who, dict) else None}
        try:
            res = service.do_align(service.ctx(job_id, who), body.mode, body.authorization, corner=body.corner)
        except ApiError as exc:
            service.backfill.motions.write(**rec, started=started, ended=time.time(), ok=False, error_code=exc.code,
                                           error_message=exc.message)
            raise
        except Exception as exc:                                         # noqa: BLE001 - recorded, then raised as before
            service.backfill.motions.write(**rec, started=started, ended=time.time(), ok=False, error_code="AGENT_ERROR",
                                           error_message=str(exc)[:500])
            raise
        dist = res.get("distance_mm") if isinstance(res, dict) else None
        service.backfill.motions.write(**rec, started=started, ended=time.time(), ok=bool(res.get("moved", True)),
                                       distance_mm=round(float(dist), 1) if isinstance(dist, (int, float)) else None)
        return res

    @app.get("/api/jobs/{job_id}/log")
    def log(job_id: int, request: Request, tail: int = 200) -> dict[str, Any]:
        service.guard("view", request)
        return service.job_log(job_id, tail)

    return app


def write_real_enable(run_dir: Path, job_id: int, minutes: int, by: str, *, waive_dry_run: bool = False) -> dict[str, Any]:
    """The one writer of the REAL switch (the CLI at the workstation and the REAL_ENABLE command from the web)."""
    if not 1 <= int(minutes) <= REAL_ENABLE_MAX_MINUTES:
        raise ApiError(422, "MINUTES_OUT_OF_RANGE", f"Số phút phải từ 1 tới {REAL_ENABLE_MAX_MINUTES}.")
    now = time.time()
    data = {"job_id": int(job_id), "expires_at": now + int(minutes) * 60, "enabled_by": str(by)[:80], "enabled_at": now,
            "waive_dry_run": bool(waive_dry_run)}
    f = Path(run_dir) / REAL_ENABLE_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data), encoding="utf-8")
    return data


def stop_safely(service: "AgentService", reason: str, *, wait_s: float = 30.0) -> bool:
    """Stop whatever moves (a run or an alignment) the normal way: finish the stroke, lift the pen, wait until idle.
    Returns True when the agent is idle. Used when the desktop app that started the agent closes."""
    if service.align_ctl is not None:
        service.align_ctl.request_stop(reason)
    if service._busy and service.hub.runner is not None:
        service.hub.runner.stop(reason)
    end = time.monotonic() + wait_s
    while service._busy and time.monotonic() < end:
        time.sleep(0.2)
    return not service._busy


def wait_for_process_exit(pid: int, poll_s: float = 1.0) -> None:
    """Blocks until process `pid` is gone (Windows: waits on its handle; elsewhere: polls)."""
    import os
    import sys
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, int(pid))                # SYNCHRONIZE
        if not h:
            return                                                    # already gone (or not ours): treat as gone
        try:
            k.WaitForSingleObject(h, 0xFFFFFFFF)
        finally:
            k.CloseHandle(h)
        return
    while True:
        try:
            # RB-11: a process that has exited but was not collected by its parent yet (a zombie) still answers kill(pid, 0),
            # so waiting for one of OUR OWN children never ended. Ask the kernel without collecting it (WNOWAIT).
            if hasattr(os, "waitid"):
                try:
                    if os.waitid(os.P_PID, int(pid), os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                        return
                except ChildProcessError:
                    pass                                              # not our child: the signal probe below decides
            os.kill(int(pid), 0)
        except OSError:
            return
        time.sleep(poll_s)


def watch_parent(service: "AgentService", on_exit: Callable[[], None], *, stream: Any = None, parent_pid: int | None = None,
                 exit_fn: Callable[[int], Any] | None = None, wait_exit: Callable[[int], None] | None = None) -> list[threading.Thread]:
    """The desktop app runs the agent. It stops it by writing `STOP` on stdin; if the app itself goes away (closed, crashed, killed)
    its process ends and stdin may close. Any of these: stop safely, give the robot session back, exit. A hard kill would leave the
    robot held until the backend sees the agent offline. (On Windows a pipe end can outlive the app when another child inherited it,
    so the app's process id is watched too.)"""
    import os
    import sys
    once = threading.Lock()

    def say(msg: str) -> None:
        # The app may be gone with its end of our stdout: printing then raises. Nothing here may stop the shutdown.
        try:
            print(msg, flush=True)
        except Exception:                                             # noqa: BLE001
            pass

    def shutdown(why: str) -> None:
        if not once.acquire(blocking=False):
            return
        try:
            say(f"{why}: stopping safely")
            from vhrs_agent import bridge
            bridge.SHUTTING_DOWN.set()                                # S3: nothing on the way out waits for the backend
            if not stop_safely(service, why):
                say("Still busy after 30 s: exiting anyway; stand by the E-Stop")
            on_exit()
        except Exception as exc:                                      # noqa: BLE001 - exit anyway: an agent left behind holds the robot
            say(f"Shutdown error: {type(exc).__name__}: {exc}")
        finally:
            (exit_fn or os._exit)(0)

    def read_stdin() -> None:
        src = stream or sys.stdin
        try:
            while True:
                line = src.readline()
                if not line:
                    break
                if line.strip().upper() == "STOP":
                    shutdown("The desktop app stopped the agent")
                    return
        except (OSError, ValueError):
            pass
        shutdown("The desktop app closed the agent")

    def watch_pid() -> None:
        (wait_exit or wait_for_process_exit)(int(parent_pid))
        shutdown(f"The desktop app (pid {parent_pid}) is gone")

    threads = [threading.Thread(target=read_stdin, daemon=True, name="parent-stdin")]
    if parent_pid:
        threads.append(threading.Thread(target=watch_pid, daemon=True, name="parent-pid"))
    for t in threads:
        t.start()
    return threads


def serve(cfg: ServerConfig, *, stop_on_stdin_eof: bool = False, parent_pid: int | None = None) -> None:  # pragma: no cover
    import os

    import uvicorn
    service = AgentService(cfg)
    key = os.environ.get("VHRS_AGENT_KEY") or cfg.agent_key
    email, password = os.environ.get("VHRS_TECH_EMAIL"), os.environ.get("VHRS_TECH_PASSWORD")
    link = None
    provider = None
    if email and password and not key:                                # the desktop app: log in, get a short-lived key, renew it
        from vhrs_agent.link import LinkClient
        from vhrs_agent.session_key import SessionKeyError, SessionKeyProvider, workstation_instance_id
        provider = SessionKeyProvider(cfg.backend_url, email, password, robot_id=cfg.robot_id,
                                      instance_id=workstation_instance_id(cfg.run_dir),
                                      refresh_token=os.environ.get("VHRS_TECH_REFRESH_TOKEN") or None)
        try:
            provider.start()
        except SessionKeyError as exc:
            raise SystemExit(f"Cannot take control of the robot: {exc}")
        link = LinkClient(service, provider=provider)
        threading.Thread(target=link.run_forever, daemon=True, name="backend-link").start()
        print(f"Backend link ON (session of {email} on robot {provider.robot_id}); the key renews itself")
        if not provider.app_session:
            print("Note: the agent signed in on its own, not with the app's session: REAL run, dry run and align from the app "
                  "will be refused (REAL_ONLY_AT_WORKSTATION). Sign out, sign in again and restart the agent from the app.")
        code = os.environ.get("VHRS_SCREEN_CODE", "")
        if len(code) >= 16:                                           # the app signs the screen in with this code
            service.screen_login = (code, email, password, os.environ.get("VHRS_TECH_REFRESH_TOKEN") or None)
        service.link_owner = email.lower()
    elif key:
        from vhrs_agent.link import LinkClient
        link = LinkClient(service, key=key)
        threading.Thread(target=link.run_forever, daemon=True, name="backend-link").start()
        print(f"Backend link ON: calling out to {cfg.backend_url} (commands from the app arrive here)")
    else:
        print("Backend link OFF: no agent key (VHRS_AGENT_KEY) and no technician login (VHRS_TECH_EMAIL/VHRS_TECH_PASSWORD); only the LAN API")
    if stop_on_stdin_eof or parent_pid:
        watch_parent(service, lambda: provider.release() if provider is not None else None, parent_pid=parent_pid)
    if cfg.lan_server:
        print(f"Workstation screen on http://{cfg.host}:{cfg.port}/", flush=True)
    if not cfg.lan_server:
        if link is None:
            raise SystemExit("lan_server is false but there is no agent key: nothing to serve.")
        try:
            threading.Event().wait()
        finally:
            if provider is not None:
                provider.release()
        return
    try:
        uvicorn.run(create_server_app(service), host=cfg.host, port=cfg.port, log_level="warning",
                    ssl_certfile=cfg.tls_certfile, ssl_keyfile=cfg.tls_keyfile)
    finally:
        if provider is not None:
            provider.release()
