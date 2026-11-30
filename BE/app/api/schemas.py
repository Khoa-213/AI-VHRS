"""API request/response schemas (kept separate from ORM models)."""
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.account import AccountStatus

T = TypeVar("T")
_PHONE = r"^(0|\+84)\d{9}$"


class ErrorBody(BaseModel):
    code: str = Field(examples=["INVALID_CREDENTIALS"])
    message: str
    details: Any | None = None


class ErrorOut(BaseModel):
    """Every non-2xx response uses this envelope."""
    error: ErrorBody


class MessageOut(BaseModel):
    message: str


class OAuthTokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class Address(BaseModel):
    label: str | None = Field(default=None, max_length=50)
    receiver: str = Field(min_length=1, max_length=150)
    phone: str = Field(pattern=_PHONE)
    street: str = Field(min_length=1, max_length=255)
    province_code: str  # GHN's two-level catalogue (GET /locations/provinces, .../wards) (FR-02)
    ward_code: str
    # Names come from the catalogue: whatever the client sends here is replaced when the address is saved.
    province_name: str | None = Field(default=None, max_length=100)
    ward_name: str | None = Field(default=None, max_length=100)
    # The district level no longer exists (01/07/2025). Old clients may still send it; it is ignored and not stored.
    district_code: str | None = Field(default=None, max_length=20, description="Không còn dùng (bỏ qua).")
    district_name: str | None = Field(default=None, max_length=100, description="Không còn dùng (bỏ qua).")
    is_default: bool = False


class RegisterIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "email": "khach@example.com", "password": "Matkhau123", "full_name": "Nguyễn Văn A", "phone": "0901234567"}]})
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=150)
    phone: str | None = Field(default=None, pattern=_PHONE)


class LoginIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "email": "customer@example.com", "password": "ChangeMe@123"}]})
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class GoogleLoginIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096, description="Google ID token (`credential` from Google Identity Services).")


class RefreshIn(BaseModel):
    refresh_token: str


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    """One of three: `email` + `code` (reset e-mail), `phone` + `code` (SMS the backend sent to the verified number), or
    `firebase_id_token` alone (the ID token of a Firebase phone sign-in the customer just made; Google sent the SMS,
    2026-11-27). The proof is checked and the password set in this one call."""
    email: EmailStr | None = Field(default=None, description="luồng email: email đã nhận mã")
    phone: str | None = Field(default=None, pattern=_PHONE, examples=["0901234567"],
                              description="luồng SMS của BE: số đã xác minh đã nhận mã")
    code: str | None = Field(default=None, pattern=r"^\d{6}$", examples=["123456"],
                             description="bắt buộc với email / phone; không gửi cùng firebase_id_token")
    firebase_id_token: str | None = Field(default=None, min_length=20, max_length=4096,
                                          description="luồng Firebase: `user.getIdToken()` ngay sau `confirm(code)`")
    new_password: str = Field(min_length=8, max_length=72)

    @model_validator(mode="after")
    def _one_way(self):
        ways = [x is not None for x in (self.email, self.phone, self.firebase_id_token)]
        if sum(ways) != 1:
            raise ValueError("Gửi đúng một trong: email, phone, firebase_id_token.")
        if (self.firebase_id_token is None) != (self.code is not None):
            raise ValueError("Mã 6 số đi cùng email hoặc phone; firebase_id_token không kèm mã.")
        return self


class FirebasePhoneIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096,
                          description="ID token của Firebase ngay sau khi khách nhập đúng mã SMS (`user.getIdToken()`)")


class PhoneOtpVerifyIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$", examples=["123456"])


class PhoneResetRequestIn(BaseModel):
    phone: str = Field(pattern=_PHONE, examples=["0901234567"])


