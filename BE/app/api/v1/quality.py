"""Service G routes: evaluate a product photo against the approved sketch (Technical Staff), read results (Technical Staff, Manager)."""
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from app.api.deps import SessionDep, client_ip, require_roles
from app.api.v1.orders import optional_storage
from app.integrations.storage import ObjectStorage
from app.models.account import Account, RoleCode
from app.services.quality_ai import QualityAiService
from app.services.quality_service import QualityService

technician_router = APIRouter(prefix="/technician", tags=["Quality evaluation (Service G)"])
manager_router = APIRouter(prefix="/manager", tags=["Quality evaluation (Service G)"])
TechDep = Annotated[Account, Depends(require_roles(RoleCode.TECHNICAL_STAFF.value))]
ManagerDep = Annotated[Account, Depends(require_roles(RoleCode.MANAGER.value))]
StorageDep = Annotated[ObjectStorage | None, Depends(optional_storage)]


class EvaluateIn(BaseModel):
    page: int = Field(default=1, ge=1, le=10, description="Trang của phác thảo mà ảnh này chụp (mặc định trang 1).")


class OverlayResult(BaseModel):
    """Chỉ là gợi ý: người kết luận Đạt / Không đạt vẫn là kỹ thuật viên. Không lưu lại."""
    verdict: Literal["PASS", "NEEDS_REVIEW", "FAIL"] = Field(description=(
        "PASS: không thấy chỗ nào khác. FAIL: nét thiếu quá `fail_missing_pct` hoặc nét thừa quá `fail_extra_pct`. NEEDS_REVIEW: có chỗ khác "
        "nhưng ít hơn thế, hoặc ảnh gốc không đủ rõ để kết luận."))
    reasons: list[Literal["MISSING", "EXTRA", "ORIGINAL_UNCLEAR"]] = Field(description="Vì sao không phải PASS.")
    missing_places: int = Field(description="Số chỗ ảnh gốc có nét mà sản phẩm không có.")
    extra_places: int = Field(description="Số chỗ sản phẩm có nét mà ảnh gốc không có.")
    missing_pct: float = Field(description="Phần nét của ảnh gốc bị thiếu trên sản phẩm (%, theo chiều dài nét).")
    extra_pct: float = Field(description="Phần nét của sản phẩm không có trong ảnh gốc (%).")
    fail_missing_pct: float
    fail_extra_pct: float


class OverlayOut(BaseModel):
    overlay_url: str = Field(description="Liên kết có chữ ký (30 phút): ảnh gốc của khách giữ nguyên, mực tách từ ảnh sản phẩm vẽ đè lên, chỗ khác nhau được khoanh tròn (tối đa 12 chỗ lớn nhất).")
    input_id: int = Field(description="Ảnh gốc đã dùng (`customer-original` → `photos[].input_id`).")
    product_color: str = Field(description="Màu mực sản phẩm trong ảnh (#RRGGBB), chọn cho nổi trên giấy và mực của ảnh gốc.")
    original_color: str = Field(description="Màu mực của ảnh gốc (#RRGGBB), cho chú thích.")
    result: OverlayResult


class QualityOut(BaseModel):
    id: int
    photo_id: int
    job_id: int
    page: int
    method: str
    verdict: str = Field(description="Service G: PASS | NEEDS_REVIEW | FAIL, ngưỡng mặc định CHƯA kiểm chứng (xem metrics.thresholds.source). "
                                     "AI (`method` ai-photo-check/1): PASS = AI không thấy gì, NEEDS_REVIEW = nên xem lại hoặc AI không đọc được; "
                                     "AI không bao giờ ghi FAIL. Kết luận riêng của AI: `metrics.finding` "
                                     "(NOTHING_FOUND | LOOK_CLOSER | NOT_CHECKED), chỉ để gợi ý.")
    metrics: dict[str, Any]
    overlay_url: str | None = Field(description="Ảnh chồng: xanh dương = nét đo được, xanh lá = nét có đủ, đỏ = nét kế hoạch bị thiếu.")
    created_at: datetime
    advisory: str


def _tech(session: SessionDep, tech: TechDep, storage: StorageDep, request: Request) -> QualityService:
    return QualityService(session, tech, storage, client_ip(request))


def _mgr(session: SessionDep, manager: ManagerDep, storage: StorageDep, request: Request) -> QualityService:
    return QualityService(session, manager, storage, client_ip(request))


def _tech_ai(session: SessionDep, tech: TechDep, storage: StorageDep, request: Request) -> QualityAiService:
    return QualityAiService(session, tech, storage, client_ip(request))


Tech = Annotated[QualityService, Depends(_tech)]
TechAi = Annotated[QualityAiService, Depends(_tech_ai)]
Mgr = Annotated[QualityService, Depends(_mgr)]


