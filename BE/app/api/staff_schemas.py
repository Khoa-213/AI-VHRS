"""Schemas for the workshop side (Staff / Manager): queue, intake, sketches, quotations, messages, privacy."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.api.order_schemas import InputOut, OrderOut, _ORM
from app.models.order import ComplexityLevel, OrderStatus, OrderType
from app.models.sketch import AdjustmentStatus, QuotationStatus

# 0040 / 0041: a sheet, "A4" / "A5" / "A6" or "WxH" in mm (stroke_ai.trajectory.sheet_key), as the sketch pages name it
PaperSizeLit = Annotated[str, StringConstraints(pattern=r"^(A4|A5|A6|[0-9]{2,3}(\.5)?x[0-9]{2,3}(\.5)?)$")]
RejectReasonLit = Literal["TOO_OLD", "DAMAGED", "MISSING_CONTENT", "PROHIBITED_CONTENT", "OTHER"]


# ---- queue & intake (UC-23, UC-24, UC-47) ----------------------------------------------------------
class WorkshopOrderRow(OrderOut):
    customer_name: str = ""
    assigned_staff_id: int | None = None
    complexity: ComplexityLevel | None = None
    privacy_accepted_at: datetime | None = None


class WorkshopInputOut(InputOut):
    file_url: str | None = Field(default=None, description="Signed link, valid 10 minutes")


class WorkshopOrderDetail(WorkshopOrderRow):
    inputs: list[WorkshopInputOut] = []
    warnings: list[str] = []
    final_sketch_version: int | None = None
    open_quotation_id: int | None = None


class AssignIn(BaseModel):
    staff_id: int


class AcceptIn(BaseModel):
    staff_id: int | None = Field(default=None, description="Manager only, when the order has no Staff yet.")


class RejectIn(BaseModel):
    reason: RejectReasonLit
    note: str | None = Field(default=None, max_length=1000, description="Required when reason = OTHER.")
    staff_id: int | None = None


class RequestInfoIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)
    staff_id: int | None = None


class StaffBrief(BaseModel):
    id: int
    full_name: str
    email: str
    open_orders: int


# ---- sketches (UC-25) ------------------------------------------------------------------------------
class SketchGenerateIn(BaseModel):
    paper_size: PaperSizeLit | None = Field(default=None, description="Default: the order's paper, else A4.")
    approach_note: str | None = Field(default=None, max_length=2000)
    seed: int | None = Field(default=None, description="Natural-variation seed (OT-3). Default: derived from the content, so it matches the studio preview.")


class SketchManualIn(BaseModel):
    trajectory: dict[str, Any] = Field(description='{"format":"vhrs-trajectory/1","pages":[{"paper":{"size":"A4"},'
                                                   '"strokes":[{"kind":"manual","points":[[x_mm,y_mm],...]}]}]}')
    approach_note: str | None = Field(default=None, max_length=2000)
    suggested_complexity: ComplexityLevel | None = None
    base_version: int | None = Field(default=None, ge=1, description=(
        "The version opened in the editor. OT-1: its strokes keep their regions and new ones are marked RESTORED."))


class SketchPatchIn(BaseModel):
    approach_note: str | None = Field(default=None, max_length=2000)
    suggested_complexity: ComplexityLevel | None = None


class SketchOut(_ORM):
    id: int
    version: int
    created_by: int
    similarity_score: Decimal | None
    suggested_complexity: ComplexityLevel | None
    estimated_writing_sec: int | None
    total_stroke_mm: Decimal | None
    pen_lift_count: int | None
    approach_note: str | None
    content_hash: str | None
    is_final: bool
    created_at: datetime
    preview_urls: list[str] = []
    image_urls: list[str] = []          # customer-facing JPEG per page (what the customer will see)
    trajectory_url: str | None = None   # signed link of the robot trajectory JSON
    warnings: list[str] = []
    region_counts: dict[str, int] = {}  # U4: {"ORIGINAL": n, "RESTORED": n, "INFERRED": n}; {} = no regions (OT-3, manual)
    render_profile_id: int | None = None
    preview_tier: str = "VISUAL"       # U6: VISUAL | CALIBRATED | PRODUCTION_READY
    watermark: dict[str, Any] | None = None   # U8: {code, text, method, pages: [{page_no, placement, cap_mm, strokes}]}


class InkVersionOut(BaseModel):
    """Level 2: the version drawn with InkSight's own strokes, which the Staff may choose (services/ink_version.py)."""
    allowed: bool = Field(description="false: đơn không phải OT-1 chế độ hỗ trợ (ASSISTED), không bao giờ có bản này")
    available: bool = Field(description="true: gọi được `POST .../stroke-order/adopt`")
    words: int | None
    words_used: int | None = Field(description="Số từ dùng nét InkSight; các từ còn lại giữ nét của phác thảo")
    kept_reasons: dict[str, int]
    preview_urls: list[str] = Field(default_factory=list, description="Ảnh xem trước từng trang, liên kết 10 phút")
    adopted_version: int | None = Field(description="Phiên bản đã tạo khi Staff chọn bản này")


