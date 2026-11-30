"""Profile (FR-02) and account administration (FR-51, BR-01)."""
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import AppError
from app.integrations.locations import normalize_address
from app.models.account import AuthSession, Account, AccountStatus, RoleCode
from app.models.ops import JobStatus, ProductionJob, RobotAgent
from app.repositories.accounts import AccountRepository
from app.repositories.sessions import SessionRepository
from app.services import audit, phone_reminders

# BR-01: Admin creates internal accounts; Admin itself is system-provisioned.
INTERNAL_ROLES = {RoleCode.STAFF.value, RoleCode.TECHNICAL_STAFF.value, RoleCode.MANAGER.value}
# 2026-11-30 (owner): a technician whose desktop app is connected counts as "using the app" while its agent key was seen this
# recently (the agent inside the app syncs every few seconds and writes last_seen_at every 10 s).
APP_IN_USE_S = 120


class ProfileService:
    def __init__(self, session: Session):
        self.session = session

    def update(self, acc: Account, *, full_name: str | None, phone: str | None,
               addresses: list[dict[str, Any]] | None, phone_given: bool) -> Account:
        if full_name is not None:
            acc.full_name = full_name.strip()
        if phone_given and phone != acc.phone:
            acc.phone, acc.phone_verified_at = phone, None  # a new number must be verified again (FR-53)
            phone_reminders.on_phone_changed(self.session, acc)          # bell: "verify this number" (2026-11-26)
        if addresses is not None:
            acc.addresses = [normalize_address(a) for a in addresses]     # codes checked, names from the catalogue
        return acc

    def change_password(self, acc: Account, current: str, new: str) -> None:
        if not security.verify_password(current, acc.password_hash):
            raise AppError(400, "WRONG_PASSWORD", "Mật khẩu hiện tại không đúng.")
        security.validate_password_strength(new)
        if security.verify_password(new, acc.password_hash):
            raise AppError(422, "SAME_PASSWORD", "Mật khẩu mới phải khác mật khẩu hiện tại.")
        acc.password_hash = security.hash_password(new)
        acc.must_change_password = False                  # 0042