class OtpSentOut(BaseModel):
    phone_masked: str = Field(examples=["090****567"])
    expires_in: int = Field(description="Giây tới khi mã hết hạn")
    resend_after: int = Field(description="Giây phải chờ trước khi xin mã mới")
    mode: str = Field(description="MOCK: không gửi SMS thật; ESMS_SANDBOX: gọi eSMS ở chế độ thử (không giao tin); "
                                  "ESMS: gửi SMS thật qua eSMS; SPEEDSMS: gửi SMS thật qua SpeedSMS")


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    phone: str | None
    phone_verified: bool
    role: str
    status: AccountStatus
    addresses: list[dict[str, Any]]
    created_at: datetime
    last_login_at: datetime | None
    must_change_password: bool = Field(default=False, description=(
        "0042: mật khẩu do Admin đặt. Mọi API khác trả 403 PASSWORD_CHANGE_REQUIRED cho tới khi gọi "
        "POST /me/change-password; FE mở ngay màn hình đổi mật khẩu."))


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    account: AccountOut
    reminders: list[Literal["ADD_PHONE", "VERIFY_PHONE"]] = Field(
        default_factory=list,
        description="nhắc nhở vừa tạo ở lần đăng nhập này (cũng có trong thông báo): ADD_PHONE = chưa có số điện thoại "
                    "(một lần cho mỗi tài khoản); VERIFY_PHONE = có số nhưng chưa xác minh (tối đa 7 ngày một lần). "
                    "Rỗng ở /auth/refresh. FE mở hộp nhắc khi danh sách không rỗng.")


class ProfileUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    phone: str | None = Field(default=None, pattern=_PHONE)
    addresses: list[Address] | None = Field(default=None, max_length=10)

    @field_validator("addresses")
    @classmethod
    def _one_default(cls, v: list[Address] | None) -> list[Address] | None:
        if v and sum(a.is_default for a in v) > 1:
            raise ValueError("Chỉ được có một địa chỉ mặc định")
        return v


class AdminAccountCreateIn(BaseModel):
    email: EmailStr
    password: str | None = Field(default=None, min_length=8, max_length=72, description=(
        "2026-11-30: leave out and the system makes a readable one (`temporary_password` in the reply, shown once). "
        "Either way the person must change it at the first sign-in."))
    full_name: str = Field(min_length=1, max_length=150)
    phone: str | None = Field(default=None, pattern=_PHONE)
    role: str


class AdminAccountCreatedOut(AccountOut):
    temporary_password: str | None = Field(default=None, description=(
        "2026-11-30: the password the system made when none was sent; shown ONLY in this reply. null: the Admin typed one."))


class AdminAccountOut(AccountOut):
    """An account as the Admin sees it: with the state of its sign-in (2026-11-30)."""
    login_locked_until: datetime | None = Field(default=None, description=(
        "Signing in is refused until then because of wrong passwords (423 ACCOUNT_TEMP_LOCKED). null = not locked. This is "
        "not the LOCKED status: it ends by itself, or with POST /admin/accounts/{id}/unlock-login."))
    failed_login_count: int = Field(default=0, description="wrong passwords in a row since the last good sign-in")
    active_sessions: int = Field(default=0, description="devices signed in now")


class AdminSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    created_at: datetime
    expires_at: datetime
    ip_address: str | None = None
    user_agent: str | None = None


class AdminReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class AdminSetPasswordIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=72)
    password: str = Field(max_length=200, description="the Admin's own password, typed again")
    reason: str = Field(max_length=500, description="10 characters or more")


class AdminAccountUpdateIn(BaseModel):
    status: AccountStatus | None = None
    role: str | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=150, description="internal accounts only")
    phone: str | None = Field(default=None, pattern=_PHONE, description="internal accounts only; null clears the number. "
                                                                         "A changed number has to be verified again.")
    reason: str | None = Field(default=None, max_length=500)
    force: bool = Field(default=False, description=(
        "D05: locking / disabling an account or changing its role is refused with 409 ACCOUNT_HAS_OPEN_WORK while it still holds "
        "orders, production jobs or robots (the Manager reassigns them first). `force = true` with a `reason` does it anyway, "
        "for an emergency; the work it leaves behind is written to the audit log."))


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int | None
    action: str
    entity_type: str | None
    entity_id: int | None
    old_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    reason: str | None
    created_at: datetime


def admin_account_out(acc: Any, security: dict[str, Any] | None = None) -> AdminAccountOut:
    return AdminAccountOut(**account_out(acc).model_dump(), **(security or {}))


def account_out(acc: Any) -> AccountOut:
    return AccountOut(
        id=acc.id, email=acc.email, full_name=acc.full_name, phone=acc.phone,
        phone_verified=acc.phone_verified_at is not None, role=acc.role.code, status=acc.status,
        addresses=acc.addresses or [], created_at=acc.created_at, last_login_at=acc.last_login_at,
        must_change_password=bool(getattr(acc, "must_change_password", False)))
