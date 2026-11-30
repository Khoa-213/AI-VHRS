"""Request/response schemas for catalog, pricing and customer orders (kept separate from ORM models)."""
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.order import DeliveryMethod, OrderInputKind, OrderStatus, OrderType, ProductionStatus
from app.api.ops_schemas import RefundAccount


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- catalog (FR-04, FR-09) -------------------------------------------------------------
class PaperOut(_ORM):
    id: int
    code: str
    name: str
    gsm: int
    surface: str
    size: str
    orientation: str = Field(default="PORTRAIT", description="0041: PORTRAIT (dọc) / LANDSCAPE (ngang): chiều viết của tờ giấy")
    sheet: str = Field(default="", description=(
        "0040 / 0041: tờ giấy BE dùng để vẽ phác thảo và robot viết: `A4` / `A5` / `A6` hoặc `RỘNGxCAO` mm (ví dụ `75x51`): "
        "số đo thật nếu đã đo, không thì kích thước chuẩn của khổ theo chiều viết"))
    sheet_mm: list[float] = Field(default_factory=list, description="[rộng, cao] mm của `sheet`")
    sheet_measured: bool = Field(default=False, description="true: `sheet` là số đo thật của tờ giấy")
    unit_price: Decimal
    image_url: str | None = Field(default=None, description="ảnh thật của loại giấy do xưởng tải lên (WebP, công khai); null: chưa có")
    face_url: str | None = Field(default=None, description=(
        "0039: ảnh phẳng của MỘT tờ giấy (cả tờ, đặt đứng); phác thảo và ảnh xem trước được BE vẽ trên chính ảnh này. null: chưa "
        "có, BE vẽ trên màu giấy `tone_hex` (hoặc nền gần trắng nếu cũng chưa có màu)"))
    tone_hex: str | None = Field(default=None, description="màu của tờ giấy (#RRGGBB, từ `specs.tone_hex`); null: chưa nhập")
    writing: dict[str, Any] | None = Field(default=None, description=(
        "giấy in sẵn hoạ tiết / dòng kẻ: `{safe_margins_mm?: {top, bottom, left, right}, line_pitch_mm?, first_line_mm?, "
        "font_size_every_line_mm?}`. BE tự nới lề theo `safe_margins_mm` và đặt chữ lên dòng kẻ; cỡ chữ lớn hơn "
        "`font_size_every_line_mm` thì chữ viết cách dòng. null: giấy trơn"))


class PenOut(_ORM):
    id: int
    code: str
    name: str
    category: str
    stroke_width_mm: Decimal
    surcharge: Decimal
    image_url: str | None = Field(default=None, description="ảnh thật của bút / nét bút; null: chưa có (FE vẽ vạch theo stroke_width_mm)")


class InkOut(_ORM):
    id: int
    pen_type_id: int
    name: str
    hex_code: str | None
    unit_price: Decimal
    image_url: str | None = Field(default=None, description="ảnh mẫu màu mực thật; null: chưa có (FE tô chấm theo hex_code)")


class PenWithInksOut(PenOut):
    inks: list[InkOut]


class SuggestMaterialsOut(BaseModel):
    """Everything the customer can still pick after choosing the paper: the pens that suit it, each with its inks."""
    paper: PaperOut
    pens: list[PenWithInksOut]


class TemplateOut(_ORM):
    id: int
    code: str
    name: str
    kind: str
    preview_url: str | None = Field(description=(
        "ảnh mẫu của mẫu chữ, mở được trực tiếp: ảnh đã lưu ở kho công khai, hoặc ảnh BE vẽ "
        "(`/catalog/templates/{id}/preview`). Tương đối (`/api/v1/...`) khi BE chưa đặt PUBLIC_BASE_URL"))


# ---- pricing (FR-10, FR-29) -------------------------------------------------------------
class EstimateIn(BaseModel):
    order_type: OrderType
    quantity: int = Field(default=1, ge=1, le=10000)
    paper_type_id: int | None = None
    pen_type_id: int | None = None
    ink_color_id: int | None = None
    text: str | None = Field(default=None, max_length=20000,
                             description="Typed content (OT-2/OT-3). Counted automatically; never ask the customer for N.")
    order_id: int | None = Field(default=None, description="Use the saved content of this order (incl. image estimates).")


