"""Live force of a robot's pen over WebSocket (docs/FORCE_MONITORING.md, "Kênh trực tiếp qua BE").

    WS  /api/v1/technician/robots/{id}/force/ingest    the Robot Agent of that robot sends the Hall signal
    WS  /api/v1/manager/robots/{id}/force/stream       a Manager watches
    WS  /api/v1/technician/robots/{id}/force/stream    the robot's technician watches
    GET /api/v1/manager/robots/{id}/force , /api/v1/technician/robots/{id}/force     the same picture, once

A WebSocket cannot carry an Authorization header from a browser and a token in the URL ends up in logs, so the FIRST
message of every socket is `{"type": "auth", "token": "..."}`. Nothing is sent or accepted before it.
Close codes: 4401 not authenticated, 4403 not allowed for this robot, 4400 bad message, 4409 another agent took over.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.api.deps import SessionDep, client_ip, require_roles
from app.core import security
from app.core.errors import AppError
from app.db.session import _factory
from app.models.account import Account, AccountStatus, RoleCode
from app.repositories.sessions import SessionRepository
from app.services import force_live
from app.services.robot_link import agent_identity
from app.services.robot_ops import RobotOpsService

router = APIRouter(tags=["Robot operations"])
AUTH_TIMEOUT_S = 10.0
MAX_MESSAGE = 64_000
_sources: dict[int, WebSocket] = {}                 # the one agent socket per robot


def _agent_robot(token: str, robot_id: int) -> Any:
    """The calibration table of the robot this agent key belongs to; raises when the key is not this robot's."""
    with _factory()() as session:
        ident = agent_identity(session, token)
        if ident.robot_id != robot_id:
            raise AppError(403, "AGENT_WRONG_ROBOT", "Khoá agent này thuộc robot khác.")
        return force_live.active_table(session, robot_id)


def _watcher_allowed(token: str, robot_id: int, roles: tuple[str, ...]) -> None:
    if token.startswith("vhrs_ak_"):
        raise AppError(403, "AGENT_ROUTE_NOT_ALLOWED", "Khoá agent không dùng để xem.")
    payload = security.decode_token(token, security.ACCESS)
    try:
        sid = uuid.UUID(str(payload.get("sid")))
    except ValueError as exc:
        raise AppError(401, "NOT_AUTHENTICATED", "Phiên đăng nhập không còn hiệu lực.") from exc
    with _factory()() as session:
        acc = SessionRepository(session).active_account(sid, int(payload["sub"]))
        if (acc is None or acc.status != AccountStatus.ACTIVE
                or (acc.locked_until and acc.locked_until > datetime.now(timezone.utc))):
            raise AppError(401, "NOT_AUTHENTICATED", "Phiên đăng nhập không còn hiệu lực.")
        if acc.role.code not in roles:
            raise AppError(403, "FORBIDDEN", "Không có quyền xem lực của robot này.")
        RobotOpsService(session, acc)._robot(robot_id)              # a technician: only a robot of theirs (404 otherwise)


async def _first_message_token(ws: WebSocket) -> str | None:
    try:
        raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S)
        msg = json.loads(raw)
        if isinstance(msg, dict) and msg.get("type") == "auth" and isinstance(msg.get("token"), str):
            return msg["token"]
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
        pass
    return None


async def _refuse(ws: WebSocket, exc: AppError) -> None:
    await ws.send_json({"type": "error", "code": exc.code, "message": exc.message})
    await ws.close(code=4401 if exc.status == 401 else 4403)


@router.websocket("/technician/robots/{robot_id}/force/ingest")
async def force_ingest(ws: WebSocket, robot_id: int) -> None:
    await ws.accept()
    token = await _first_message_token(ws)
    if token is None:
        await ws.close(code=4401)
        return
    try:
        table = await run_in_threadpool(_agent_robot, token, robot_id)
    except AppError as exc:
        await _refuse(ws, exc)
        return
    old = _sources.get(robot_id)
    if old is not None:                                             # the agent reconnected: the older socket gives way
        try:
            await old.close(code=4409)
        except Exception:                                           # noqa: BLE001 - it is already gone
            pass
    _sources[robot_id] = ws
    opened = False
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > MAX_MESSAGE:
                await ws.close(code=4400)
                return
            msg = json.loads(raw)
            kind = msg.get("type") if isinstance(msg, dict) else None
            if kind == "hello":
                hello = {k: msg.get(k) for k in ("device_id", "firmware", "calibration_version", "simulated", "rate_hz")}
                hello["mode"] = msg.get("mode") if msg.get("mode") in ("FORCE", "THRESHOLD") else None
                # the workstation may just have saved a new calibration: read ours again before comparing versions
                table = await run_in_threadpool(_agent_robot, token, robot_id)
                force_live.hub.source_opened(robot_id, hello, table)
                opened = True
                await ws.send_json({"type": "ready", "calibration": force_live.hub.robot(robot_id).calibration()[0]})
            elif kind == "samples" and opened:
                force_live.hub.ingest(robot_id, msg)
            else:
                await ws.close(code=4400)
                return
    except WebSocketDisconnect:
        pass
    except (ValueError, TypeError, KeyError, IndexError):
        await ws.close(code=4400)
    except AppError as exc:                                         # the key was revoked meanwhile
        await _refuse(ws, exc)
    finally:
        if _sources.get(robot_id) is ws:
            _sources.pop(robot_id, None)
            force_live.hub.source_closed(robot_id)


