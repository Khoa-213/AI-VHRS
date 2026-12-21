"""Gripper force sensor (Hall + ESP32): calibration profiles per robot and the "force above the writing band" warning
(owner request 2026-12-09, decisions IOT-04 "the force is computed on the Robot Agent" and "apply to Supabase").

* `gripper_calibrations`: one row per calibration of the Hall sensor on a robot's gripper, as measured at the workstation
  against a reference force (signal -> mN table, the measured quality, who and when, the reference device used). The
  workstation keeps the profile it converts with; this table is the record: which profile a run's `summary.gripper
  .calibration_version` points at, the history, and what the Manager sees. At most one active row per robot; a new one
  retires the previous one. Nothing here is a default: the table starts empty and a robot without a row is NOT calibrated.
* `alert_catalog` gets `FORCE_HIGH` (level 2): the force stayed above the pen's F_max while writing, below F_hard. The arm
  keeps writing; the technician is told. Existing rows are not touched.

Additive. Rollback: `alembic downgrade 0044` (drops the table; removes the FORCE_HIGH row only when no alert uses it).

Revision ID: 0045
Revises: 0044
"""
import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

DDL = [
    """CREATE TABLE IF NOT EXISTS gripper_calibrations (
         id BIGSERIAL PRIMARY KEY,
         robot_id BIGINT NOT NULL REFERENCES robots(id),
         device_id VARCHAR(40) NOT NULL,
         version VARCHAR(20) NOT NULL,
         firmware VARCHAR(30),
         sensor_model VARCHAR(80),
         gripper_id VARCHAR(80),
         method VARCHAR(30) NOT NULL,
         profile JSONB NOT NULL,
         quality JSONB NOT NULL,
         max_force_n NUMERIC(6,3) NOT NULL CHECK (max_force_n > 0),
         reference TEXT NOT NULL,
         is_active BOOLEAN NOT NULL DEFAULT TRUE,
         retired_at TIMESTAMPTZ,
         retired_reason TEXT,
         calibrated_by BIGINT NOT NULL REFERENCES accounts(id),
         calibrated_at TIMESTAMPTZ NOT NULL,
         created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT uq_gripper_calibration_version UNIQUE (robot_id, version)
       )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_gripper_calibration_active ON gripper_calibrations (robot_id) WHERE is_active",
    "ALTER TABLE gripper_calibrations ENABLE ROW LEVEL SECURITY",
    "COMMENT ON TABLE gripper_calibrations IS 'Hall sensor -> force calibration of a robot''s gripper, measured at the "
    "workstation against a reference force; at most one active row per robot'",
]


def upgrade() -> None:
    conn = op.get_bind()
    for stmt in DDL:
        conn.exec_driver_sql(stmt)
    conn.execute(sa.text("""INSERT INTO alert_catalog (code, level, title_vi, action_vi, estop_advised, notify_roles, send_email)
                            VALUES ('FORCE_HIGH', 2, :title, :action, false, :roles, false) ON CONFLICT (code) DO NOTHING"""),
                 dict(title="Lực bút cao hơn vùng viết của loại bút này (chưa tới giới hạn dừng).",
                      action="Theo dõi biểu đồ lực; kiểm tra giấy có bị cộm hoặc bút lắp lệch. Robot vẫn đang viết.",
                      roles=["TECHNICAL_STAFF"]))


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE IF EXISTS gripper_calibrations")
    conn.exec_driver_sql("DELETE FROM alert_catalog c WHERE c.code = 'FORCE_HIGH' "
                         "AND NOT EXISTS (SELECT 1 FROM robot_alerts a WHERE a.code = c.code)")
