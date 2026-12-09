"""The one interface the job runner uses to move a robot. Three adapters implement it: MOCK, SIM and REAL (Fairino)."""
from __future__ import annotations

import enum
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np


class Mode(str, enum.Enum):
    MOCK = "MOCK"        # no kinematics, instant: exercises the software flow only
    SIM = "SIM"          # our own kinematic timing model: NOT the vendor's simulator and NOT a robot
    REAL = "REAL"        # the FAIRINO controller; only after the operator's per-job authorization


class RobotError(Exception):
    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


class CommunicationLost(RobotError):
    """The link broke; what the robot did with the last command is unknown. The runner never resends it."""


def not_ready(robot: Any) -> tuple[str, dict[str, Any] | None]:
    """ROBOT_NOT_READY in words, from what the robot's last heartbeat read (`last_health`, REAL only): which of no answer,
    an E-Stop or a controller error it was, and what the operator does about it. Owner 2026-12-08: a controller error such as
    "The slave status of the control box is inconsistent with the set value" (after an E-Stop during a move) is cleared only
    by switching the control box off and on, so the message says so; which error number that is was not documented, so the
    text names the case instead of matching a number."""
    h = getattr(robot, "last_health", None) or {}
    if h.get("unreachable"):
        return ("Robot không phản hồi: kiểm tra nguồn tủ điều khiển, cáp mạng và IP rồi thử lại.", h or None)
    parts: list[str] = []
    errs = h.get("controller_errors")
    if h.get("estop"):
        parts.append("E-Stop đang nhấn: nhả mọi nút E-Stop (pendant, tủ, nút rời), xoá cảnh báo trên web controller rồi thử lại.")
    if errs and list(errs) != [0, 0]:
        parts.append(f"Controller đang báo lỗi (mã chính {errs[0]}, mã phụ {errs[1]}): xem cảnh báo trên web controller "
                     "(biểu tượng ⚠) và bấm xoá. Nếu cảnh báo yêu cầu tắt nguồn và khởi động lại tủ (ví dụ \"slave status ... "
                     "inconsistent\", thường gặp sau khi nhấn E-Stop lúc robot đang chạy): nhả mọi E-Stop, tắt nguồn tủ điều "
                     "khiển, chờ 30 giây, bật lại, chờ khởi động xong, xoá cảnh báo, nhấc bút khỏi giấy bằng pendant nếu cần, "
                     "rồi thử lại.")
    if not parts:
        return ("Robot không phản hồi hoặc đang báo lỗi / dừng khẩn.", h or None)
    return (" ".join(parts), h)


class StopRequested(Exception):
    """Raised inside a motion when the operator (or a safety rule) asked to stop."""


@dataclass
class RobotInfo:
    mode: Mode
    model: str
    controller_version: str | None = None
    firmware_version: str | None = None
    sdk_version: str | None = None
    ip: str | None = None
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"mode": self.mode.value, "model": self.model, "controller_version": self.controller_version,
                "firmware_version": self.firmware_version, "sdk_version": self.sdk_version, "ip": self.ip, "note": self.note}


@dataclass
class Control:
    """Stop / pause flags shared between the operator side (viewer, CLI) and the motion loop."""
    stop: threading.Event = field(default_factory=threading.Event)
    paused: threading.Event = field(default_factory=threading.Event)
    pause_after_stroke: threading.Event = field(default_factory=threading.Event)   # lost link: pause where the pen is already lifted
    reason: str = ""

    def request_stop(self, reason: str) -> None:
        self.reason = self.reason or reason
        self.stop.set()

    def checkpoint(self) -> None:
        """Call between motion steps: raises StopRequested on stop, blocks while paused."""
        while self.paused.is_set() and not self.stop.is_set():
            self.stop.wait(0.05)
        if self.stop.is_set():
            raise StopRequested(self.reason or "stop")


TcpCallback = Callable[[np.ndarray, float], None]      # (xyz mm in the base frame, time s)


class RobotPort(ABC):
    mode: Mode

    @abstractmethod
    def connect(self) -> RobotInfo:
        """Open the link and READ identification. Must not enable the robot and must not move it."""

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def heartbeat(self) -> bool:
        """True while the link is alive and the controller reports no error and no emergency stop."""

    @abstractmethod
    def read_tcp(self) -> np.ndarray:
        """Current pen-tip position in the base frame, mm."""

    def read_joints(self) -> list[float] | None:
        """Joint angles in degrees for the 3D viewer, or None when this robot has no joint model (MOCK, simple SIM)."""
        return None

    def align_to(self, target_mm: np.ndarray, ctl: "Control", box=None, speed_mm_s: float | None = None) -> dict:
        """Bring the arm from where it is to `target_mm` with the fixed writing orientation (software robots just jump there).
        `speed_mm_s` lowers the speed below the configured cap (never raises it)."""
        raise NotImplementedError

    def check_start_ready(self) -> None:
        """Read-only adapter-specific start checks; raise RobotError if not ready."""

    def execution_signature(self) -> str | None:
        """Bind a REAL rehearsal to the adapter and its motion settings."""
        return None

    @abstractmethod
    def check_reachable(self, points_mm: np.ndarray) -> list[str]:
        """Joint-level reachability of sampled points WITHOUT moving (inverse kinematics). Returns problems."""

    @abstractmethod
    def execute(self, points_mm: np.ndarray, speeds_mm_s: np.ndarray, ctl: Control, on_tcp: TcpCallback) -> None:
        """Move the pen tip through `points_mm` at the given speeds. Raises StopRequested / CommunicationLost."""

    @abstractmethod
    def stop(self) -> None:
        """Software stop. NOT a replacement for the physical emergency stop."""