class StrokeOrderOut(BaseModel):
    """The step that puts the strokes in the order a person writes them (services/writing_order.py), for one version."""
    state: Literal["OFF", "NOT_APPLICABLE", "PENDING", "RUNNING", "READY", "FAILED"]
    mode: Literal["inksight", "shadow", "off"]
    reason: str | None = Field(description="Vì sao không dùng được: ORDER_TYPE, ALREADY_ORDERED, NO_JOB, NEWER_VERSION, SKIPPED, "
                                           "NO_WORKER, WAIT_EXCEEDED, TURNED_OFF, NOT_NEEDED, REJECTED, WORKER, WORKER_LOST...")
    worker_alive: bool
    seconds_left: int | None = Field(description="PENDING / RUNNING: còn chờ tối đa bao lâu khi chốt")
    words: int | None
    words_applied: int | None
    words_changed: int | None = Field(description="Số từ có thứ tự hoặc chiều nét khác bản hiện tại")
    words_kept: int | None
    kept_reasons: dict[str, int]
    applied_version: int | None = Field(description="Phiên bản đã tạo từ kết quả này")
    ink: InkVersionOut


class SketchRegionOut(_ORM):
    """U4: a word region of an OT-1 sketch. Box in mm from the top-left of page `page_no`; strokes
    [stroke_start, stroke_end) of that page in the trajectory file."""
    id: int
    page_no: int
    region_no: int
    x0: Decimal
    y0: Decimal
    x1: Decimal
    y1: Decimal
    stroke_start: int
    stroke_end: int
    label: Literal["ORIGINAL", "RESTORED", "INFERRED"]
    confidence: Decimal | None
    metrics: dict[str, Any] | None
    text: str | None
    source: str
    note: str | None
    edited_by: int | None


class CompareMetric(BaseModel):
    from_: Any = Field(alias="from", serialization_alias="from")
    to: Any
    delta: float | int | None

    model_config = {"populate_by_name": True}


class ComparePage(BaseModel):
    page_no: int
    in_from: bool
    in_to: bool
    kept: int
    removed: int
    added: int
    changed: bool
    image_url: str | None = Field(description="JPEG chồng hai bản: xám = giữ, đỏ = bỏ, xanh dương = thêm (có dấu AI); null khi trang không đổi")


class CompareRegion(BaseModel):
    page_no: int
    region_no: int
    change: Literal["ADDED", "REMOVED", "LABEL_CHANGED", "EDITED"]
    from_label: str | None
    to_label: str | None
    text: str | None
    note: str | None


class CompareQuote(BaseModel):
    from_quotation_version: int
    to_quotation_version: int
    from_total: int
    to_total: int
    revision_reason: str | None


