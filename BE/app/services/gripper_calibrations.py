"""Calibration profiles of the gripper's Hall force sensor, per robot (migration 0045).

The workstation measures and builds the profile (robot_agent `build_profile`: reference forces, repeat measurements, an
independent check point). The backend is the record, not the judge of the physics; it still refuses what can never be a
real profile, so a hand-made request cannot register one: no rest point, a table that is not monotonic, no measured
quality, no reference device, or a profile of the pretend sensor.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.account import Account
from app.models.ops import GripperCalibration
from app.services import audit
from app.services.robot_ops import RobotOpsService

QUALITY_KEYS = ("levels", "check_points", "max_error_mn", "repeatability_mn")


def _bad(message: str, details: Any = None) -> AppError:
    return AppError(422, "INVALID_GRIPPER_CALIBRATION", message, details)


def check_profile(p: dict[str, Any]) -> tuple[list[tuple[float, float]], dict[str, Any], datetime]:
    """The table sorted by signal, the quality block and the calibration time; raises 422 otherwise."""
    if p.get("simulated"):
        raise _bad("Hồ sơ của cảm biến mô phỏng không được ghi nhận.")
    for key in ("device_id", "version", "reference"):
        if not isinstance(p.get(key), str) or not p[key].strip():
            raise _bad(f"Hồ sơ hiệu chuẩn thiếu {key}.")
    if len(p["device_id"]) > 40 or len(p["version"]) > 20:
        raise _bad("device_id hoặc version quá dài.")
    try:
        pts = sorted((float(s), float(f)) for s, f in p["points"])
        noise = float(p["rest_noise"])
    except (KeyError, TypeError, ValueError):
        raise _bad("Hồ sơ hiệu chuẩn cần points [[tín hiệu, mN]...] và rest_noise.") from None
    forces = [f for _, f in pts]
    rising = all(b > a for a, b in zip(forces, forces[1:]))
    falling = all(b < a for a, b in zip(forces, forces[1:]))
    if len(pts) < 4 or len({s for s, _ in pts}) != len(pts) or not (rising or falling) or min(forces) != 0 or noise < 0:
        raise _bad("Bảng hiệu chuẩn cần điểm nghỉ 0 mN, ít nhất 3 mức lực, tín hiệu không trùng và lực đơn điệu.")
    q = p.get("quality")
    if not isinstance(q, dict) or any(not isinstance(q.get(k), (int, float)) or isinstance(q.get(k), bool) for k in QUALITY_KEYS):
        raise _bad("Hồ sơ hiệu chuẩn thiếu kết quả đo chất lượng (quality).", {"required": list(QUALITY_KEYS)})
    if q["levels"] < 3 or q["check_points"] < 1:
        raise _bad("Hiệu chuẩn cần ít nhất 3 mức lực và 1 điểm kiểm tra độc lập.")
    try:
        at = datetime.fromisoformat(str(p["calibrated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        raise _bad("Hồ sơ hiệu chuẩn thiếu calibrated_at hợp lệ.") from None
    return pts, q, at if at.tzinfo else at.replace(tzinfo=timezone.utc)


class GripperCalibrationService:
    def __init__(self, session: Session, actor: Account, ip: str | None = None):
        self.session, self.actor, self.ip = session, actor, ip
        self.ops = RobotOpsService(session, actor, ip)

    def save(self, robot_id: int, profile: dict[str, Any]) -> tuple[GripperCalibration, bool]:
        """(row, created). Sending the same version again changes nothing."""
        robot = self.ops._robot(robot_id, write=True, lock=True)
        pts, quality, at = check_profile(profile)
        same = self.session.scalar(select(GripperCalibration).where(GripperCalibration.robot_id == robot.id,
                                                                    GripperCalibration.version == profile["version"]))
        if same is not None:
            return same, False
        now = datetime.now(timezone.utc)
        old = self.session.scalar(select(GripperCalibration).where(GripperCalibration.robot_id == robot.id,
                                                                   GripperCalibration.is_active.is_(True)).with_for_update())
        if old is not None:
            old.is_active, old.retired_at, old.retired_reason = False, now, "Thay bằng lần hiệu chuẩn mới."
            self.session.flush()

        def text(key: str, limit: int) -> str | None:
            v = profile.get(key)
            return str(v)[:limit] if v else None

        row = GripperCalibration(robot_id=robot.id, device_id=profile["device_id"], version=profile["version"],
                                 firmware=text("firmware", 30), sensor_model=text("sensor_model", 80), gripper_id=text("gripper_id", 80),
                                 method=text("method", 30) or "piecewise_linear", profile=profile, quality=quality,
                                 max_force_n=Decimal(str(round(max(f for _, f in pts) / 1000.0, 3))), reference=profile["reference"].strip(),
                                 is_active=True, calibrated_by=self.actor.id, calibrated_at=at)
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        audit.record(self.session, actor_id=self.actor.id, action="GRIPPER_CALIBRATION_SAVE", entity_type="gripper_calibration",
                     entity_id=row.id, new={"robot_id": robot.id, "device_id": row.device_id, "version": row.version,
                                            "max_force_n": float(row.max_force_n), "quality": quality,
                                            "replaces": old.id if old else None}, ip=self.ip)
        return row, True

    def list(self, robot_id: int) -> list[GripperCalibration]:
        robot = self.ops._robot(robot_id)
        return list(self.session.scalars(select(GripperCalibration).where(GripperCalibration.robot_id == robot.id)
                                         .order_by(GripperCalibration.is_active.desc(), GripperCalibration.calibrated_at.desc())))

    def retire(self, calibration_id: int, reason: str) -> GripperCalibration:
        """Manager: the gripper changed (sensor, magnet, spring, mounting) or the sensor drifted; the profile no longer holds."""
        row = self.session.scalar(select(GripperCalibration).where(GripperCalibration.id == calibration_id).with_for_update())
        if row is None:
            raise AppError(404, "GRIPPER_CALIBRATION_NOT_FOUND", "Không tìm thấy hồ sơ hiệu chuẩn.")
        if not reason.strip():
            raise AppError(422, "REASON_REQUIRED", "Cần nêu lý do ngừng dùng hồ sơ hiệu chuẩn.")
        if not row.is_active:
            raise AppError(409, "GRIPPER_CALIBRATION_RETIRED", "Hồ sơ hiệu chuẩn này đã ngừng dùng.")
        row.is_active, row.retired_at, row.retired_reason = False, datetime.now(timezone.utc), reason.strip()
        audit.record(self.session, actor_id=self.actor.id, action="GRIPPER_CALIBRATION_RETIRE", entity_type="gripper_calibration",
                     entity_id=row.id, new={"robot_id": row.robot_id, "version": row.version}, reason=reason.strip(), ip=self.ip)
        self.session.flush()
        self.session.refresh(row)
        return row
