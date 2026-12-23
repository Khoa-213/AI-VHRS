"""UC-48, UC-51 (FR-51): Admin-only account management and audit log; Phase 5a: background jobs (run now, last run)."""
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import SessionDep, client_ip, require_roles
from app.api.schemas import ErrorOut
from app.core.ratelimit import rate_limit
from app.api.schemas import (AccountOut, AdminAccountCreatedOut, AdminAccountCreateIn, AdminAccountOut, AdminAccountUpdateIn, AdminReasonIn,
                             AdminSessionOut, AdminSetPasswordIn, AuditLogOut, Page, account_out, admin_account_out)
from app.integrations.mailer import Mailer, get_mailer
from app.models.account import Account, AccountStatus, RoleCode
from app.repositories.accounts import AccountRepository, AuditRepository
from app.services import background_jobs
from app.services.admin_system import AdminSystemService
from app.services.accounts import AccountAdminService

router = APIRouter(prefix="/admin", tags=["Admin"])
AdminDep = Annotated[Account, Depends(require_roles(RoleCode.ADMIN.value))]


@router.get("/accounts", response_model=Page[AdminAccountOut], summary="Danh sách tài khoản",
            description="Mỗi tài khoản kèm tình trạng đăng nhập: `login_locked_until` (đang tạm khoá do nhập sai mật khẩu), "
                        "`failed_login_count`, `active_sessions`. `login_locked=true` chỉ lấy các tài khoản đang tạm khoá.")
def list_accounts(admin: AdminDep, session: SessionDep, role: str | None = None, status: AccountStatus | None = None,
                  q: str | None = None, login_locked: bool | None = None, page: int = Query(1, ge=1),
                  page_size: int = Query(20, ge=1, le=100)) -> Page[AdminAccountOut]:
    repo = AccountRepository(session)
    role_id = None
    if role:
        r = repo.role_by_code(role)
        role_id = r.id if r else -1
    rows, total = repo.search(role_id=role_id, status=status, q=q, login_locked=login_locked,
                              offset=(page - 1) * page_size, limit=page_size)
    security = AccountAdminService(session, admin).security_of(rows)
    return Page(items=[admin_account_out(a, security[a.id]) for a in rows], total=total, page=page, page_size=page_size)


@router.post("/accounts", response_model=AdminAccountCreatedOut, status_code=status.HTTP_201_CREATED,
             summary="UC-48 Tạo tài khoản nội bộ (BR-01). Bỏ trống mật khẩu: hệ thống tạo mật khẩu tạm, hiện một lần")
def create_account(body: AdminAccountCreateIn, admin: AdminDep, session: SessionDep, request: Request) -> AdminAccountCreatedOut:
    svc = AccountAdminService(session, admin, client_ip(request))
    acc = svc.create_internal(email=body.email, password=body.password, full_name=body.full_name, phone=body.phone,
                              role_code=body.role)
    return AdminAccountCreatedOut(**account_out(acc).model_dump(), temporary_password=getattr(acc, "temporary_password", None))


@router.patch("/accounts/{account_id}", response_model=AccountOut, summary="UC-48 Khoá/mở khoá, đổi vai trò")
def update_account(account_id: int, body: AdminAccountUpdateIn, admin: AdminDep, session: SessionDep,
                   request: Request) -> AccountOut:
    svc = AccountAdminService(session, admin, client_ip(request))
    return account_out(svc.update(account_id, status=body.status, role_code=body.role, reason=body.reason, force=body.force,
                                  full_name=body.full_name, phone=body.phone, phone_given="phone" in body.model_fields_set))


# ---- tools on one account (2026-11-30): the lock by wrong passwords, the signed-in devices, the password ----
def _one(svc: AccountAdminService, acc: Account) -> AdminAccountOut:
    return admin_account_out(acc, svc.security_of([acc])[acc.id])


_ACCOUNT_ERRORS = {403: {"model": ErrorOut, "description": "ADMIN_PROTECTED / SELF_CHANGE / PASSWORD_INCORRECT"},
                   404: {"model": ErrorOut, "description": "ACCOUNT_NOT_FOUND"}}


@router.post("/accounts/{account_id}/unlock-login", response_model=AdminAccountOut,
             responses={**_ACCOUNT_ERRORS, 409: {"model": ErrorOut, "description": "LOGIN_NOT_LOCKED"}},
             summary="Mở khoá đăng nhập cho tài khoản bị tạm khoá do nhập sai mật khẩu",
             description="Xoá `locked_until` và bộ đếm lần nhập sai. Khác với trạng thái LOCKED (do Admin đặt, mở bằng "
                         "`PATCH /admin/accounts/{id}`). Mở được cả cho tài khoản Admin khác. Ghi AuditLog `ACCOUNT_LOGIN_UNLOCK`.")