class SketchCompareOut(BaseModel):
    """U2: what changed between two sketch versions. A stroke that moved at all counts as removed + added."""
    from_version: int
    to_version: int
    from_sketch_id: int
    to_sketch_id: int
    identical: bool
    metrics: dict[str, CompareMetric]
    pages: list[ComparePage]
    regions: list[CompareRegion]
    legend: dict[str, str]
    quote: CompareQuote | None = None                 # customer view only
    versions_available: list[int] = []                # customer view only: versions sent before that can be compared


class RegionEditIn(BaseModel):
    action: Literal["REPLACE_STROKES", "TEXT", "REMOVE"]
    note: str = Field(min_length=1, max_length=1000, description="Why this region was changed (kept in the region + audit).")
    strokes: list[list[list[float]]] | None = Field(
        default=None, description="REPLACE_STROKES: [[[x_mm, y_mm], ...], ...] on the same page.")
    label: Literal["RESTORED", "INFERRED"] | None = Field(
        default=None, description="REPLACE_STROKES: RESTORED (redrawn from what the image shows, default) or INFERRED (guessed).")
    text: str | None = Field(default=None, max_length=200, description="TEXT: words written into the region box (always INFERRED).")
    font: str | None = Field(default=None, description="TEXT: single-line font, default cursive.")


class SketchDetailOut(SketchOut):
    trajectory: dict[str, Any]
    regions: list[SketchRegionOut] = []
    # V2 Phase H: the vhrs-sketch/2 document (stroke / word ids for the editor; each stroke's `provenance` and
    # `edited_by` [CUSTOMER | AI | STAFF]); `derived: true` = version saved before migration 0025, ids made on read
    document: dict[str, Any] | None = None
    edit_summary: dict[str, int] = {}     # {"strokes", "edited", "CUSTOMER", "AI", "STAFF"}: strokes changed by each


class StaffStrokeEditIn(BaseModel):
    """V2 Phase H: one Geometry Engine edit on the latest version (same ops and limits per order type as the customer's
    editor, `FE_API_GUIDE.md` 7r). Select by `stroke_ids` and / or `word_ids` of `document`."""
    op: Literal["translate", "rotate", "scale", "slant", "curvature", "smooth", "extend", "trim", "join", "split", "delete",
                "erase"]   # erase: eraser brush, params {paths: [{points, radius_mm}], page}, see FE_API_GUIDE 7r
    stroke_ids: list[str] = Field(default_factory=list, max_length=500)
    word_ids: list[str] = Field(default_factory=list, max_length=200)
    line_ids: list[str] = Field(default_factory=list, max_length=100, description="V2 Phase F: whole lines of `document`")
    paragraph_ids: list[str] = Field(default_factory=list, max_length=50, description="V2 Phase F: whole paragraphs")
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(min_length=1, max_length=300, description="Why (kept in the version's engine record + audit).")


class SketchBackdropOut(BaseModel):
    """The Staff editor's background for page `page`: the customer's photo placed on the page where the OT-1 v2 engine
    puts it (a JPEG of the whole page, to be drawn at (0, 0)-(width_mm, height_mm)). `url` null: `error` says why."""
    page: int
    input_id: int
    url: str | None = None       # signed link, 10 minutes
    error: str | None = None     # PDF_NOT_SUPPORTED_AI / FILE_MISSING / INVALID_IMAGE / NO_STROKES_FOUND ...


class CustomerSketchOut(BaseModel):
    """2026-12-03: the working sketch the customer sent with the order (drawn in the order's paper, pen and ink), for the
    workshop to see before and after taking the order. Version 1 of the workshop is made from it when the order is taken."""
    revision_id: int
    pages: int = Field(description="số trang; ảnh từng trang ở preview_url với ?page=1..pages")
    preview_url: str = Field(description="GET (kèm Bearer) → image/jpeg; thêm ?page=N cho trang N")
    inputs_changed: bool = Field(description=(
        "nội dung / ảnh / vật tư của đơn đã đổi sau khi vẽ phác thảo này (thường false: đơn đã gửi không sửa được)"))
    created_at: datetime