class EstimateOut(BaseModel):
    chars_min: int
    chars_max: int
    price_min: Decimal
    price_max: Decimal
    min_deposit_pct: Decimal
    basis: Literal["TEXT", "IMAGE_ESTIMATE", "CANVAS", "MIXED", "MINIMUM_CHARGE"]
    materials_priced: bool
    note: str = "Giá ước tính, chưa gồm phí giao hàng. Báo giá chính thức sau khi có phác thảo."


# ---- orders (FR-05, FR-11, FR-55, FR-56) ---------------------------------------------------
class OrderCreateIn(BaseModel):
    order_type: OrderType
    quantity: int = Field(default=1, ge=1, le=10000)


class OrderUpdateIn(BaseModel):
    """Only the fields that are sent are changed."""
    order_type: OrderType | None = Field(default=None, description="Đổi loại đơn khi còn DRAFT (BR-03).")
    paper_type_id: int | None = None
    pen_type_id: int | None = None
    ink_color_id: int | None = None
    workshop_suggest_materials: bool | None = None
    quantity: int | None = Field(default=None, ge=1, le=10000)
    customer_note: str | None = Field(default=None, max_length=2000)
    restoration_mode: Literal["FAITHFUL", "ASSISTED"] | None = Field(
        default=None, description="OT-1 only (U4): FAITHFUL = only what is in the image; ASSISTED = Staff may fill missing parts (marked INFERRED).")
    physical_watermark: bool | None = Field(
        default=None, description="U8: robot writes a small verification line in the margin + certificate card with QR. "
                                  "Optional for OT-3 (customer's choice); always on for OT-1 (false is refused).")


class OrderOut(_ORM):
    id: int
    code: str
    order_type: OrderType
    order_status: OrderStatus
    production_status: ProductionStatus
    paper_type_id: int | None
    pen_type_id: int | None
    ink_color_id: int | None
    workshop_suggest_materials: bool
    quantity: int
    char_count: int | None
    estimated_price_min: Decimal | None
    estimated_price_max: Decimal | None
    total_amount: Decimal | None = None
    deposit_pct: Decimal | None = None
    deposit_amount: Decimal | None = None
    customer_note: str | None
    restoration_mode: str | None = None
    physical_watermark: bool = False            # U8: the customer's OT-3 choice
    watermark_required: bool = False            # U8: effective rule (always true for OT-1)
    info_request_note: str | None
    reject_reason: str | None
    reject_note: str | None
    eta: Any | None
    awaiting_acceptance_at: datetime | None = None
    accepted_product_at: datetime | None = None
    free_rewrite_used: bool = False
    delivery_method: DeliveryMethod | None = None
    delivery_address: dict[str, Any] | None = None
    pickup_slot_start: datetime | None = None
    pickup_slot_end: datetime | None = None
    shipping_carrier: str | None = None
    shipping_service_code: str | None = None
    shipping_eta: datetime | None = None
    received_confirmed_at: datetime | None = None
    completed_at: datetime | None = None
    last_saved_at: datetime
    submitted_at: datetime | None
    created_at: datetime


class InputOut(_ORM):
    id: int
    kind: OrderInputKind
    sort_order: int
    mime_type: str | None
    file_size_bytes: int | None
    rotation_deg: int | None
    crop_box: dict[str, Any] | None
    quality_result: dict[str, Any] | None
    is_quality_warning: bool
    confirmed: bool = True
    text_content: str | None
    template_id: int | None
    handwriting_style_id: int | None
    font_size_mm: Decimal | None
    alignment: str | None
    layout: dict[str, Any] | None
    canvas_data: dict[str, Any] | None
    layout_remap: dict[str, int] | None = None     # V2 Phase D: PUT text with keep_layout; what of the old layout was kept


