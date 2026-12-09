"""Robot operations: runs, alerts, heartbeat, status (Technical Staff), health, process compliance and the alert catalogue (Manager).

The Robot Agent calls the technician routes with the technician's own token. Alerts are only NAMED by the agent: the level, the
sentence and the action come from the catalogue. A red alert (level 4) means "press the physical E-Stop now"; it is e-mailed in the
background to the technician and the Managers.
"""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response, status

from app.api.deps import AGENT_SESSION, Principal, PrincipalDep, SessionDep, client_ip, require_roles
from app.api.robot_schemas import (ActivityOut, WritingTimeOut, PenMoveBackfillIn, PenMoveBackfillOut, RunBackfillIn, RunBackfillOut, AlertOut, AlertRaiseIn, AlertResolveIn, CatalogOut, CatalogPatch, ChartsOut, ComplianceOut, HealthOut,
                                   GripperCalibrationIn, GripperCalibrationOut, HeartbeatIn, MyRobotsOut, RobotStatusOut, RunCloseIn, RunCloseOrphanIn, RunOpenIn,
                                   RunOut)
from app.api.ops_schemas import (PaperPositionCheckIn, PaperPositionCheckOut, PaperPositionIn, PaperPositionOut,
                                 PaperPositionRetireIn, PaperPositionsOut, PaperWritingAreaOut, WritingAreaIn,
                                 WritingAreaOut)
from app.api.schemas import ErrorOut, Page
from app.core.errors import AppError
from app.models.account import Account, RoleCode
from app.models.ops import RobotAlert
from app.services.gripper_calibrations import GripperCalibrationService
from app.services.paper_positions import PaperPositionService
from app.services.robot_charts import RobotChartsService
from app.services.robot_ops import OFFLINE_AFTER_S, RobotOpsService, dispatch_mail

technician_router = APIRouter(prefix="/technician", tags=["Robot operations"])
manager_router = APIRouter(prefix="/manager", tags=["Robot operations"])
TechDep = Annotated[Account, Depends(require_roles(RoleCode.TECHNICAL_STAFF.value))]
ManagerDep = Annotated[Account, Depends(require_roles(RoleCode.MANAGER.value))]
CONFLICT = {409: {"model": ErrorOut, "description": "JOB_STATE_CONFLICT / ROBOT_BUSY / RUN_ALREADY_CLOSED"}}


def _tech(session: SessionDep, tech: TechDep, request: Request) -> RobotOpsService:
    return RobotOpsService(session, tech, client_ip(request))


def _mgr(session: SessionDep, manager: ManagerDep, request: Request) -> RobotOpsService:
    return RobotOpsService(session, manager, client_ip(request))


TechSvc = Annotated[RobotOpsService, Depends(_tech)]
MgrSvc = Annotated[RobotOpsService, Depends(_mgr)]


def _alert_out(svc: RobotOpsService, rows: list[RobotAlert]) -> list[AlertOut]:
    from app.models.ops import Robot
    codes = {r.id: r.code for r in svc.session.query(Robot).filter(Robot.id.in_({a.robot_id for a in rows}))} if rows else {}
    out = []
    for a in rows:
        o = AlertOut.model_validate(a)
        o.robot_code = codes.get(a.robot_id, "")
        out.append(o)
    return out


def _flush_mail(svc: RobotOpsService, bg: BackgroundTasks) -> None:
    if svc.pending_mail:
        bg.add_task(dispatch_mail, list(svc.pending_mail))
        svc.pending_mail.clear()


def _reporting_agent(who: Principal) -> int:
    """L2 (audit review 2026-11-28): a robot run is evidence that the robot wrote, so it is reported by the Robot Agent with
    its own key, never with a person's login. Before, anyone signed in as the technician could open a run and close it DONE
    by hand (the API docs page is enough), and "written" counted it. A run the agent could not close is closed by a person
    as UNKNOWN through `close-orphan`, with a reason; a Manager records "written" through `finish-override`."""
    if who.session_id != AGENT_SESSION or who.agent_robot_id is None:
        raise AppError(403, "RUN_REPORT_AGENT_ONLY",
                       "Lần chạy robot chỉ do Robot Agent ở máy trạm báo về bằng khoá của agent, không nhận từ tài khoản người dùng. "
                       "Nếu máy trạm không báo được: đóng lần chạy treo kèm lý do, hoặc nhờ Quản lý ghi nhận viết xong thay.")
    return who.agent_robot_id