@technician_router.post("/jobs/{job_id}/photos/{photo_id}/evaluate", response_model=QualityOut, status_code=status.HTTP_201_CREATED,
                        summary="Service G: so ảnh chụp bản viết với phác thảo đã duyệt (mm, độ phủ, Chamfer, Hausdorff, ảnh chồng)",
                        responses={422: {"description": "PAPER_NOT_FOUND / PAPER_TOO_SMALL / NO_INK / NO_MATCH / PHOTO_UNREADABLE: ảnh không đo được, không đoán"}})
def evaluate(job_id: int, photo_id: int, body: EvaluateIn, svc: Tech) -> QualityOut:
    return QualityOut(**svc.to_out(svc.evaluate(job_id, photo_id, body.page)))


@technician_router.post("/jobs/{job_id}/photos/{photo_id}/overlay", response_model=OverlayOut,
                        summary="Áp mực của ảnh sản phẩm lên ảnh gốc khách gửi (FR-49): ảnh để xem, các chỗ khác nhau và kết quả gợi ý, không lưu lại",
                        responses={409: {"description": "NO_ORIGINAL_IMAGE: đơn không có ảnh gốc (gõ chữ theo mẫu) hoặc chỉ có PDF"},
                                   422: {"description": "WRITING_NOT_MATCHED (chữ trong ảnh sản phẩm không khớp trang đã duyệt) / ORIGINAL_NOT_MATCHED "
                                                        "(không đặt được lên ảnh gốc) / PHOTO_UNREADABLE / SKETCH_EMPTY / PAGE_OUT_OF_RANGE"}})
def overlay(job_id: int, photo_id: int, body: EvaluateIn, svc: Tech) -> OverlayOut:
    return OverlayOut(**svc.overlay(job_id, photo_id, body.page))


@technician_router.get("/jobs/{job_id}/quality", response_model=list[QualityOut], summary="Các lần đánh giá chất lượng của job (mới → cũ)")
def tech_list(job_id: int, svc: Tech) -> list[QualityOut]:
    return [QualityOut(**svc.to_out(r)) for r in svc.list(job_id)]


@manager_router.get("/jobs/{job_id}/quality", response_model=list[QualityOut], summary="Quản lý: các lần đánh giá chất lượng của job")
def mgr_list(job_id: int, svc: Mgr) -> list[QualityOut]:
    return [QualityOut(**svc.to_out(r)) for r in svc.list(job_id)]


# ---- AI check of a product photo (owner 2026-12-03): photo problems, label, text read vs text written. Suggestions only.
class AiCheckIn(BaseModel):
    page: int = Field(default=1, ge=1, le=10, description="Trang của phác thảo mà ảnh này chụp (mặc định trang 1).")


class AiCheckStatusOut(BaseModel):
    enabled: bool = Field(description="Công tắc Admin `qc_ai_enabled`")
    available: bool = Field(description="Bật và có ít nhất một nhà cung cấp AI đọc ảnh")
    providers: list[str]
    daily_cap: int
    used_today: int


@technician_router.get("/ai-check/status", response_model=AiCheckStatusOut, summary="AI kiểm tra ảnh thành phẩm: đang bật không, hạn mức hôm nay")
def ai_status(svc: TechAi) -> AiCheckStatusOut:
    return AiCheckStatusOut(**svc.status())


@technician_router.post("/jobs/{job_id}/photos/{photo_id}/ai-check", response_model=QualityOut, status_code=status.HTTP_201_CREATED,
                        summary="AI kiểm tra một ảnh thành phẩm: lỗi ảnh, nhãn toàn cảnh / cận cảnh, chữ đọc được so với nội dung (chỉ gợi ý)",
                        responses={409: {"description": "AI_CHECK_DISABLED / FILE_MISSING"}, 429: {"description": "AI_DAILY_CAP"},
                                   503: {"description": "AI_CHECK_UNAVAILABLE / STORAGE_NOT_CONFIGURED"}})
def ai_check(job_id: int, photo_id: int, body: AiCheckIn, svc: TechAi) -> QualityOut:
    return QualityOut(**svc.to_out(svc.check(job_id, photo_id, body.page)))


@technician_router.get("/jobs/{job_id}/ai-checks", response_model=list[QualityOut], summary="Các lần AI kiểm tra ảnh thành phẩm của job (mới → cũ)")
def tech_ai_list(job_id: int, svc: Tech) -> list[QualityOut]:
    return [QualityOut(**svc.to_out(r)) for r in svc.list(job_id, ai=True)]


@manager_router.get("/jobs/{job_id}/ai-checks", response_model=list[QualityOut], summary="Quản lý: các lần AI kiểm tra ảnh thành phẩm của job")
def mgr_ai_list(job_id: int, svc: Mgr) -> list[QualityOut]:
    return [QualityOut(**svc.to_out(r)) for r in svc.list(job_id, ai=True)]