class OrderDetailOut(OrderOut):
    inputs: list[InputOut] = []
    warnings: list[str] = []
    pickup_cancel_at: datetime | None = Field(default=None, description=(
        "An order waiting to be collected whose customer was called about it: after this moment it is cancelled and nothing "
        "is given back (the workshop told the customer by notification, e-mail and SMS). Null otherwise."))


class TextInputIn(BaseModel):
    text_content: str = Field(min_length=1, max_length=20000)
    template_id: int | None = None
    handwriting_style_id: int | None = None
    font_size_mm: Decimal | None = Field(default=None, ge=4, le=100, description="Cỡ chữ (chiều cao chữ hoa, mm), 4–100; bỏ trống = 8.")
    alignment: Literal["LEFT", "CENTER", "RIGHT", "JUSTIFY"] | None = Field(
        default=None, description="Căn ngang trong vùng giữa lề trái/phải; bỏ trống = CENTER.")
    layout: dict[str, Any] | None = Field(default=None, description=(
        'Cỡ chữ và kiểu chữ theo từng đoạn và vị trí trên trang (xem `GET /catalog/text-styles`): {"version": 1, '
        '"line_spacing": 1.2, "margins_mm": {"top": 15, "bottom": 15, "left": 15, "right": 15}, "vertical_align": '
        '"TOP"|"MIDDLE"|"BOTTOM", "spans": [{"start": 0, "end": 12, "size_mm": 14, "italic": true, "underline": '
        '"single"|"double", "strike": true}]}. `start`/`end` là vị trí ký tự (code point) trong nội dung đã chuẩn hoá NFC, '
        '[start, end). Lề mỗi phía 5–80 mm (mặc định 15, phía nào không gửi lấy 15); bỏ trống `vertical_align` = MIDDLE: '
        'mặc định khối chữ nằm giữa tờ giấy. PUT thay thế toàn bộ: không gửi `layout` nghĩa là xoá định dạng và về vị trí '
        'mặc định. Không có chữ đậm. V2 Phase D: `paragraphs` [{"index", "line_spacing"?, "alignment"?, '
        '"space_before_mm"?}] định dạng riêng từng đoạn văn (tách theo xuống dòng, đếm từ 0).'))
    keep_layout: bool = Field(default=False, description=(
        "V2 Phase D: true và không gửi `layout` → bố cục đang lưu đi theo chữ mới (phần chữ không đổi giữ định dạng, đoạn "
        "văn giữ / sửa tại chỗ giữ định dạng đoạn). Kết quả trong `layout_remap`."))


class CanvasInputIn(BaseModel):
    canvas_data: dict[str, Any] = Field(
        description='{"strokes": [{"points": [{"x": mm, "y": mm, "p": 0..1}, ...]}, ...]}  (x, y in millimetres)')


class UploadUrlIn(BaseModel):
    kind: Literal["ORIGINAL_IMAGE", "HANDWRITING_SAMPLE"]
    mime_type: Literal["image/jpeg", "image/png", "application/pdf"]
    size_bytes: int = Field(gt=0)


class UploadUrlOut(BaseModel):
    input_id: int
    upload_url: str
    method: str
    expires_in: int


class ImagePatchIn(BaseModel):
    rotation_deg: Literal[0, 90, 180, 270] | None = None
    crop_box: dict[str, float] | None = Field(
        default=None, description='{"x","y","w","h"}: 0..1 fractions of the (rotated) image, or pixels')


class SubmitIn(BaseModel):
    terms_accepted: bool
    confirm_right_to_use: bool = Field(
        default=False, description="OT-2 only: customer confirms the right to use the handwriting (BR-23).")


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    refund_account: RefundAccount | None = Field(
        default=None, description="Only when cancelling after the deposit: where to send the refund. Required when "
                                  "GET /orders/{id}/cancel-preview says account_required (deposit paid via payOS).")
    use_last_refund_account: bool = Field(
        default=False, description="2026-11-30: send the refund to the account of the customer's last refund "
                                   "(`GET /me/refund-account`) instead of typing it; `refund_account` wins when both are sent.")


class FileUrlOut(BaseModel):
    url: str
    expires_in: int


class StyleOut(_ORM):
    id: int
    name: str