def unlock_login(account_id: int, body: AdminReasonIn, admin: AdminDep, session: SessionDep, request: Request) -> AdminAccountOut:
    svc = AccountAdminService(session, admin, client_ip(request))
    return _one(svc, svc.unlock_login(account_id, body.reason))


@router.get("/accounts/{account_id}/sessions", response_model=list[AdminSessionOut], responses=_ACCOUNT_ERRORS,
            summary="Các thiết bị đang đăng nhập của một tài khoản (mới nhất trước, tối đa 50)")
def account_sessions(account_id: int, admin: AdminDep, session: SessionDep) -> list[AdminSessionOut]:
    rows = AccountAdminService(session, admin).sessions(account_id)
    return [AdminSessionOut(created_at=r.created_at, expires_at=r.expires_at,
                            ip_address=str(r.ip_address) if r.ip_address else None, user_agent=r.user_agent) for r in rows]


@router.post("/accounts/{account_id}/sessions/revoke", response_model=dict[str, int], responses=_ACCOUNT_ERRORS,
             summary="Đăng xuất tài khoản khỏi mọi thiết bị",
             description="Thu hồi mọi phiên đang mở (mất máy, nghi lộ mật khẩu). Tài khoản giữ nguyên trạng thái, người dùng "
                         "đăng nhập lại. Trả `{revoked}`. Ghi AuditLog `ACCOUNT_SESSIONS_REVOKE`.")
def revoke_sessions(account_id: int, body: AdminReasonIn, admin: AdminDep, session: SessionDep, request: Request) -> dict[str, int]:
    return {"revoked": AccountAdminService(session, admin, client_ip(request)).revoke_sessions(account_id, body.reason)}


@router.post("/accounts/{account_id}/password-reset-email", response_model=AdminAccountOut,
             responses={**_ACCOUNT_ERRORS, 409: {"model": ErrorOut, "description": "ACCOUNT_NOT_ACTIVE"},
                        429: {"model": ErrorOut, "description": "OTP_RESEND_TOO_SOON / OTP_DAILY_LIMIT"}},
             dependencies=[Depends(rate_limit("admin_password", 20, 300))],
             summary="Gửi cho tài khoản email đặt lại mật khẩu (như nút Quên mật khẩu)",
             description="Admin không thấy mã. Dùng được cho mọi tài khoản đang ACTIVE trừ chính mình.")
def password_reset_email(account_id: int, admin: AdminDep, session: SessionDep, request: Request,
                         mailer: Mailer = Depends(get_mailer)) -> AdminAccountOut:
    from app.services.auth import AuthService
    svc = AccountAdminService(session, admin, client_ip(request))
    return _one(svc, svc.send_password_reset(account_id, AuthService(session, mailer)))


@router.post("/accounts/{account_id}/password", response_model=AdminAccountOut,
             responses={**_ACCOUNT_ERRORS, 422: {"model": ErrorOut, "description": "ROLE_NOT_ALLOWED / REASON_REQUIRED / WEAK_PASSWORD"}},
             dependencies=[Depends(rate_limit("admin_password", 20, 300))],
             summary="Đặt mật khẩu mới cho một tài khoản nội bộ",
             description="Chỉ Staff, Technical Staff, Manager. Cần `password` (mật khẩu của chính Admin, nhập lại) và `reason` "
                         "ít nhất 10 ký tự. Tài khoản bị đăng xuất khỏi mọi thiết bị và nhận email báo mật khẩu đã đổi. "
                         "Ghi AuditLog `ACCOUNT_PASSWORD_SET` (không lưu mật khẩu).")
def set_account_password(account_id: int, body: AdminSetPasswordIn, admin: AdminDep, session: SessionDep, request: Request,
                         mailer: Mailer = Depends(get_mailer)) -> AdminAccountOut:
    from app.services.auth import AuthService
    svc = AccountAdminService(session, admin, client_ip(request))
    return _one(svc, svc.set_password(account_id, body.new_password, admin_password=body.password, reason=body.reason,
                                      auth=AuthService(session, mailer)))