# ---------------------------------------------------------------------------------------------- Technical Staff
@technician_router.post("/jobs/{job_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED, responses=CONFLICT,
                        summary="Robot Agent mở một lần chạy (cả chạy thử pen-up). Chạy robot THẬT cần `authorized:true`")
def open_run(job_id: int, body: RunOpenIn, svc: TechSvc, who: PrincipalDep) -> RunOut:
    return RunOut.model_validate(svc.open_run(job_id, **body.model_dump(), agent_robot_id=_reporting_agent(who)))


@technician_router.patch("/runs/{run_id}", response_model=RunOut, responses=CONFLICT,
                         summary="Robot Agent đóng lần chạy với kết quả (DONE/STOPPED/FAULT/UNKNOWN/DRY_RUN_DONE/REFUSED); gọi lại cùng kết quả là idempotent")
def close_run(run_id: str, body: RunCloseIn, svc: TechSvc, who: PrincipalDep) -> RunOut:
    return RunOut.model_validate(svc.close_run(run_id, **body.model_dump(), agent_robot_id=_reporting_agent(who)))


@technician_router.post("/jobs/{job_id}/runs/backfill", response_model=RunBackfillOut, responses=CONFLICT,
                        summary="Robot Agent gửi bù một lần chạy chỉ có trong log máy trạm (chỉ để làm lịch sử, không tính là bằng chứng viết xong)")
def backfill_run(job_id: int, body: RunBackfillIn, svc: TechSvc, who: PrincipalDep) -> RunBackfillOut:
    run, created = svc.backfill_run(job_id, **body.model_dump(), agent_robot_id=_reporting_agent(who))
    return RunBackfillOut(run=RunOut.model_validate(run), created=created)


@technician_router.post("/jobs/{job_id}/pen-moves/backfill", response_model=PenMoveBackfillOut, responses=CONFLICT,
                        summary="Robot Agent gửi bù một lần đưa bút làm từ trang điều khiển ở máy trạm (không qua máy chủ)")
def backfill_pen_move(job_id: int, body: PenMoveBackfillIn, svc: TechSvc, who: PrincipalDep) -> PenMoveBackfillOut:
    cmd, created = svc.backfill_pen_move(job_id, **body.model_dump(), agent_robot_id=_reporting_agent(who))
    return PenMoveBackfillOut(command_id=cmd.id, created=created)


def _activity(session, actor: Account, robot_id, job_id, real_only, since, until, page, page_size) -> ActivityOut:
    from app.services.robot_activity import RobotActivityService
    data = RobotActivityService(session, actor).timeline(robot_id=robot_id, job_id=job_id, real_only=real_only, since=since,
                                                         until=until, offset=(page - 1) * page_size, limit=page_size)
    return ActivityOut(**data, page=page, page_size=page_size)


WRITING_DOC = ("Thời gian robot viết job này: chỉ các lần viết (không tính chạy thử, đưa bút, hay lúc bắt đầu job), mỗi lần với "
               "thời gian bút trên giấy (`writing_s`), nhấc / di chuyển / hạ bút (`pen_up_s`), chờ (`wait_s`) và cả lần chạy (`duration_s`), "
               "do agent đo quanh từng chuyển động. Lần chạy cũ chưa đo chỉ có `duration_s` (`measured: false`).")


@technician_router.get("/jobs/{job_id}/writing-time", response_model=WritingTimeOut, description=WRITING_DOC,
                       summary="Thời gian robot viết job của tôi")
def tech_writing_time(job_id: int, svc: TechSvc, session: SessionDep) -> WritingTimeOut:
    from app.services.robot_activity import job_writing_time
    svc._own_job(job_id)
    return WritingTimeOut(**job_writing_time(session, job_id))


@manager_router.get("/jobs/{job_id}/writing-time", response_model=WritingTimeOut, description=WRITING_DOC,
                    summary="Thời gian robot viết một job")