async def _stream(ws: WebSocket, robot_id: int, roles: tuple[str, ...]) -> None:
    await ws.accept()
    token = await _first_message_token(ws)
    if token is None:
        await ws.close(code=4401)
        return
    try:
        await run_in_threadpool(_watcher_allowed, token, robot_id, roles)
    except AppError as exc:
        await _refuse(ws, exc)
        return
    q = force_live.hub.watch(robot_id)
    try:
        await ws.send_json({"type": "snapshot", **force_live.hub.snapshot(robot_id)})
        while True:
            try:
                frame = await asyncio.wait_for(q.get(), force_live.STALE_AFTER_S)
            except asyncio.TimeoutError:                            # nothing new: say how things stand (stale, offline)
                frame = {"type": "status", "status": force_live.hub.snapshot(robot_id, series=False)}
            await ws.send_json(frame)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        force_live.hub.unwatch(robot_id, q)


@router.websocket("/manager/robots/{robot_id}/force/stream")
async def force_stream_manager(ws: WebSocket, robot_id: int) -> None:
    await _stream(ws, robot_id, (RoleCode.MANAGER.value,))


@router.websocket("/technician/robots/{robot_id}/force/stream")
async def force_stream_technician(ws: WebSocket, robot_id: int) -> None:
    await _stream(ws, robot_id, (RoleCode.TECHNICAL_STAFF.value,))


TechDep = Annotated[Account, Depends(require_roles(RoleCode.TECHNICAL_STAFF.value))]
ManagerDep = Annotated[Account, Depends(require_roles(RoleCode.MANAGER.value))]
LIVE_DOC = ("Lực đầu bút do Robot Agent của robot chuyển lên qua WebSocket, BE đổi ra Newton bằng hồ sơ hiệu chuẩn đang dùng. Chỉ để HIỂN "
            "THỊ: luật dừng chạy tại máy trạm. `connected=false` = agent chưa gửi; `fresh=false` = dữ liệu cũ hơn 2 giây; "
            "`calibration` khác `VALID` thì `force_n` là null (không bao giờ là 0): CALIBRATION_REQUIRED, CALIBRATION_MISMATCH "
            "(máy trạm đang dùng hồ sơ khác hồ sơ trên BE), SIMULATED, THRESHOLD_ONLY (máy trạm chỉ theo dõi hai ngưỡng của tín hiệu thô, "
            "không đo lực: state là THRESHOLD_WATCH, HIGH_FORCE = quá ngưỡng cảnh báo, CRITICAL_FORCE = quá ngưỡng dừng). `series`: [t_unix, seq, signal, force_n|null, state, phase].")


@router.get("/manager/robots/{robot_id}/force", summary="Lực đầu bút hiện tại của một robot (Manager)", description=LIVE_DOC)
def force_now_manager(robot_id: int, session: SessionDep, manager: ManagerDep, request: Request,
                      series: bool = Query(False)) -> dict[str, Any]:
    RobotOpsService(session, manager, client_ip(request))._robot(robot_id)
    return force_live.hub.snapshot(robot_id, series=series)


@router.get("/technician/robots/{robot_id}/force", summary="Lực đầu bút hiện tại của một robot của tôi", description=LIVE_DOC)
def force_now_technician(robot_id: int, session: SessionDep, tech: TechDep, request: Request,
                         series: bool = Query(False)) -> dict[str, Any]:
    RobotOpsService(session, tech, client_ip(request))._robot(robot_id)
    return force_live.hub.snapshot(robot_id, series=series)