@router.get("/audit-logs", response_model=Page[AuditLogOut], summary="UC-51 Nhật ký hoạt động")
def audit_logs(_: AdminDep, session: SessionDep, actor_id: int | None = None, action: str | None = None,
               entity_type: str | None = None, entity_id: int | None = None, page: int = Query(1, ge=1),
               page_size: int = Query(20, ge=1, le=100)) -> Page[AuditLogOut]:
    rows, total = AuditRepository(session).search(
        actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
        offset=(page - 1) * page_size, limit=page_size)
    return Page(items=[AuditLogOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


JobName = Literal["quotation_expiry", "deposit_deadline", "acceptance", "stuck_orders", "robot_watch", "schedule_watch", "email_retry",
                  "photo_purge", "ai_chat_purge"]         # every job of services/background_jobs.JOBS (three were missing)


class JobsRunIn(BaseModel):
    confirm: Literal[True]
    only: list[JobName] | None = None


class JobsRunOut(BaseModel):
    ran: bool
    reason: str | None = None
    results: dict[str, Any]
    started_at: str
    seconds: float


@router.post("/jobs/run", response_model=JobsRunOut, summary="Phase 5a Chạy tác vụ nền ngay",
             description="Chạy một lượt các tác vụ nền (hoặc chỉ `only`). Cần `confirm: true`. Việc xoá ảnh BR-23 chỉ đếm "
                         "(dry run) cho tới khi `system_settings.photo_purge_enabled` = true. `ran: false` khi một lượt "
                         "khác đang chạy.")
def run_jobs(body: JobsRunIn, admin: AdminDep) -> JobsRunOut:
    return JobsRunOut(**background_jobs.run_all(only=body.only, actor_id=admin.id))


@router.get("/jobs/last", response_model=dict[str, Any] | None, summary="Phase 5a Kết quả lượt chạy tác vụ nền gần nhất")
def last_jobs_run(_: AdminDep, session: SessionDep) -> dict[str, Any] | None:
    return background_jobs.last_run(session)


class SettingIn(BaseModel):
    value: Any
    reason: str | None = None


class IntegrationIn(BaseModel):
    enabled: bool
    reason: str | None = None


@router.get("/settings", response_model=list[dict[str, Any]], summary="UC-50 Tham số hệ thống sửa được")
def list_settings(admin: AdminDep, session: SessionDep) -> list[dict[str, Any]]:
    return AdminSystemService(session, admin).settings()


@router.put("/settings/{key}", response_model=dict[str, Any], summary="UC-50 Sửa một tham số hệ thống",
            description="Chỉ các khoá trong `GET /admin/settings`; mỗi khoá có kiểm tra riêng (`422 INVALID_SETTING`). "
                        "Ghi AuditLog `SETTING_UPDATE` với giá trị cũ và mới.")
def put_setting(key: str, body: SettingIn, admin: AdminDep, session: SessionDep, request: Request) -> dict[str, Any]:
    return AdminSystemService(session, admin, client_ip(request)).set_setting(key, body.value, body.reason)


class SwitchIn(BaseModel):
    value: Any
    reason: str | None = Field(default=None, max_length=500)
    password: str | None = Field(default=None, max_length=200, description="Mật khẩu của chính Admin, nhập lại. Bắt buộc với "
                                                                           "công tắc `sensitive` (tiền thật, tin nhắn tính phí).")


class SwitchResetIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    password: str | None = Field(default=None, max_length=200)


_SWITCH_ERRORS = {403: {"model": ErrorOut, "description": "PASSWORD_INCORRECT"},
                  404: {"model": ErrorOut, "description": "SWITCH_NOT_FOUND"},
                  409: {"model": ErrorOut, "description": "SWITCH_NOT_AVAILABLE"},
                  422: {"model": ErrorOut, "description": "INVALID_SWITCH_VALUE / REASON_REQUIRED"}}


@router.get("/runtime-switches", response_model=list[dict[str, Any]],
            summary="Công tắc hệ thống đổi được khi đang chạy (chế độ thanh toán, vận chuyển, SMS, tác vụ nền...)",
            description=("Mỗi công tắc: `value` (đang áp dụng), `server_value` (giá trị trong cấu hình máy chủ), `overridden`, "
                         "`sensitive`, và với công tắc dạng chọn: `options[] {value, available, why}`. Khoá bí mật và địa chỉ cổng "
                         "không nằm ở đây: chúng vẫn ở cấu hình máy chủ, nên chỉ chọn được chế độ mà máy chủ đã có khoá."))
def list_switches(admin: AdminDep, session: SessionDep) -> list[dict[str, Any]]:
    from app.services.admin_runtime import RuntimeSwitchService
    return RuntimeSwitchService(session, admin).list()


@router.put("/runtime-switches/{key}", response_model=dict[str, Any], responses=_SWITCH_ERRORS,
            dependencies=[Depends(rate_limit("admin_switch", 20, 300))],
            summary="Đổi một công tắc hệ thống; có hiệu lực ngay, không cần khởi động lại",
            description=("Công tắc `sensitive` cần `password` (mật khẩu của chính Admin, nhập lại) và `reason` ít nhất 10 ký tự; "
                         "các Admin khác được báo. Chế độ mà máy chủ chưa có khoá, hoặc địa chỉ cổng thuộc môi trường khác, bị "
                         "từ chối `409 SWITCH_NOT_AVAILABLE` kèm lý do. Ghi AuditLog `RUNTIME_SWITCH_UPDATE`."))
def put_switch(key: str, body: SwitchIn, admin: AdminDep, session: SessionDep, request: Request) -> dict[str, Any]:
    from app.services.admin_runtime import RuntimeSwitchService
    return RuntimeSwitchService(session, admin, client_ip(request)).set(key, body.value, body.reason, body.password)


@router.post("/runtime-switches/{key}/reset", response_model=dict[str, Any], responses=_SWITCH_ERRORS,
             dependencies=[Depends(rate_limit("admin_switch", 20, 300))],
             summary="Bỏ giá trị Admin đã đặt: công tắc quay về giá trị trong cấu hình máy chủ")
def reset_switch(key: str, body: SwitchResetIn, admin: AdminDep, session: SessionDep, request: Request) -> dict[str, Any]:
    from app.services.admin_runtime import RuntimeSwitchService
    return RuntimeSwitchService(session, admin, client_ip(request)).reset(key, body.reason, body.password)


@router.get("/integrations", response_model=list[dict[str, Any]], summary="UC-49 Tình trạng tích hợp (không lộ khoá)")
def list_integrations(admin: AdminDep, session: SessionDep) -> list[dict[str, Any]]:
    return AdminSystemService(session, admin).integrations()


@router.put("/integrations/{name}", response_model=dict[str, Any], summary="UC-49 Bật/tắt một tích hợp",
            description="Hiện chỉ GHN bật/tắt được ở đây (`integrations_enabled.GHN`); khoá và chế độ của cổng thanh toán, "
                        "SMTP, Storage đặt bằng biến môi trường trên server (`422 INTEGRATION_NOT_TOGGLEABLE`).")
def put_integration(name: str, body: IntegrationIn, admin: AdminDep, session: SessionDep,
                    request: Request) -> dict[str, Any]:
    return AdminSystemService(session, admin, client_ip(request)).set_integration(name, body.enabled, body.reason)


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    body: str = Field(min_length=5, max_length=2000)
    roles: list[Literal["CUSTOMER", "STAFF", "TECHNICAL_STAFF", "MANAGER", "ADMIN"]] = Field(min_length=1)
    email: bool = Field(default=False, description="Gửi kèm email cho từng người nhận (ngoài thông báo trong ứng dụng).")
    password: str = Field(max_length=200, description="Mật khẩu của chính Admin, nhập lại.")


class AnnouncementSentOut(BaseModel):
    recipients: int
    email: bool
    roles: list[str]


@router.get("/announcements", response_model=dict[str, Any], summary="Thông báo chung đã gửi và số người nhận theo vai trò",
            description="`sent[]`: các thông báo đã gửi, mới nhất trước (`title`, `body`, `roles`, `email`, `recipients`, "
                        "`by_name`, `sent_at`). `audience`: số tài khoản đang hoạt động của từng vai trò.")
def list_announcements(admin: AdminDep, session: SessionDep, limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    svc = AdminSystemService(session, admin)
    return {"sent": svc.announcements(limit), "audience": svc.announcement_audience([])}


@router.post("/announcements", response_model=AnnouncementSentOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("admin_announce", 5, 600))],
             responses={403: {"model": ErrorOut, "description": "PASSWORD_INCORRECT"},
                        422: {"model": ErrorOut, "description": "INVALID_AUDIENCE / ANNOUNCEMENT_EMPTY"}},
             summary="Gửi một thông báo chung tới mọi tài khoản đang hoạt động của các vai trò đã chọn",
             description="Thông báo trong ứng dụng (`msg_code = ANNOUNCE`, loại SYSTEM), kèm email khi `email = true`. Cần "
                         "`password` (mật khẩu của chính Admin). 5 lần / 10 phút. Ghi AuditLog `ANNOUNCEMENT_SEND`.")
def send_announcement(body: AnnouncementIn, admin: AdminDep, session: SessionDep, request: Request) -> AnnouncementSentOut:
    return AnnouncementSentOut(**AdminSystemService(session, admin, client_ip(request)).announce(
        title=body.title, body=body.body, roles=list(body.roles), email=body.email, password=body.password))


class RateLimitResetOut(BaseModel):
    cleared: int


@router.post("/rate-limits/reset", response_model=RateLimitResetOut,
             summary="Xoá bộ đếm giới hạn tốc độ (gỡ chặn 429 cho người bị chặn nhầm)",
             description="Bộ đếm nằm trong bộ nhớ của tiến trình nhận lệnh; xoá hết các bộ đếm theo IP. Giới hạn vẫn bật: ai "
                         "gọi quá nhanh sẽ bị chặn lại. Ghi AuditLog `RATE_LIMIT_RESET`.")
def reset_rate_limits(body: AdminReasonIn, admin: AdminDep, session: SessionDep, request: Request) -> RateLimitResetOut:
    from app.core.ratelimit import limiter
    from app.services import audit
    cleared = limiter.reset()
    audit.record(session, actor_id=admin.id, action="RATE_LIMIT_RESET", entity_type="system", entity_id=None,
                 new={"cleared": cleared}, reason=(body.reason or "").strip() or None, ip=client_ip(request))
    return RateLimitResetOut(cleared=cleared)


class MailTestOut(BaseModel):
    sent: bool
    mode: str
    to: str
    error: str | None = None


@router.post("/mail/test", response_model=MailTestOut, dependencies=[Depends(rate_limit("admin_mail_test", 5, 600))],
             summary="Gửi một email thử tới địa chỉ của chính Admin để kiểm tra cấu hình SMTP",
             description="`mode`: `LIVE` (SMTP đã cấu hình) hoặc `CONSOLE` (chưa cấu hình: thư chỉ ghi vào log máy chủ). "
                         "`sent = false` kèm `error` khi máy chủ thư từ chối. Ghi AuditLog `MAIL_TEST`.")
def mail_test(admin: AdminDep, session: SessionDep, request: Request, mailer: Mailer = Depends(get_mailer)) -> MailTestOut:
    return MailTestOut(**AdminSystemService(session, admin, client_ip(request)).mail_test(mailer))


@router.get("/ai-usage", response_model=dict[str, Any],
            responses={422: {"model": ErrorOut, "description": "INVALID_RANGE / RANGE_TOO_LONG"}},
            summary="UC-52 Chi phí AI ước tính theo ngày và theo chức năng, so với ngân sách (chỉ đọc)",
            description=("`from`, `to`: ngày theo giờ Việt Nam (YYYY-MM-DD), gồm cả hai đầu; bỏ trống = từ ngày bắt đầu tính "
                         "ngân sách (`ai_budget_since`) tới hôm nay; tối đa 366 ngày. `days[]`: mỗi dòng một ngày và một chức "
                         "năng (`chat`, `htr_hints`, `photo_check`, `qc_check`) với `calls`, `input_tokens`, `output_tokens` "
                         "(gồm token thinking), `cost_usd`, `unpriced_calls`. `totals` cộng theo khoảng đã chọn; `budget` là "
                         "cộng dồn từ `ai_budget_since` (không phụ thuộc khoảng xem): `budget_usd`, `spent_usd`, "
                         "`remaining_usd`, `percent`, `exhausted`, `today_spent_usd`, `daily_cap_usd`, `daily_exhausted`, "
                         "`thresholds_notified`. Mọi con số USD là ƯỚC TÍNH (token nhân bảng giá, không tính giảm giá cache)."))
def ai_usage(admin: AdminDep, session: SessionDep,
             date_from: Annotated[date | None, Query(alias="from")] = None,
             date_to: Annotated[date | None, Query(alias="to")] = None) -> dict[str, Any]:
    from app.services.ai import usage
    return usage.report(session, date_from, date_to)


@router.get("/dashboard", response_model=dict[str, Any], summary="UC-52 Dashboard hệ thống")
def system_dashboard(admin: AdminDep, session: SessionDep) -> dict[str, Any]:
    return AdminSystemService(session, admin).dashboard()