def mgr_writing_time(job_id: int, svc: MgrSvc, session: SessionDep) -> WritingTimeOut:
    from app.services.robot_activity import job_writing_time
    svc._own_job(job_id)
    return WritingTimeOut(**job_writing_time(session, job_id))


ACTIVITY_DOC = ("Nhật ký robot: mọi lần chạy (viết, chạy thử nhấc bút, bị từ chối), mọi lần đưa bút tới điểm đầu / xuống góc giấy, "
                "và lệnh chạy bị agent từ chối trước khi chạy; mới nhất trước. `summary` chỉ tính chuyển động thật (REAL), "
                "theo ngày của xưởng (giờ Việt Nam) và cả khoảng. Mặc định 30 ngày gần nhất, tối đa 366 ngày.")


@technician_router.get("/robot-activity", response_model=ActivityOut, description=ACTIVITY_DOC,
                       summary="Nhật ký robot của tôi (robot được giao và job của tôi)")
def tech_activity(session: SessionDep, tech: TechDep, robot_id: int | None = None, job_id: int | None = None,
                  real_only: bool = False, since: date | None = None, until: date | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> ActivityOut:
    return _activity(session, tech, robot_id, job_id, real_only, since, until, page, page_size)


@manager_router.get("/robot-activity", response_model=ActivityOut, description=ACTIVITY_DOC, summary="Nhật ký mọi robot")
def mgr_activity(session: SessionDep, manager: ManagerDep, robot_id: int | None = None, job_id: int | None = None,
                 real_only: bool = False, since: date | None = None, until: date | None = None,
                 page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> ActivityOut:
    return _activity(session, manager, robot_id, job_id, real_only, since, until, page, page_size)


ORPHAN = {409: {"model": ErrorOut, "description": "RUN_ALREADY_CLOSED / RUN_STILL_ACTIVE"},
          422: {"model": ErrorOut, "description": "REASON_REQUIRED"}}
ORPHAN_DOC = ("Khi máy trạm mất kết nối đúng lúc robot kết thúc, lần chạy vẫn mở trên máy chủ: robot bị báo bận "
                           "(`ROBOT_BUSY`) và job không ghi nhận viết xong được (`RUN_OPEN`). Endpoint này đóng lần chạy đó "
                           "với kết quả UNKNOWN, kèm lý do, có nhật ký. Bị từ chối (`409 RUN_STILL_ACTIVE`) khi máy trạm còn "
                           "báo robot đang chạy. Nếu sau đó máy trạm gửi được kết quả thật, kết quả thật thay cho UNKNOWN.")


def _close_orphan(session, actor: Account, request: Request, run_id: str, reason: str) -> RunOut:
    from app.services.robot_link import RobotLinkService
    return RunOut.model_validate(RobotLinkService(session, actor, client_ip(request)).close_orphan_run(run_id, reason))


@technician_router.post("/runs/{run_id}/close-orphan", response_model=RunOut, responses=ORPHAN, description=ORPHAN_DOC,
                        summary="Kỹ thuật viên đóng lần chạy mà máy trạm không đóng được (kết quả UNKNOWN, bắt buộc lý do)")
def close_orphan_run(run_id: str, body: RunCloseOrphanIn, session: SessionDep, tech: TechDep, request: Request) -> RunOut:
    return _close_orphan(session, tech, request, run_id, body.reason)


@manager_router.post("/runs/{run_id}/close-orphan", response_model=RunOut, responses=ORPHAN, description=ORPHAN_DOC,
                     summary="Quản lý đóng lần chạy mà máy trạm không đóng được (kết quả UNKNOWN, bắt buộc lý do)")
def close_orphan_run_manager(run_id: str, body: RunCloseOrphanIn, session: SessionDep, manager: ManagerDep, request: Request) -> RunOut:
    return _close_orphan(session, manager, request, run_id, body.reason)


@technician_router.post("/alerts", response_model=AlertOut, status_code=status.HTTP_201_CREATED,
                        summary="Báo một cảnh báo theo MÃ trong danh mục (mức, câu chữ, việc cần làm lấy từ danh mục). Mức 4 gửi email")
def raise_alert(body: AlertRaiseIn, svc: TechSvc, bg: BackgroundTasks) -> AlertOut:
    alert, _ = svc.raise_alert(robot_id=body.robot_id, code=body.code, job_id=body.job_id, run_key=body.run_id, details=body.details)
    _flush_mail(svc, bg)
    return _alert_out(svc, [alert])[0]


@technician_router.get("/alerts", response_model=Page[AlertOut], summary="Cảnh báo của các robot tôi đang phụ trách (mặc định: chưa xử lý)")
def tech_alerts(svc: TechSvc, bg: BackgroundTasks, open_only: Annotated[bool, Query(alias="open")] = True,
                robot_id: int | None = None, min_level: Annotated[int, Query(ge=1, le=4)] = 1, job_id: int | None = None,
                page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> Page[AlertOut]:
    svc.sweep_stale()
    _flush_mail(svc, bg)
    rows, total = svc.alerts(open_only=open_only, robot_id=robot_id, min_level=min_level, job_id=job_id,
                             offset=(page - 1) * page_size, limit=page_size)
    return Page(items=_alert_out(svc, rows), total=total, page=page, page_size=page_size)


@technician_router.post("/alerts/{alert_id}/ack", response_model=AlertOut, summary="Đã thấy cảnh báo (không đóng cảnh báo)")
def tech_ack(alert_id: int, svc: TechSvc) -> AlertOut:
    return _alert_out(svc, [svc.acknowledge(alert_id)])[0]


@technician_router.post("/alerts/{alert_id}/resolve", response_model=AlertOut,
                        summary="Đóng cảnh báo kèm ghi chú. Mức 4 (đỏ, E-Stop): kỹ thuật viên tự đóng được, mọi Manager nhận thông báo + email")
def tech_resolve(alert_id: int, body: AlertResolveIn, svc: TechSvc) -> AlertOut:
    return _alert_out(svc, [svc.resolve(alert_id, body.note)])[0]


@technician_router.put("/robots/{robot_id}/heartbeat", summary="Robot Agent báo còn sống (mỗi 1–5 giây): chế độ, phiên bản controller/SDK/agent")
def heartbeat(robot_id: int, body: HeartbeatIn, svc: TechSvc) -> dict:
    robot = svc.heartbeat(robot_id, **body.model_dump())
    return {"ok": True, "robot_id": robot.id, "offline_after_seconds": OFFLINE_AFTER_S}


# ---------------------------------------------------------------------------------------------- gripper force sensor (0045)
GRIPPER_ERRORS = {404: {"model": ErrorOut, "description": "ROBOT_NOT_FOUND / GRIPPER_CALIBRATION_NOT_FOUND"},
                  409: {"model": ErrorOut, "description": "GRIPPER_CALIBRATION_RETIRED"},
                  422: {"model": ErrorOut, "description": "INVALID_GRIPPER_CALIBRATION / REASON_REQUIRED"}}


@technician_router.post("/robots/{robot_id}/gripper-calibrations", response_model=GripperCalibrationOut, responses=GRIPPER_ERRORS,
                        summary="Ghi nhận hồ sơ hiệu chuẩn cảm biến lực Hall của gripper (đo tại máy trạm, có lực tham chiếu)",
                        description=("Máy trạm đo và dựng hồ sơ (tín hiệu Hall → mN) rồi gửi lên để lưu vết: lần chạy nào dùng hồ sơ nào "
                                     "(`robot_runs.summary.gripper.calibration_version`). Mỗi robot tối đa một hồ sơ đang dùng; hồ sơ mới "
                                     "thay hồ sơ cũ. Gửi lại cùng `version` không đổi gì (200). Từ chối hồ sơ thiếu điểm nghỉ, bảng không "
                                     "đơn điệu, thiếu kết quả đo chất lượng, thiếu thiết bị tham chiếu, hoặc của cảm biến mô phỏng."))
def save_gripper_calibration(robot_id: int, body: GripperCalibrationIn, session: SessionDep, tech: TechDep, request: Request,
                             response: Response) -> GripperCalibrationOut:
    row, created = GripperCalibrationService(session, tech, client_ip(request)).save(robot_id, body.profile)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return GripperCalibrationOut.model_validate(row)


@technician_router.get("/robots/{robot_id}/gripper-calibrations", response_model=list[GripperCalibrationOut], responses=GRIPPER_ERRORS,
                       summary="Hồ sơ hiệu chuẩn cảm biến lực của một robot của tôi (đang dùng trước, rồi lịch sử)")
def my_gripper_calibrations(robot_id: int, session: SessionDep, tech: TechDep, request: Request) -> list[GripperCalibrationOut]:
    return [GripperCalibrationOut.model_validate(r) for r in GripperCalibrationService(session, tech, client_ip(request)).list(robot_id)]


@manager_router.get("/robots/{robot_id}/gripper-calibrations", response_model=list[GripperCalibrationOut], responses=GRIPPER_ERRORS,
                    summary="Hồ sơ hiệu chuẩn cảm biến lực của một robot (Manager xem; danh sách rỗng = robot chưa hiệu chuẩn lực)")
def gripper_calibrations(robot_id: int, session: SessionDep, manager: ManagerDep, request: Request) -> list[GripperCalibrationOut]:
    return [GripperCalibrationOut.model_validate(r) for r in GripperCalibrationService(session, manager, client_ip(request)).list(robot_id)]


@manager_router.post("/gripper-calibrations/{calibration_id}/retire", response_model=GripperCalibrationOut, responses=GRIPPER_ERRORS,
                     summary="Manager ngừng dùng một hồ sơ hiệu chuẩn lực (đổi cảm biến, nam châm, lò xo, gá lắp, hoặc phát hiện trôi)")
def retire_gripper_calibration(calibration_id: int, body: PaperPositionRetireIn, session: SessionDep, manager: ManagerDep,
                               request: Request) -> GripperCalibrationOut:
    return GripperCalibrationOut.model_validate(GripperCalibrationService(session, manager, client_ip(request)).retire(calibration_id, body.reason))


# ---------------------------------------------------------------------------------------------- saved paper positions (0036)
POSITION_ERRORS = {404: {"model": ErrorOut, "description": "ROBOT_NOT_FOUND / PAPER_NOT_FOUND / PAPER_POSITION_NOT_FOUND"},
                   409: {"model": ErrorOut, "description": "PAPER_POSITION_RETIRED"},
                   422: {"model": ErrorOut, "description": "INVALID_PROBE_POINTS / PROBE_CHECK_POINT_REQUIRED / PROBE_ORDER_MIRRORED / "
                                                           "SHEET_SIZE_MISMATCH / PROBE_NOT_ON_PLANE / INVALID_CONFIG / REASON_REQUIRED / "
                                                           "PAPER_SIZE_REQUIRED / PAPER_SIZE_CONFLICT / CORNER_OFF_RECTANGLE"}}


def _positions(session: SessionDep, who: Account, request: Request) -> PaperPositionService:
    return PaperPositionService(session, who, client_ip(request))


@technician_router.get("/robots/{robot_id}/paper-positions", response_model=PaperPositionsOut, responses=POSITION_ERRORS,
                       summary="Toạ độ giấy đã lưu của một robot của tôi, theo khổ giấy, kèm cờ khổ nào đã đo")
def my_paper_positions(robot_id: int, session: SessionDep, tech: TechDep, request: Request,
                       include_retired: bool = Query(False)) -> PaperPositionsOut:
    return PaperPositionsOut(**_positions(session, tech, request).list(robot_id, include_retired=include_retired))


@technician_router.post("/robots/{robot_id}/paper-positions", response_model=PaperPositionOut, responses=POSITION_ERRORS,
                        status_code=status.HTTP_201_CREATED,
                        summary="Lưu toạ độ một khổ giấy (A4/A5/A6 hoặc RỘNGxCAO) trên robot (4 góc đã đo + khối thông số chuyển động). Bản mới thay bản đang dùng",
                        description=("Kiểm chặt hơn hiệu chuẩn của một job vì toạ độ này được dùng lại: ít nhất 4 điểm, không quay "
                                     "ngược chiều, và P0-P1 / P0-P2 phải khớp chiều rộng / chiều cao của khổ giấy (sai lệch tối đa "
                                     "10 mm). 0038: lưu hình chữ nhật đúng khổ khớp nhất với 4 góc (`probe_points`) và góc đo gốc "
                                     "(`measured_points`); góc lệch quá 3 mm → 422 CORNER_OFF_RECTANGLE. Robot phải là robot được "
                                     "giao cho kỹ thuật viên, hoặc đang có job của họ."))
def save_paper_position(robot_id: int, body: PaperPositionIn, session: SessionDep, tech: TechDep, request: Request) -> PaperPositionOut:
    svc = _positions(session, tech, request)
    row = svc.save(robot_id, paper_size=body.paper_size, paper_type_id=body.paper_type_id, probe_points=body.probe_points,
                   frame_transform=body.frame_transform, note=body.note)
    return PaperPositionOut(**svc.out([row])[0])


@technician_router.post("/robots/{robot_id}/paper-positions/check", response_model=PaperPositionCheckOut,
                        responses=POSITION_ERRORS,
                        summary="Kiểm 4 góc vừa đo, không lưu: hình chữ nhật đúng khổ giấy khớp nhất và độ lệch từng góc",
                        description=("0038: góc đo tay không tạo thành hình chữ nhật. Trả về các góc đã khớp (bản sẽ được lưu) và độ "
                                     "lệch của từng góc; `ok` = false khi có góc lệch quá `limit_mm` (lúc lưu sẽ bị "
                                     "CORNER_OFF_RECTANGLE). Các lỗi khác (quay ngược chiều, sai khổ) báo như khi lưu."))
def check_paper_position(robot_id: int, body: PaperPositionCheckIn, session: SessionDep, tech: TechDep,
                         request: Request) -> PaperPositionCheckOut:
    return PaperPositionCheckOut(**_positions(session, tech, request).check(robot_id, probe_points=body.probe_points,
                                                                            paper_size=body.paper_size))


def _area_out(paper) -> PaperWritingAreaOut:
    from app.services.paper_positions import writing_area
    from app.services.stroke_ai.trajectory import sheet_mm
    w, h = sheet_mm(paper.sheet)
    return PaperWritingAreaOut(paper_id=paper.id, name=paper.name, size=paper.sheet, standard_size=paper.size.value,
                               width_mm=w, height_mm=h, writing_area=WritingAreaOut(**writing_area(paper)))


AREA_ERRORS = {404: {"model": ErrorOut, "description": "PAPER_NOT_FOUND"},
               422: {"model": ErrorOut, "description": "SHEET_SIZE_INCOMPLETE / SHEET_SIZE_INVALID / SHEET_LARGER_THAN_SIZE / "
                                                       "RULING_INCOMPLETE / WRITING_AREA_TOO_SMALL / RULING_OUTSIDE_AREA / "
                                                       "INVALID_SPECS"}}


@technician_router.put("/papers/{paper_id}/writing-area", response_model=PaperWritingAreaOut, responses=AREA_ERRORS,
                       summary="0040: kích thước thật, lề 4 cạnh và dòng kẻ in sẵn của một loại giấy, đo trên tờ giấy thật",
                       description=("Gửi cả form; trường null bị xoá. Lưu vào `specs` của loại giấy với source MEASURED (bộ xếp "
                                    "chữ đọc `margin_*_mm`, `line_pitch_mm`, `first_line_mm`). `sheet_width_mm` / "
                                    "`sheet_height_mm`: tờ giấy không phải cả khổ A4/A5/A6 (phải vừa khổ của loại giấy); "
                                    "bỏ trống cả hai = cả khổ. Vị trí giấy đo theo tờ này (`sizes[].size` = WxH)."))
def set_paper_writing_area(paper_id: int, body: WritingAreaIn, session: SessionDep, tech: TechDep,
                           request: Request) -> PaperWritingAreaOut:
    return _area_out(_positions(session, tech, request).set_writing_area(paper_id, body.model_dump()))


@manager_router.put("/papers/{paper_id}/writing-area", response_model=PaperWritingAreaOut, responses=AREA_ERRORS,
                    summary="0040: Manager sửa kích thước thật, lề và dòng kẻ của một loại giấy (như kỹ thuật viên)")
def manager_set_paper_writing_area(paper_id: int, body: WritingAreaIn, session: SessionDep, manager: ManagerDep,
                                   request: Request) -> PaperWritingAreaOut:
    return _area_out(_positions(session, manager, request).set_writing_area(paper_id, body.model_dump()))


@technician_router.post("/paper-positions/{position_id}/retire", response_model=PaperPositionOut, responses=POSITION_ERRORS,
                        summary="Ngừng dùng một toạ độ giấy của robot của tôi (bàn kẹp đã xê dịch, đo sai): job sau phải đo lại")
def retire_my_paper_position(position_id: int, body: PaperPositionRetireIn, session: SessionDep, tech: TechDep,
                             request: Request) -> PaperPositionOut:
    svc = _positions(session, tech, request)
    return PaperPositionOut(**svc.out([svc.retire(position_id, body.reason)])[0])


@manager_router.get("/robots/{robot_id}/paper-positions", response_model=PaperPositionsOut, responses=POSITION_ERRORS,
                    summary="Toạ độ giấy đã lưu của một robot (Manager xem; `include_retired` để xem cả bản đã ngừng dùng)")
def paper_positions(robot_id: int, session: SessionDep, manager: ManagerDep, request: Request,
                    include_retired: bool = Query(False)) -> PaperPositionsOut:
    return PaperPositionsOut(**_positions(session, manager, request).list(robot_id, include_retired=include_retired))


@manager_router.post("/paper-positions/{position_id}/retire", response_model=PaperPositionOut, responses=POSITION_ERRORS,
                     summary="Manager ngừng dùng một toạ độ giấy: job sau trên giấy đó phải đo lại")
def retire_paper_position(position_id: int, body: PaperPositionRetireIn, session: SessionDep, manager: ManagerDep,
                          request: Request) -> PaperPositionOut:
    svc = _positions(session, manager, request)
    return PaperPositionOut(**svc.out([svc.retire(position_id, body.reason)])[0])


@technician_router.get("/robots", response_model=MyRobotsOut,
                       summary="Robot Manager đã giao cho tôi: tổng số, số đang kết nối, số đang hoạt động, và trạng thái từng robot")
def my_robots(svc: TechSvc, bg: BackgroundTasks) -> MyRobotsOut:
    data = svc.my_robots()
    _flush_mail(svc, bg)
    return MyRobotsOut(**{**data, "robots": _status_out(svc, data["robots"])})


@technician_router.get("/robot-status", response_model=list[RobotStatusOut],
                       summary="Tình trạng robot của tôi bằng tiếng thường: trạng thái, mức 1–4, cảnh báo đang mở, hiệu chuẩn cũ bao lâu")
def tech_status(svc: TechSvc, bg: BackgroundTasks) -> list[RobotStatusOut]:
    rows = svc.my_robots_status()
    _flush_mail(svc, bg)
    return _status_out(svc, rows)


@technician_router.get("/robot-charts", response_model=ChartsOut,
                       summary="Biểu đồ của tôi: lần chạy và lệnh tôi bấm, nét của job tôi, cảnh báo robot của tôi; theo ngày và theo 10 phút hôm nay")
def tech_charts(session: SessionDep, tech: TechDep, request: Request, days: Annotated[int, Query(ge=1, le=31)] = 7,
                robot_id: int | None = None) -> ChartsOut:
    return ChartsOut(**RobotChartsService(session, tech, client_ip(request)).charts(days=days, robot_id=robot_id, mine=True))


def _status_out(svc: RobotOpsService, rows: list[dict]) -> list[RobotStatusOut]:
    out = []
    for r in rows:
        alerts = _alert_out(svc, r["open_alerts"])
        out.append(RobotStatusOut(**{**r, "open_run": RunOut.model_validate(r["open_run"]) if r["open_run"] else None,
                                     "open_alerts": alerts}))
    return out


# ---------------------------------------------------------------------------------------------- Manager
@manager_router.get("/robot-status", response_model=list[RobotStatusOut], summary="Tình trạng mọi robot (bảng robot của Manager)")
def mgr_status(svc: MgrSvc, bg: BackgroundTasks) -> list[RobotStatusOut]:
    rows = svc.all_robots_status()
    _flush_mail(svc, bg)
    return _status_out(svc, rows)


@manager_router.get("/robot-charts", response_model=ChartsOut,
                    summary="Biểu đồ robot: lần chạy, lệnh, nét, cảnh báo theo ngày (7/30/90) và theo 10 phút hôm nay; mọi robot hoặc một robot")
def mgr_charts(session: SessionDep, manager: ManagerDep, request: Request, days: Annotated[int, Query(ge=1, le=90)] = 30,
               robot_id: int | None = None) -> ChartsOut:
    return ChartsOut(**RobotChartsService(session, manager, client_ip(request)).charts(days=days, robot_id=robot_id, mine=False))


@manager_router.get("/robots/{robot_id}/health", response_model=HealthOut, summary="Sức khoẻ robot trong N ngày: lần chạy, dừng an toàn, cảnh báo, % lực trong dải")
def health(robot_id: int, svc: MgrSvc, bg: BackgroundTasks, days: Annotated[int, Query(ge=1, le=365)] = 30) -> HealthOut:
    data = svc.health(robot_id, days)
    _flush_mail(svc, bg)
    st = _status_out(svc, [data["robot"]])[0]
    return HealthOut(**{**data, "robot": st})


@manager_router.get("/runs", response_model=Page[RunOut], summary="Các lần chạy của Robot Agent (lọc theo robot/job)")
def runs(svc: MgrSvc, robot_id: int | None = None, job_id: int | None = None, page: int = Query(1, ge=1),
         page_size: int = Query(50, ge=1, le=200)) -> Page[RunOut]:
    rows, total = svc.runs(robot_id=robot_id, job_id=job_id, offset=(page - 1) * page_size, limit=page_size)
    return Page(items=[RunOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@manager_router.get("/jobs/{job_id}/compliance", response_model=ComplianceOut,
                    summary="Job có đi đúng quy trình không: từng bước đạt/không đạt và các ngoại lệ")
def compliance(job_id: int, svc: MgrSvc) -> ComplianceOut:
    return ComplianceOut(**svc.compliance(job_id))


@manager_router.get("/alerts", response_model=Page[AlertOut], summary="Cảnh báo robot (mặc định: chưa xử lý, nặng nhất trước)")
def mgr_alerts(svc: MgrSvc, bg: BackgroundTasks, open_only: Annotated[bool, Query(alias="open")] = True,
               robot_id: int | None = None, min_level: Annotated[int, Query(ge=1, le=4)] = 1, job_id: int | None = None,
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> Page[AlertOut]:
    svc.sweep_stale()
    _flush_mail(svc, bg)
    rows, total = svc.alerts(open_only=open_only, robot_id=robot_id, min_level=min_level, job_id=job_id,
                             offset=(page - 1) * page_size, limit=page_size)
    return Page(items=_alert_out(svc, rows), total=total, page=page, page_size=page_size)


@manager_router.post("/alerts/{alert_id}/ack", response_model=AlertOut, summary="Manager đã thấy cảnh báo")
def mgr_ack(alert_id: int, svc: MgrSvc) -> AlertOut:
    return _alert_out(svc, [svc.acknowledge(alert_id)])[0]


@manager_router.post("/alerts/{alert_id}/resolve", response_model=AlertOut,
                     summary="Manager đóng cảnh báo (kể cả mức đỏ) sau khi kiểm tra robot an toàn")
def mgr_resolve(alert_id: int, body: AlertResolveIn, svc: MgrSvc) -> AlertOut:
    return _alert_out(svc, [svc.resolve(alert_id, body.note)])[0]


@manager_router.get("/alert-catalog", response_model=list[CatalogOut], summary="Danh mục cảnh báo: mức, câu chữ, việc cần làm, người nhận")
def catalog(svc: MgrSvc) -> list[CatalogOut]:
    return [CatalogOut.model_validate(c) for c in svc.catalog()]


@manager_router.patch("/alert-catalog/{code}", response_model=CatalogOut,
                      summary="Sửa câu chữ, người nhận, email, ngưỡng, bật/tắt (mức không đổi; cảnh báo đỏ không được tắt)")
def patch_catalog(code: str, body: CatalogPatch, svc: MgrSvc) -> CatalogOut:
    return CatalogOut.model_validate(svc.patch_catalog(code, body.model_dump(exclude_unset=True)))
