"""AI check of a customer's photo (owner 2026-12-03). It runs by itself when an upload is confirmed with `ai_consent`
(`POST /orders/{id}/inputs/{input_id}/confirm`); here are what the upload area shows before (`/orders/ai-photo-check/info`)
and, for an OT-2 handwriting sample, the letters and marks the text needs that the sample does not show."""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.deps import SessionDep, client_ip, require_roles
from app.api.v1.orders import optional_storage
from app.integrations.storage import ObjectStorage
from app.models.account import Account, RoleCode
from app.services.photo_ai import PhotoAiService

router = APIRouter(prefix="/orders", tags=["Orders: AI photo check"])
CustomerDep = Annotated[Account, Depends(require_roles(RoleCode.CUSTOMER.value))]


def _svc(session: SessionDep, customer: CustomerDep, request: Request,
         storage: Annotated[ObjectStorage | None, Depends(optional_storage)]) -> PhotoAiService:
    return PhotoAiService(session, customer, storage, ip=client_ip(request))


Svc = Annotated[PhotoAiService, Depends(_svc)]


class AiCheckInfoOut(BaseModel):
    enabled: bool = Field(description="Công tắc Admin `photo_ai_check_enabled`")
    available: bool = Field(description="Bật và có ít nhất một nhà cung cấp AI đọc ảnh: chỉ khi đó mới hiện ô đồng ý")
    providers: list[str]
    consent_text: str = Field(description="Câu hiện cạnh ô đồng ý trên vùng tải ảnh.")


class PhotoAiOut(BaseModel):
    enabled: bool = Field(description="Công tắc Admin `photo_ai_check_enabled`")
    available: bool = Field(description="Bật và có ít nhất một nhà cung cấp AI đọc ảnh")
    providers: list[str]
    consent_text: str
    result: dict[str, Any] | None = Field(description=(
        "Lần kiểm tra gần nhất của ảnh (mất khi ảnh được xoay / cắt lại): {method, status: CHECKED | NOT_READ | "
        "UNREADABLE_ANSWER, issues, issue_texts, view, transcript, provider, model, advisory, checked_at}. null: chưa kiểm tra."))
    sample: dict[str, Any] | None = Field(description=(
        "Chỉ mẫu chữ OT-2 đã kiểm tra: {letters, capitals, marks, mark_texts, complete} là chữ cái / chữ hoa / dấu nội dung "
        "cần mà mẫu chưa có, tính với nội dung hiện tại; `reason: NO_TEXT_YET` khi chưa nhập nội dung."))


@router.get("/ai-photo-check/info", response_model=AiCheckInfoOut,
            summary="AI kiểm tra ảnh khách: đang bật không và câu xin đồng ý hiện trên vùng tải ảnh")
def info(svc: Svc) -> AiCheckInfoOut:
    return AiCheckInfoOut(**svc.info())


@router.get("/{order_id}/inputs/{input_id}/ai-check", response_model=PhotoAiOut,
            summary="Kết quả AI kiểm tra một ảnh; mẫu chữ OT-2: chữ cái và dấu nội dung cần mà mẫu chưa có (không gọi AI)")
def get_check(order_id: int, input_id: int, svc: Svc) -> PhotoAiOut:
    return PhotoAiOut(**svc.get(order_id, input_id))