class AccountAdminService:
    def __init__(self, session: Session, actor: Account, ip: str | None = None):
        self.session, self.actor, self.ip = session, actor, ip
        self.repo = AccountRepository(session)

    def create_internal(self, *, email: str, password: str | None, full_name: str, phone: str | None,
                        role_code: str) -> Account:
        """UC-48. 2026-11-30: without `password` the system makes a readable one (`acc.temporary_password`, for the reply
        only, never stored in clear). The person must change it at the first sign-in (0042)."""
        if role_code not in INTERNAL_ROLES:
            raise AppError(422, "ROLE_NOT_ALLOWED", "Chỉ tạo được tài khoản Staff, Technical Staff hoặc Manager.")
        generated = password is None
        if generated:
            password = security.readable_password()
        security.validate_password_strength(password)
        if self.repo.get_by_email(email):
            raise AppError(409, "EMAIL_TAKEN", "Email đã được đăng ký.")
        role = self.repo.role_by_code(role_code)
        assert role is not None
        acc = self.repo.add(Account(
            role_id=role.id, email=email.strip(), password_hash=security.hash_password(password),
            full_name=full_name.strip(), phone=phone, created_by=self.actor.id, must_change_password=True))
        audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_CREATE", entity_type="account",
                     entity_id=acc.id, new={"email": acc.email, "role": role_code, "password_generated": generated}, ip=self.ip)
        acc.temporary_password = password if generated else None       # not a column: shown to the Admin once
        return acc

    def open_work(self, account_id: int) -> dict[str, list[int]]:
        """What this account still holds (D05): orders in its hands as Staff, production jobs and robots as Technical Staff."""
        from app.models.ops import ACTIVE_JOB_STATUSES, ProductionJob, TechnicianRobot
        from app.models.order import Order, OrderStatus
        closed = (OrderStatus.DRAFT, OrderStatus.REJECTED, OrderStatus.CANCELLED, OrderStatus.COMPLETED)
        s = self.session
        work = {
            "orders": list(s.scalars(select(Order.id).where(Order.assigned_staff_id == account_id,
                                                           Order.order_status.not_in(closed)).order_by(Order.id))),
            "jobs": list(s.scalars(select(ProductionJob.id).where(ProductionJob.technician_id == account_id,
                                                                  ProductionJob.status.in_(ACTIVE_JOB_STATUSES)).order_by(ProductionJob.id))),
            "robots": list(s.scalars(select(TechnicianRobot.robot_id).where(TechnicianRobot.technician_id == account_id)
                                     .order_by(TechnicianRobot.robot_id))),
        }
        return {k: v for k, v in work.items() if v}

    def _revoke_agent_keys(self, account_id: int) -> int:
        """The workstation keys a technician's app holds stop with the account (TP-06): they act AS that technician."""
        from app.models.ops import RobotAgent
        from app.services.robot_link import hub
        n = 0
        for key in self.session.scalars(select(RobotAgent).where(RobotAgent.account_id == account_id, RobotAgent.revoked_at.is_(None))):
            key.revoked_at, n = utcnow(), n + 1
            hub.forget_robot_keys(key.robot_id)
        return n

    # ------------------------------------------------------------------ tools on one account (2026-11-30, second batch)
    def _target(self, account_id: int, *, other_admins: bool = False) -> Account:
        """The account an action is about. Another Admin's account is touched only by the harmless actions (`other_admins`),
        and nobody acts on their own account here (the profile page does that)."""
        acc = self.repo.get(account_id)
        if acc is None:
            raise AppError(404, "ACCOUNT_NOT_FOUND", "Không tìm thấy tài khoản.")
        if acc.role.code == RoleCode.ADMIN.value and acc.id != self.actor.id and not other_admins:
            raise AppError(403, "ADMIN_PROTECTED", "Không thể thay đổi tài khoản Admin.")
        if acc.id == self.actor.id:
            raise AppError(403, "SELF_CHANGE", "Không thể tự thay đổi tài khoản của chính mình.")
        return acc

    def security_of(self, accounts: list[Account]) -> dict[int, dict[str, Any]]:
        """Per account: whether signing in is locked for a while by wrong passwords, and how many devices are signed in."""
        now = utcnow()
        ids = [a.id for a in accounts]
        counts = dict(self.session.execute(
            select(AuthSession.account_id, func.count()).where(
                AuthSession.account_id.in_(ids), AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
            .group_by(AuthSession.account_id)).all()) if ids else {}
        return {a.id: {"login_locked_until": a.locked_until if a.locked_until and a.locked_until > now else None,
                       "failed_login_count": a.failed_login_count or 0, "active_sessions": counts.get(a.id, 0)}
                for a in accounts}

    def unlock_login(self, account_id: int, reason: str | None) -> Account:
        """Lifts the lock that wrong passwords put on signing in (`MAX_FAILED_LOGINS`, `LOCKOUT_MINUTES`) and clears the
        count. Not the LOCKED status, which the Admin sets and lifts with the account form. Another Admin's account may be
        unlocked too: a locked Admin cannot do it themselves."""
        acc = self._target(account_id, other_admins=True)
        now = utcnow()
        locked = bool(acc.locked_until and acc.locked_until > now)
        if not locked and not acc.failed_login_count:
            raise AppError(409, "LOGIN_NOT_LOCKED", "Tài khoản này không bị tạm khoá đăng nhập.")
        old = {"locked_until": acc.locked_until.isoformat() if acc.locked_until else None,
               "failed_login_count": acc.failed_login_count}
        acc.failed_login_count, acc.locked_until = 0, None
        audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_LOGIN_UNLOCK", entity_type="account",
                     entity_id=acc.id, old=old, new={"locked_until": None, "failed_login_count": 0},
                     reason=(reason or "").strip() or None, ip=self.ip)
        return acc

    def sessions(self, account_id: int) -> list[AuthSession]:
        """The devices signed in now (newest first)."""
        acc = self.repo.get(account_id)
        if acc is None:
            raise AppError(404, "ACCOUNT_NOT_FOUND", "Không tìm thấy tài khoản.")
        return list(self.session.scalars(select(AuthSession).where(
            AuthSession.account_id == acc.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > utcnow())
            .order_by(AuthSession.created_at.desc()).limit(50)))

    def revoke_sessions(self, account_id: int, reason: str | None) -> int:
        """Signs the account out of every device (a lost phone, a password that may have leaked). The account itself stays
        as it is: the owner signs in again."""
        acc = self._target(account_id)
        n = len(self.sessions(acc.id))
        SessionRepository(self.session).revoke_all(acc.id)
        audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_SESSIONS_REVOKE", entity_type="account",
                     entity_id=acc.id, new={"sessions": n}, reason=(reason or "").strip() or None, ip=self.ip)
        return n

    def send_password_reset(self, account_id: int, auth: Any) -> Account:
        """Sends the account the same reset e-mail "forgot password" sends. The Admin never sees the code."""
        acc = self._target(account_id, other_admins=True)
        if acc.status != AccountStatus.ACTIVE:
            raise AppError(409, "ACCOUNT_NOT_ACTIVE", "Tài khoản đang bị khoá hoặc vô hiệu hoá: mở khoá trước khi gửi email đặt lại mật khẩu.")
        auth.send_reset_code(acc)                 # 429 OTP_RESEND_TOO_SOON / OTP_DAILY_LIMIT reach the Admin
        audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_PASSWORD_RESET_MAIL", entity_type="account",
                     entity_id=acc.id, ip=self.ip)
        return acc

    def set_password(self, account_id: int, new_password: str, *, admin_password: str | None, reason: str | None,
                     auth: Any) -> Account:
        """A new password for an internal account (the Admin already chooses the first one when creating it). The Admin types
        their own password again and a reason; the account is signed out everywhere and told by e-mail. A customer's password
        is never chosen by someone else: send the reset e-mail instead."""
        acc = self._target(account_id)
        if acc.role.code not in INTERNAL_ROLES:
            raise AppError(422, "ROLE_NOT_ALLOWED", "Chỉ đặt được mật khẩu cho tài khoản Staff, Technical Staff hoặc Manager. "
                           "Với khách hàng, hãy gửi email đặt lại mật khẩu.")
        if acc.role.code == RoleCode.TECHNICAL_STAFF.value:
            self._refuse_while_in_app(acc)
        reason = (reason or "").strip()
        if len(reason) < 10:
            raise AppError(422, "REASON_REQUIRED", "Đặt mật khẩu cho người khác cần ghi lý do (ít nhất 10 ký tự).")
        if not admin_password or not security.verify_password(admin_password, self.actor.password_hash):
            audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_PASSWORD_DENIED", entity_type="account",
                         entity_id=acc.id, reason="sai mật khẩu xác nhận", ip=self.ip)
            self.session.commit()                 # keep the trail although the request fails
            raise AppError(403, "PASSWORD_INCORRECT", "Mật khẩu xác nhận không đúng.")
        auth.set_password_for(acc, new_password)
        audit.record(self.session, actor_id=self.actor.id, action="ACCOUNT_PASSWORD_SET", entity_type="account",
                     entity_id=acc.id, new={"sessions_revoked": True}, reason=reason, ip=self.ip)
        return acc

    def _refuse_while_in_app(self, acc: Account) -> None:
        """2026-11-30 (owner): a new password signs the account out everywhere, so it is not set for a technician who is using
        the desktop app: its agent was seen in the last APP_IN_USE_S seconds, or one of their jobs is writing or paused on the
        robot. Technicians only; the Admin waits until the technician closes the app (or the job ends)."""
        since = datetime.now(timezone.utc) - timedelta(seconds=APP_IN_USE_S)
        seen = self.session.scalar(select(func.max(RobotAgent.last_seen_at)).where(
            RobotAgent.account_id == acc.id, RobotAgent.kind == "SESSION", RobotAgent.revoked_at.is_(None),
            RobotAgent.last_seen_at >= since))
        jobs = list(self.session.scalars(select(ProductionJob.id).where(
            ProductionJob.technician_id == acc.id, ProductionJob.status.in_([JobStatus.WRITING, JobStatus.PAUSED]))
            .order_by(ProductionJob.id)))
        if seen is None and not jobs:
            return
        why = []
        if seen is not None:
            why.append("ứng dụng máy trạm của kỹ thuật viên đang kết nối")
        if jobs:
            why.append("đang có job viết hoặc tạm dừng trên robot (" + ", ".join(f"#{j}" for j in jobs) + ")")
        raise AppError(409, "TECHNICIAN_IN_APP", "Không đặt mật khẩu khi kỹ thuật viên đang dùng ứng dụng: " + "; ".join(why)
                       + ". Đổi mật khẩu sẽ đăng xuất họ giữa chừng; chờ họ đóng ứng dụng rồi thử lại.",
                       {"app_seen_at": seen.isoformat() if seen else None, "active_jobs": jobs,
                        "in_use_window_s": APP_IN_USE_S})

    def update(self, account_id: int, *, status: AccountStatus | None, role_code: str | None,
               reason: str | None, force: bool = False, full_name: str | None = None, phone: str | None = None,
               phone_given: bool = False) -> Account:
        acc = self.repo.get(account_id)
        if acc is None:
            raise AppError(404, "ACCOUNT_NOT_FOUND", "Không tìm thấy tài khoản.")
        if acc.role.code == RoleCode.ADMIN.value:
            raise AppError(403, "ADMIN_PROTECTED", "Không thể thay đổi tài khoản Admin.")
        if acc.id == self.actor.id:
            raise AppError(403, "SELF_CHANGE", "Không thể tự thay đổi tài khoản của chính mình.")

        old: dict[str, Any] = {}
        new: dict[str, Any] = {}
        action = "ACCOUNT_UPDATE"
        # The name and phone of an internal account (the Admin created it and typed them). A customer's profile is the
        # customer's own.
        name = full_name.strip() if full_name is not None else None
        if (name is not None and name != acc.full_name) or (phone_given and phone != acc.phone):
            if acc.role.code not in INTERNAL_ROLES:
                raise AppError(422, "PROFILE_NOT_EDITABLE", "Hồ sơ của khách hàng do chính khách sửa. Admin chỉ sửa tên và số "
                               "điện thoại của tài khoản nội bộ.")
            if name is not None and name != acc.full_name:
                old["full_name"], new["full_name"], acc.full_name = acc.full_name, name, name
            if phone_given and phone != acc.phone:
                old["phone"], new["phone"] = acc.phone, phone
                acc.phone, acc.phone_verified_at = phone, None      # a new number must be verified again (FR-53)
        # D05 (audit 2026-11-27): taking an account out of its job must not strand the work it holds. Until now locking a
        # Staff left their orders, refunds and ETA changes with nobody (only the assigned Staff may do those), and a locked
        # technician's started jobs could not be taken over by anyone.
        leaving = (status is not None and status != AccountStatus.ACTIVE and acc.status == AccountStatus.ACTIVE) or (
            role_code is not None and role_code != acc.role.code)
        left_behind: dict[str, list[int]] = {}
        if leaving:
            left_behind = self.open_work(acc.id)
            if left_behind and not force:
                raise AppError(409, "ACCOUNT_HAS_OPEN_WORK",
                               "Tài khoản này còn đang giữ việc. Quản lý phân công lại đơn / job / robot trước, hoặc gửi "
                               "force = true kèm lý do trong trường hợp khẩn cấp.", left_behind)
            if left_behind and not (reason or "").strip():
                raise AppError(422, "REASON_REQUIRED", "Khoá hoặc đổi vai trò khi còn việc đang giữ cần ghi rõ lý do.")
        if role_code is not None and role_code != acc.role.code:
            if role_code not in INTERNAL_ROLES or acc.role.code not in INTERNAL_ROLES:
                raise AppError(422, "ROLE_NOT_ALLOWED", "Chỉ đổi vai trò giữa Staff, Technical Staff và Manager.")
            role = self.repo.role_by_code(role_code)
            assert role is not None
            old["role"], new["role"], action = acc.role.code, role_code, "ROLE_CHANGE"
            acc.role_id, acc.role = role.id, role
        if status is not None and status != acc.status:
            old["status"], new["status"] = acc.status.value, status.value
            action = "ACCOUNT_LOCK" if status != AccountStatus.ACTIVE else "ACCOUNT_UNLOCK"
            acc.status = status
            if status == AccountStatus.ACTIVE:
                acc.failed_login_count, acc.locked_until = 0, None
        if new and leaving:
            revoked = self._revoke_agent_keys(acc.id)
            if revoked:
                new["agent_keys_revoked"] = revoked
            if left_behind:
                new["forced_with_open_work"] = left_behind       # what the Manager now has to reassign
        if new:
            audit.record(self.session, actor_id=self.actor.id, action=action, entity_type="account",
                         entity_id=acc.id, old=old, new=new, reason=reason, ip=self.ip)
        return acc


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