class StaffStrokeEditOut(SketchOut):
    report: dict[str, Any]               # {op, page, changed, added, removed, untouched_verified, max_point_shift_mm, limits}


# ---- quotations (UC-26) ----------------------------------------------------------------------------
class MaterialOptionIn(BaseModel):
    """One material option. Whatever the customer already chose is kept and may be left out; Staff only fill the rest."""
    paper_type_id: int | None = None
    pen_type_id: int | None = None
    ink_color_id: int | None = None


class QuotationCreateIn(BaseModel):
    complexity: ComplexityLevel | None = Field(default=None, description="K_cx; default: the sketch's suggestion.")
    char_count: int | None = Field(default=None, ge=0, le=1_000_000, description="N confirmed by Staff.")
    options: list[MaterialOptionIn] | None = Field(default=None, max_length=3,
                                                   description="1-3 material options when the customer chose 'workshop suggests'.")
    eta: date | None = None
    revision_reason: str | None = Field(
        default=None, max_length=1000,
        description="Required (422 REVISION_REASON_REQUIRED) when the customer asked for changes: why the price changed or stayed.")


class AdjustIn(BaseModel):
    adjusted_total: Decimal = Field(gt=0, description="VND, multiple of 100.")
    reason: str = Field(min_length=1, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class OptionSummary(BaseModel):
    option: int
    paper: str
    pen: str
    ink: str
    total: int
    min_deposit: int


class QuotationOut(_ORM):
    id: int
    order_id: int
    version: int
    sketch_id: int
    status: QuotationStatus
    adjustment_status: AdjustmentStatus
    line_items: list[dict[str, Any]]
    chosen_option: int | None
    char_count: int
    quantity: int
    complexity: ComplexityLevel
    computed_total: Decimal
    adjusted_total: Decimal | None
    adjustment_pct: Decimal | None
    adjustment_reason: str | None
    final_total: Decimal
    min_deposit_pct: Decimal
    eta: date | None
    sent_at: datetime | None
    valid_until: datetime | None
    approved_by: int | None
    approved_at: datetime | None
    customer_note: str | None
    revision_reason: str | None = None
    created_at: datetime
    options: list[OptionSummary] = []
    has_pdf: bool = False
    # Only on GET /workshop/quotations/{id} (null in lists and after a write): the same blocks the customer sees, so the
    # Staff detail form can be laid out like the customer's quote (2026-12-07).
    pdf_url: str | None = Field(default=None, description="Link PDF ký sẵn (hạn 10 phút), null khi chưa gửi")
    sketch: "SketchForCustomer | None" = Field(default=None, description="Phác thảo của báo giá, cùng dạng bản của khách")
    revision: "QuoteRevisionOut | None" = Field(default=None, description="Báo giá lại: lý do, phiên bản và giá trước")
    note: str | None = None
    ai_notice: str | None = None


class FileLinkOut(BaseModel):
    url: str
    expires_in: int = 600


# ---- messages (UC-27) ------------------------------------------------------------------------------
class AttachmentRef(BaseModel):
    path: str


class MessageIn(BaseModel):
    kind: Literal["TEXT", "ORDER_CARD"] = Field(default="TEXT", description="`ORDER_CARD`: the customer shares this order's card "
                                                "(no body, no attachments; the card always shows the order's current state).")
    body: str | None = Field(default=None, max_length=2000)
    attachments: list[AttachmentRef] = Field(default_factory=list, max_length=5)


class MessageUploadIn(BaseModel):
    mime_type: Literal["image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0)


class MessageUploadOut(BaseModel):
    path: str
    upload_url: str
    method: str
    expires_in: int


class AttachmentOut(BaseModel):
    url: str
    mime: str


class OrderCardOut(BaseModel):
    code: str
    order_type: OrderType
    order_status: OrderStatus
    quantity: int
    total_amount: Decimal | None = Field(default=None, description="null until a quotation has been approved")


class MessageOut(BaseModel):
    id: int
    sender_id: int
    mine: bool
    kind: Literal["TEXT", "ORDER_CARD"] = "TEXT"
    order_card: OrderCardOut | None = Field(default=None, description="Only for `ORDER_CARD`: read from the order's CURRENT state, "
                                            "so the card never disagrees with the order.")
    body: str | None
    attachments: list[AttachmentOut]
    read_at: datetime | None
    created_at: datetime


class MessagePage(BaseModel):
    items: list[MessageOut]
    total: int
    page: int
    page_size: int
    unread: int
    next_before_id: int | None = Field(default=None, description="Only with `latest=true` / `before_id`: pass it as `before_id` "
                                       "to load older messages; null = no older ones")


# ---- conversation list (one row per order that has messages) --------------------------------------------
class LastMessageOut(BaseModel):
    body: str | None
    kind: Literal["TEXT", "ORDER_CARD"]
    has_attachment: bool
    created_at: datetime
    mine: bool


class ConversationOut(BaseModel):
    order_id: int
    code: str
    order_type: OrderType
    order_status: OrderStatus
    customer_name: str | None = Field(default=None, description="Workshop side only; null for the customer")
    last_message: LastMessageOut
    unread: int


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    total: int
    page: int
    page_size: int


class UnreadCountOut(BaseModel):
    unread: int = Field(description="Messages from the other side not yet read, across all the caller's conversations")


# ---- customer: privacy + viewing the quote (UC-15, FR-52) ------------------------------------------
class PrivacyPolicyOut(BaseModel):
    version: str
    title: str | None = None
    body: str


class PrivacyDecisionIn(BaseModel):
    accept: bool


class ChangeRequestIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class RegionForCustomer(BaseModel):
    page_no: int
    region_no: int
    bbox_mm: list[Decimal]               # [x0, y0, x1, y1] from the page's top-left
    label: Literal["RESTORED", "INFERRED"]
    confidence: Decimal | None
    text: str | None


class SketchForCustomer(BaseModel):
    id: int | None = None          # send back as `sketch_id` when approving (U2)
    version: int
    preview_urls: list[str]
    image_urls: list[str] = []
    approach_note: str | None
    estimated_writing_sec: int | None
    similarity_score: Decimal | None
    restoration_mode: str | None = None        # U4 (OT-1): FAITHFUL | ASSISTED (null on an OT-1 order = FAITHFUL)
    region_counts: dict[str, int] = {}
    regions: list[RegionForCustomer] = []      # only the RESTORED / INFERRED ones, to highlight on the image
    preview_tier: str = "VISUAL"               # U6: VISUAL | CALIBRATED | PRODUCTION_READY
    preview_note: str | None = None            # U6: Vietnamese sentence to show next to the image
    watermark_text: str | None = None          # U8: the line the robot writes in the margin (null = none)


class QuoteRevisionOut(BaseModel):
    reason: str
    previous_version: int | None
    previous_total: Decimal | None


class QuotationCustomerOut(BaseModel):
    id: int
    version: int
    status: QuotationStatus
    line_items: list[dict[str, Any]]
    options: list[OptionSummary]
    chosen_option: int | None
    char_count: int
    quantity: int
    final_total: Decimal
    min_deposit_pct: Decimal
    eta: date | None
    valid_until: datetime | None
    pdf_url: str | None
    note: str = "Giá chưa bao gồm phí giao hàng."
    sketch: SketchForCustomer | None
    revision: QuoteRevisionOut | None = None
    ai_notice: str = "Phác thảo là bản tái tạo nét chữ bằng AI-VHRS, không phải văn bản gốc."


QuotationOut.model_rebuild()          # sketch / revision types are defined further down
