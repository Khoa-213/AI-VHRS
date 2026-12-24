"""Request / response schemas for payments, the Manager's catalog / pricing / robot administration and scheduling."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.catalog import PaperOrientation, PaperSize, TemplateKind
from app.models.ops import IncidentType, JobEventType, JobStatus, PaymentGateway, PaymentStatus, PaymentType, RobotStatus
from app.models.order import StyleStatus

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=30,
                                        pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Money = Annotated[int, Field(ge=0, le=10_000_000_000)]
Surface = Literal["PLAIN", "ART", "GLOSSY", "COATED", "CARD", "OTHER"]
PenCategory = Literal["BALLPOINT", "GEL", "FINELINER", "FOUNTAIN", "BRUSH", "MARKER"]


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- customer: approve + deposit
class ApproveQuotationIn(BaseModel):
    option: int | None = Field(default=None, ge=1, le=3, description="Required when the quote has several material options.")
    deposit_pct: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=2,
                                        description="Share of the total paid now; from the quote's minimum up to 100. Default: the minimum.")
    sketch_id: int | None = Field(default=None, description=(
        "U2: `sketch.id` of the quotation view the customer is looking at; 409 SKETCH_VERSION_STALE if the sketch changed meanwhile."))


class StartDepositIn(BaseModel):
    gateway: PaymentGateway = PaymentGateway.VNPAY


class MockCheckoutIn(BaseModel):
    result: Literal["SUCCESS", "FAILED"] = "SUCCESS"


class PaymentOut(_ORM):
    id: int
    order_id: int
    type: PaymentType
    amount: Decimal
    deposit_pct: Decimal | None
    gateway: PaymentGateway
    gateway_txn_id: str | None
    status: PaymentStatus
    paid_at: datetime | None
    created_at: datetime
    mode: str = Field(default="MOCK", description="MOCK = simulated, no money. SANDBOX = the gateway's test environment. "
                                                  "LIVE = real money.")
    checkout_path: str | None = Field(default=None, description="MOCK only: where the simulated gateway page lives while PENDING.")
    pay_url: str | None = Field(default=None, description="SANDBOX/LIVE: send the customer's browser here while PENDING.")
    pay_url_expires_at: datetime | None = Field(default=None, description="After this the link is dead: start the payment again.")
    qr_code: str | None = Field(default=None, description="PAYOS: the VietQR string (EMV) to draw as a QR code while PENDING. "
                                "The amount and the transfer content are inside it.")
    bank: dict | None = Field(default=None, description="PAYOS: who receives the transfer and what it must say "
                              "({bin, account_number, account_name, amount, content}); show it next to the QR as a fallback.")
    needs_refund: bool = False
    refund_state: Literal["DUE", "IN_PROGRESS", "DONE"] | None = Field(
        default=None, description="Rows with `needs_refund` only: DUE = the workshop has not opened the refund yet, IN_PROGRESS = a "
                                  "refund request is open, DONE = the money was sent back. Tells the customer's pages what to say.")
    refund: RefundInfo | None = Field(default=None, description="REFUND rows only: why, from which payment, where to and the "
                                      "bank / gateway reference once Staff has paid it out.")


class RefundAccount(BaseModel):
    """Where the customer wants a refund sent (bank transfer). Shown in full to Staff, masked to the customer."""
    bank_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6,20}$")]
    account_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class RefundInfo(BaseModel):
    kind: Literal["CANCELLATION", "ORPHAN"]
    refund_of_id: int
    reason: str | None
    rule: str | None = Field(default=None, description="CANCELLATION: BR14_BEFORE_SCHEDULE | BR14_AFTER_SCHEDULE | "
                             "BR16_ETA_POSTPONED | WORKSHOP_CANCEL | MANAGER_CLOSE (D08: a Manager closed an order stuck "
                             "after production and chose the amount)")
    deduction: int = Field(default=0, description="Kept by the workshop (the setup fee under BR14_AFTER_SCHEDULE).")
    account: RefundAccount | None = None
    reference: str | None = Field(default=None, description="Bank / gateway reference Staff entered when confirming.")
    confirmed_at: datetime | None = None


class GatewayInfo(BaseModel):
    gateway: PaymentGateway
    mode: str = Field(description="MOCK | SANDBOX | LIVE")
    enabled: bool = Field(description="False = not configured on the server: do not offer it to the customer.")


class VnpayIpnAck(BaseModel):
    RspCode: str
    Message: str


class WebhookResult(BaseModel):
    result: Literal["PROCESSED", "ALREADY_PROCESSED", "IGNORED"]
    status: str
    order_status: str | None = None
    needs_refund: bool | None = None


# ---------------------------------------------------------------- manager: materials
SheetMm = Annotated[Decimal, Field(ge=30, le=297, decimal_places=1)]
SpecMm = Annotated[Decimal, Field(ge=0, le=300, decimal_places=1)]


class PaperWritingIn(BaseModel):
    """2026-11-30: the printed sheet as the Manager measured it, mm (stored as material specs with source MEASURED). The
    margins keep the text off the printed decoration; on a ruled sheet `first_line_mm` (from the top edge) and
    `line_pitch_mm` place every printed line, and the text stands on them."""
    margin_top_mm: SpecMm | None = None
    margin_bottom_mm: SpecMm | None = None
    margin_left_mm: SpecMm | None = None
    margin_right_mm: SpecMm | None = None
    first_line_mm: SpecMm | None = None
    line_pitch_mm: Annotated[Decimal, Field(ge=3, le=40, decimal_places=1)] | None = None

    @model_validator(mode="after")
    def _ruling(self) -> "PaperWritingIn":
        if (self.first_line_mm is None) != (self.line_pitch_mm is None):
            raise ValueError("giấy có dòng kẻ cần cả first_line_mm (dòng đầu tính từ mép trên) và line_pitch_mm (khoảng cách dòng)")
        return self


class PaperIn(BaseModel):
    """0041 (owner 2026-11-30): the class (`size`), how the sheet lies (`orientation`, chosen first) and its measured size
    that way round; the printed margins and ruling. `code` is given by the system when left out (PAP-<size>-001)."""
    code: Code | None = None
    name: Name
    gsm: int = Field(gt=0, le=1000)
    surface: Surface
    size: PaperSize
    orientation: PaperOrientation = PaperOrientation.PORTRAIT
    sheet_width_mm: SheetMm | None = Field(default=None, description="Measured width as written on (with sheet_height_mm).")
    sheet_height_mm: SheetMm | None = Field(default=None, description="Measured height as written on (with sheet_width_mm).")
    writing: PaperWritingIn | None = None
    unit_price: Money
    stock_qty: int = Field(default=0, ge=0)
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000, description="Minimum level (0033); null = default")
    is_active: bool = True

    @model_validator(mode="after")
    def _measured(self) -> "PaperIn":
        if (self.sheet_width_mm is None) != (self.sheet_height_mm is None):
            raise ValueError("nhập cả chiều rộng và chiều cao đo được, hoặc bỏ trống cả hai")
        return self


class PaperPatch(BaseModel):
    name: Name | None = None
    gsm: int | None = Field(default=None, gt=0, le=1000)
    surface: Surface | None = None
    size: PaperSize | None = None
    orientation: PaperOrientation | None = None
    sheet_width_mm: SheetMm | None = None
    sheet_height_mm: SheetMm | None = None
    clear_measured_size: bool = Field(default=False, description="0041: true = forget the measured size (the class's nominal).")
    writing: PaperWritingIn | None = None
    unit_price: Money | None = None
    is_active: bool | None = None
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def _measured(self) -> "PaperPatch":
        if (self.sheet_width_mm is None) != (self.sheet_height_mm is None):
            raise ValueError("nhập cả chiều rộng và chiều cao đo được")
        return self


class PaperOut(_ORM):
    id: int
    code: str
    name: str
    gsm: int
    surface: str
    size: PaperSize
    orientation: PaperOrientation = PaperOrientation.PORTRAIT      # 0041
    sheet_width_mm: Decimal | None = None                          # 0040: measured, as written on; null = the class's nominal
    sheet_height_mm: Decimal | None = None
    sheet: str = ""                 # 0040 / 0041: the sheet the sketch and the robot use, "A4" / "A5" / "A6" or "WxH" mm
    sheet_mm: list[float] = []      # [width, height] of `sheet`
    sheet_measured: bool = False
    unit_price: Decimal
    stock_qty: int
    min_qty: int = 0
    is_active: bool
    specs: dict[str, Any] = {}      # U6: {key: {value, source, unit?, note?}}
    image_url: str | None = None    # 0030: the workshop's photo (public URL), null: none yet
    face_url: str | None = None     # 0039: the flat picture of one sheet the sketch is drawn on, null: none yet
    tone_hex: str | None = None     # the sheet's colour (specs.tone_hex)
    writing: dict[str, Any] | None = None   # what of the printed sheet the text follows (services/paper_look.writing)


class PenIn(BaseModel):
    """2026-11-30: `code` is given by the system when left out (PEN-<category>-001). The force band and the speed may be
    left out too: they are then the preset of the category (services/manager_catalog.PEN_PRESETS), marked in the specs as a
    preset not measured on this pen (`specs.force_profile`)."""
    code: Code | None = None
    name: Name
    category: PenCategory
    stroke_width_mm: Decimal = Field(gt=0, le=20, decimal_places=2)
    f_target_n: Decimal | None = Field(default=None, ge=Decimal("0.3"), le=2, decimal_places=2)
    f_min_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    f_max_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    f_hard_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    v_max_mm_s: Decimal | None = Field(default=None, gt=0, le=9999, decimal_places=1)
    surcharge: Money = 0
    stock_qty: int = Field(default=0, ge=0)
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000, description="Minimum level (0033); null = default")
    is_active: bool = True

    @model_validator(mode="after")
    def _force_band(self) -> "PenIn":
        given = [self.f_min_n, self.f_target_n, self.f_max_n, self.f_hard_n]
        if all(v is None for v in given):
            return self                                   # the category's preset
        if any(v is None for v in given):
            raise ValueError("nhập đủ 4 mức lực (F_min, F_target, F_max, F_hard) hoặc bỏ trống cả 4 để dùng mẫu của loại bút")
        if not (0 < self.f_min_n < self.f_target_n < self.f_max_n < self.f_hard_n):
            raise ValueError("cần 0 < F_min < F_target < F_max < F_hard")
        return self


class PenPatch(BaseModel):
    name: Name | None = None
    category: PenCategory | None = None
    stroke_width_mm: Decimal | None = Field(default=None, gt=0, le=20, decimal_places=2)
    f_target_n: Decimal | None = Field(default=None, ge=Decimal("0.3"), le=2, decimal_places=2)
    f_min_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    f_max_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    f_hard_n: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    v_max_mm_s: Decimal | None = Field(default=None, gt=0, le=9999, decimal_places=1)
    surcharge: Money | None = None
    is_active: bool | None = None
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000)


class PenOut(_ORM):
    id: int
    code: str
    name: str
    category: str
    stroke_width_mm: Decimal
    f_target_n: Decimal
    f_min_n: Decimal
    f_max_n: Decimal
    f_hard_n: Decimal
    v_max_mm_s: Decimal
    surcharge: Decimal
    stock_qty: int
    min_qty: int = 0
    is_active: bool
    specs: dict[str, Any] = {}
    image_url: str | None = None    # 0030: the workshop's photo (public URL), null: none yet


class InkIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    hex_code: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    unit_price: Money = 0
    stock_qty: int = Field(default=0, ge=0)
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000, description="Minimum level (0033); null = default")
    is_active: bool = True


class InkPatch(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] | None = None
    hex_code: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    unit_price: Money | None = None
    is_active: bool | None = None
    min_qty: int | None = Field(default=None, ge=0, le=1_000_000)


class InkOut(_ORM):
    id: int
    pen_type_id: int
    name: str
    hex_code: str | None
    unit_price: Decimal
    stock_qty: int
    min_qty: int = 0
    is_active: bool
    specs: dict[str, Any] = {}
    image_url: str | None = None    # 0030: the workshop's photo (public URL), null: none yet


class SpecsIn(BaseModel):
    """U6: replaces the whole `specs` object. Every value needs `source` SUPPLIER | MEASURED | ASSUMED."""
    specs: dict[str, Any]


class ProfileIn(BaseModel):
    paper_type_id: int
    pen_type_id: int
    ink_color_id: int
    robot_id: int | None = None
    line_width_mm: Decimal | None = Field(default=None, gt=0, lt=100)
    darkness: Decimal | None = Field(default=None, ge=0, le=1)
    bleed_mm: Decimal | None = Field(default=None, ge=0, lt=100)
    v_max_mm_s: Decimal | None = Field(default=None, gt=0, lt=10000)
    method: str | None = Field(default=None, max_length=500)
    evidence_uri: str | None = Field(default=None, max_length=1000)
    note: str | None = Field(default=None, max_length=1000)


class ProfilePatch(BaseModel):
    line_width_mm: Decimal | None = Field(default=None, gt=0, lt=100)
    darkness: Decimal | None = Field(default=None, ge=0, le=1)
    bleed_mm: Decimal | None = Field(default=None, ge=0, lt=100)
    v_max_mm_s: Decimal | None = Field(default=None, gt=0, lt=10000)
    method: str | None = Field(default=None, max_length=500)
    evidence_uri: str | None = Field(default=None, max_length=1000)
    note: str | None = Field(default=None, max_length=1000)


class ProfileVerifyIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class ProfileOut(_ORM):
    id: int
    paper_type_id: int
    pen_type_id: int
    ink_color_id: int
    robot_id: int | None
    line_width_mm: Decimal | None
    darkness: Decimal | None
    bleed_mm: Decimal | None
    v_max_mm_s: Decimal | None
    status: str
    method: str | None
    evidence_uri: str | None
    note: str | None
    measured_by: int | None
    measured_at: datetime | None
    verified_by: int | None
    verified_at: datetime | None
    created_at: datetime
    updated_at: datetime


class StockIn(BaseModel):
    mode: Literal["ADD", "SET"] = Field(description="ADD: change by `quantity` (may be negative). SET: set the new level.")
    quantity: int = Field(ge=-1_000_000, le=1_000_000)
    reason: Reason

    @model_validator(mode="after")
    def _set_non_negative(self) -> "StockIn":
        if self.mode == "SET" and self.quantity < 0:
            raise ValueError("SET cần quantity ≥ 0")
        return self


class CompatIn(BaseModel):
    is_compatible: bool
    note: str | None = Field(default=None, max_length=255)


class CompatOut(_ORM):
    paper_type_id: int
    pen_type_id: int
    is_compatible: bool
    note: str | None


# ---------------------------------------------------------------- manager: templates / styles
class TemplateIn(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40,
                                           pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")] | None = Field(
        default=None, description="2026-11-30: leave out and the system gives one (TPL-001).")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    kind: TemplateKind
    font_uri: str = Field(min_length=3, max_length=500, examples=["hershey:scripts"])
    is_active: bool = True


class TemplatePatch(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)] | None = None
    kind: TemplateKind | None = None
    font_uri: str | None = Field(default=None, min_length=3, max_length=500)
    is_active: bool | None = None


class TemplateAdminOut(_ORM):
    id: int
    code: str
    name: str
    kind: TemplateKind
    font_uri: str
    is_active: bool
    preview_url: str | None = None    # resolved address of the preview image (see catalog TemplateOut)


class StyleOut(_ORM):
    id: int
    owner_id: int
    name: str
    status: StyleStatus
    coverage_pct: Decimal | None
    right_to_use_confirmed: bool
    keep_consent: bool
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime


# ---------------------------------------------------------------- manager: robots
class RobotIn(BaseModel):
    code: Code | None = Field(default=None, description="2026-11-30: leave out and the system gives one (ROB-01).")
    robot_type: str = Field(default="FAIRINO_FR3", min_length=1, max_length=50)
    station: str | None = Field(default=None, max_length=50)
    status: RobotStatus = RobotStatus.AVAILABLE
    is_simulated: bool = False
    supported_pen_categories: list[PenCategory] | None = Field(
        default=None, description="Empty / null = any pen category.")
    note: str | None = Field(default=None, max_length=1000)


class RobotPatch(BaseModel):
    robot_type: str | None = Field(default=None, min_length=1, max_length=50)
    station: str | None = Field(default=None, max_length=50)
    status: RobotStatus | None = None
    is_simulated: bool | None = None
    supported_pen_categories: list[PenCategory] | None = None
    note: str | None = Field(default=None, max_length=1000)


class RobotOut(_ORM):
    id: int
    code: str
    robot_type: str
    station: str | None
    status: RobotStatus
    is_simulated: bool
    supported_pen_categories: list[str] | None
    note: str | None
    affected_job_ids: list[int] = Field(default=[], description="Planned jobs that need a new robot (maintenance / broken).")
    technician_id: int | None = Field(default=None, description="Technical Staff this robot is given to (0032); null = nobody.")
    technician_name: str | None = None


class RobotAssignIn(BaseModel):
    technician_id: int


# ---------------------------------------------------------------- manager: pricing
class DiscountTier(BaseModel):
    min_qty: int = Field(ge=2, le=100000)
    pct: Decimal = Field(ge=0, lt=100, decimal_places=2)


class PricingSaveIn(BaseModel):
    """Only the fields to change; the rest is copied from the active version."""
    u_ot1: Money | None = None
    u_ot2: Money | None = None
    u_ot3: Money | None = None
    w_min: Money | None = None
    s_ot1: Money | None = None
    s_ot2: Money | None = None
    s_ot3: Money | None = None
    k_simple: Decimal | None = Field(default=None, gt=0, le=99, decimal_places=2)
    k_medium: Decimal | None = Field(default=None, gt=0, le=99, decimal_places=2)
    k_complex: Decimal | None = Field(default=None, gt=0, le=99, decimal_places=2)
    discount_tiers: list[DiscountTier] | None = None
    p_min_pct: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=2,
                                      description="Minimum deposit share (BR-10).")
    adjust_threshold_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2,
                                                 description="Staff may adjust a quotation within +/- this % (BR-09).")
    canvas_mm_per_char: Decimal | None = Field(default=None, gt=0, le=1000, decimal_places=2)
    note: str | None = Field(default=None, max_length=500, description="Why the prices changed.")


class PricingOut(_ORM):
    id: int
    version: int
    is_active: bool
    u_ot1: Decimal
    u_ot2: Decimal
    u_ot3: Decimal
    w_min: Decimal
    s_ot1: Decimal
    s_ot2: Decimal
    s_ot3: Decimal
    k_simple: Decimal
    k_medium: Decimal
    k_complex: Decimal
    discount_tiers: list[dict[str, Any]]
    p_min_pct: Decimal
    adjust_threshold_pct: Decimal
    canvas_mm_per_char: Decimal
    note: str | None
    created_by: int | None
    created_at: datetime


# ---------------------------------------------------------------- manager: scheduling
class ProductionQueueRow(BaseModel):
    order_id: int
    code: str
    customer_name: str
    order_type: str
    quantity: int
    copies: int = Field(description="0046: copies the next job writes: `quantity`, or only the ones that failed QC.")
    eta: date | None
    production_status: str
    confirmed_at: datetime | None
    duration_min: int | None


class WorkingHoursOut(BaseModel):
    days: list[int] = Field(description="ISO weekdays, Monday = 1.")
    start: str = Field(description="Opening time, HH:MM in the workshop's time zone.")
    end: str = Field(description="Closing time, HH:MM in the workshop's time zone.")
    utc_offset_min: int


class ScheduleConfigOut(BaseModel):
    working_hours: WorkingHoursOut
    eta_buffer_days: int = Field(description="Margin added to a job's finish date before comparing it with the ETA.")
    lead_min: int = Field(description="A job is booked at least this long ahead (422 SLOT_TOO_SOON, with 15 minutes of grace).")
    early_start_min: int = Field(description="Preparing opens this long before the slot; earlier needs a reason.")
    late_remind_min: int = Field(description="Not started this long after the slot began: the technician is reminded.")
    late_alert_min: int = Field(description="... and this long: the Manager is told.")
    slot_step_min: int = Field(description="Step between the start times the suggestion tries.")
    eta_delivery_days: int = Field(description="BR-15: delivery days counted in the ETA until a carrier service is chosen.")


class Suggestion(BaseModel):
    robot_id: int
    robot_code: str
    is_simulated: bool
    technician_id: int
    technician_name: str
    slot_start: datetime
    slot_end: datetime
    finish_by: date
    eta_risk: bool = Field(description="True when finishing + hand-over margin is later than the promised ETA.")


class SuggestionOut(BaseModel):
    order_id: int
    duration_min: int
    writing_sec_per_copy: int
    quantity: int
    copies: int = Field(description="0046: copies this job would write (see the queue).")
    eta: date | None
    pen_category: str | None = Field(default=None, description="Pen category of the order, to tell which robots fit (BR-18).")
    stock_warnings: list[str]
    suggestions: list[Suggestion]


class ScheduleIn(BaseModel):
    robot_id: int | None = Field(default=None, description="Optional (0032): one of the technician's robots. Omit to let the "
                                                           "technician pick one of theirs before preparing.")
    technician_id: int
    slot_start: datetime
    note: str | None = Field(default=None, max_length=500)


class RescheduleIn(BaseModel):
    robot_id: int | None = None
    technician_id: int | None = None
    slot_start: datetime | None = None
    reason: Reason


class UnscheduleIn(BaseModel):
    reason: Reason


class CloseOrderIn(BaseModel):
    reason: str = Field(min_length=10, max_length=1000, description="Why the order is closed; shown to the customer.")
    refund_amount: Decimal = Field(default=Decimal(0), ge=0, decimal_places=0, description=(
        "How much of what the customer paid is given back (VND). From 0 to what was paid and not refunded yet; opens a "
        "refund request the Staff pay out by hand and confirm."))


class ToPickupIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000, description="What happened with the delivery (the carrier's reason, what was agreed).")


class PickupContactIn(BaseModel):
    result: Literal["CONTACTED", "UNREACHABLE"] = Field(description="CONTACTED: the customer was reached. UNREACHABLE: nobody "
                                                                    "answered. The countdown to the cancellation starts now.")
    note: str = Field(min_length=5, max_length=1000, description="What came of the call (when, what was agreed).")


class PickupMarkOut(BaseModel):
    result: str
    note: str | None
    marked_at: datetime
    marked_by_name: str = ""
    cancel_after_days: int
    cancel_at: datetime = Field(description="When the order is cancelled if it is still not collected (marked_at + the days).")


class PickupFollowupOut(BaseModel):
    order_id: int
    applies: bool = Field(description="The order waits to be collected at the workshop (READY_TO_DELIVER, PICKUP).")
    waiting_since: datetime | None
    waited_days: int
    overdue_days: int = Field(description="After this many days waiting the Managers are told and the contact may be recorded.")
    overdue: bool
    contacted_days: int = Field(description="Days until the cancellation after a CONTACTED record.")
    unreachable_days: int = Field(description="Days until the cancellation after an UNREACHABLE record.")
    mark: PickupMarkOut | None = Field(description="The record in force (the latest of this wait), or null: nothing counts down.")
    sms_enabled: bool = Field(default=False, description="The Admin switched text SMS to customers on; off by default, and "
                                                         "then the screen says nothing about SMS.")
    sms: Literal["OFF", "QUEUED", "NO_PHONE", "UNAVAILABLE"] | None = Field(
        default=None, description="Only in the answer to a new record. OFF: text SMS is switched off, nothing was tried. QUEUED: "
                                  "an SMS was handed over to be sent after the save (best effort). NO_PHONE: the order has no "
                                  "number. UNAVAILABLE: switched on, but this server cannot send a free-text SMS.")


class ClosePreviewOut(BaseModel):
    order_id: int
    order_status: str
    allowed: bool = Field(description="A Manager may close the order now.")
    error_code: str | None = Field(description="Why not: ORDER_CLOSE_UNSUPPORTED / SHIPMENT_IN_TRANSIT; null when allowed.")
    message: str | None
    refundable: Decimal = Field(description="What the customer paid and has not been refunded or promised back: the most "
                                            "`refund_amount` may be.")


class CloseOrderOut(BaseModel):
    order_id: int
    order_status: str
    refundable_before: Decimal = Field(description="what the customer had paid and not been refunded, before this close")
    refund_id: int | None = Field(description="the refund request opened (null when nothing is given back)")
    refund_amount: Decimal


class FinishOverrideIn(BaseModel):
    reason: str = Field(min_length=10, max_length=1000, description="Why the job is recorded as written without a reported robot run.")


class JobOut(_ORM):
    id: int
    order_id: int
    order_code: str = ""
    robot_id: int | None = Field(description="Null until the technician picks one of their robots (job SCHEDULED).")
    robot_code: str = ""
    technician_id: int
    technician_name: str = ""
    status: JobStatus
    is_rewrite: bool
    slot_start: datetime
    slot_end: datetime
    estimated_duration_min: int
    package_hash: str | None
    progress_pct: float | None = None
    downloaded_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    simulation_passed: bool | None = None
    # 2026-12-23: the slot is enforced
    slot_state: Literal["WAITING", "OPEN", "LATE", "MISSED", "RUNNING", "OVERRUN", "CLOSED"] = Field(default="CLOSED", description=(
        "WAITING: before `opens_at`, starting needs a reason. OPEN: may start. LATE: should have started. MISSED: only the "
        "Manager's reschedule helps. RUNNING / OVERRUN: in progress, inside / past its slot. CLOSED: over."))
    opens_at: datetime | None = Field(default=None, description="When preparing opens without a reason.")
    expected_end: datetime | None = Field(default=None, description="When the robot is expected free: `slot_end`, later for a job that runs over.")
    start_exception: dict[str, Any] | None = Field(default=None, description=(
        "Started off schedule: `kinds` (EARLY, OUT_OF_ORDER), `reason`, `planned_start`, `planned_end`, `skipped_job_ids`."))
    # 2026-12-24: filled by the Manager's schedule endpoints only
    pen_category: str | None = Field(default=None, description="Pen category of the order, to tell which robots fit (BR-18).")
    order_eta: date | None = Field(default=None, description="Promised delivery date of the order.")


class PrepareIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)] | None = Field(
        default=None, description="Needed to start before the window or before an earlier job of the robot.")


class TechnicianRobotRef(BaseModel):
    id: int
    code: str
    status: str
    supported_pen_categories: list[str] | None = Field(default=None, description="Pens this robot takes; null or empty = any pen (BR-18).")


class TechnicianOut(BaseModel):
    id: int
    full_name: str
    email: str
    active_jobs: int
    robots: list[TechnicianRobotRef] = Field(default=[], description="Robots given to this technician (0032).")


# ---------------------------------------------------------------- Technical Staff: production floor (Phase 4a)
_MAX_JSON_CHARS = 200_000


def _bounded(v: Any) -> Any:
    import json
    if v is not None and len(json.dumps(v)) > _MAX_JSON_CHARS:
        raise ValueError("dữ liệu quá lớn")
    return v


class CalibrationIn(BaseModel):
    """FR-44: checklist, force zero, paper probe points (P0, P1, P2 + optional grid), paper-to-robot transform.
    0041: `save_position` = the points are the 4 corners (P0 top-left, P1 top-right, P2 bottom-left, P3 bottom-right): they
    are fitted to the real sheet of the order's paper and saved as the robot's position for that sheet."""
    save_position: bool = False
    checklist: dict[str, bool]
    force_zero_offset: float = Field(allow_inf_nan=False, ge=-1000, le=1000, description="N, mean over 1 s with the pen in the air.")
    probe_points: list[dict[str, float]] = Field(max_length=400, description="[{x,y,z}, ...] in robot-base mm; the first three are P0, P1, P2.")
    frame_transform: dict[str, Any] | None = None
    height_map: dict[str, Any] | list[Any] | None = None
    force_curve: dict[str, Any] | list[Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "CalibrationIn":
        for v in (self.frame_transform, self.height_map, self.force_curve):
            _bounded(v)
        return self


class CalibrationFromSavedIn(BaseModel):
    """0036: the job takes the saved position of its paper; only this job's checklist and force zero are sent."""
    checklist: dict[str, bool]
    force_zero_offset: float = Field(default=0.0, allow_inf_nan=False, ge=-1000, le=1000)


SHEET_PATTERN = r"^(A4|A5|A6|[0-9]{2,3}(\.5)?x[0-9]{2,3}(\.5)?)$"


class PaperPositionIn(BaseModel):
    """0036/0037: the measured corners of one paper size on this robot, with the motion / workspace block of the station.
    Send `paper_size`; a `paper_type_id` (0036 clients) stands for its sheet. 0040: any sheet, "WxH" in mm."""
    paper_size: str | None = Field(default=None, pattern=SHEET_PATTERN, description="0040: A4, A5, A6 or WxH in mm (e.g. 112x165), as `sizes[].size`.")
    paper_type_id: int | None = Field(default=None, ge=1)
    probe_points: list[dict[str, float]] = Field(min_length=4, max_length=400, description="[{x,y,z}, ...] robot base frame, mm: "
                                                 "P0 top-left, P1 top-right, P2 bottom-left, then check points (P3 bottom-right).")
    frame_transform: dict[str, Any] | None = Field(default=None, description="The frame_transform block of calibration.json "
                                                   "(schema vhrs-motion/1). Without it a REAL run on this position is refused.")
    note: Annotated[str, StringConstraints(max_length=500)] | None = None

    @model_validator(mode="after")
    def _size(self) -> "PaperPositionIn":
        _bounded(self.frame_transform)
        return self


class PaperPositionCheckIn(BaseModel):
    """0038: the corners just measured, checked and fitted without saving."""
    paper_size: str = Field(pattern=SHEET_PATTERN)
    probe_points: list[dict[str, float]] = Field(min_length=4, max_length=400)


class CornerDeviation(BaseModel):
    corner: str
    deviation_mm: float
    ok: bool


class PaperPositionCheckOut(BaseModel):
    paper_size: str
    width_mm: float
    height_mm: float
    probe_points: list[dict[str, float]] = Field(description="P0..P3 on the fitted rectangle: what saving would store.")
    measured_points: list[dict[str, float]]
    corners: list[CornerDeviation]
    max_deviation_mm: float
    plane_max_mm: float = Field(description="Largest distance of a measured corner from the plane fitted through the four.")
    limit_mm: float = Field(description="A corner further than this from the rectangle is refused on save (CORNER_OFF_RECTANGLE).")
    ok: bool
    suspect: str | None = Field(default=None, description="When not ok: the corner most likely set down wrong (the other three "
                                "agree best with the sheet without it). The fit shares one corner's error out over all four.")


class PaperPositionRetireIn(BaseModel):
    reason: Annotated[str, StringConstraints(max_length=500)]


class PaperPositionOut(BaseModel):
    id: int
    robot_id: int
    paper_size: str = Field(description="0037: the size these corners are for; every paper of this size uses them. 0040: the "
                            "sheet, A4 / A5 / A6 or WxH in mm.")
    standard_size: str | None = Field(default=None, description="0040: the standard size that holds the sheet.")
    width_mm: float = 0
    height_mm: float = 0
    paper_type_id: int | None = Field(default=None, description="The paper picked when measuring, if any (0036 rows).")
    paper_code: str = ""
    paper_name: str = ""
    probe_points: Any = Field(description="0038: P0..P3 of the sheet-sized rectangle fitted to the measured corners (what a job uses).")
    measured_points: Any = Field(default=None, description="0038: the corners as measured; null on rows saved before 0038 "
                                 "(their probe_points are the measured corners).")
    fit: dict[str, Any] | None = Field(default=None, description="0038: {corners: [{corner, deviation_mm, ok}], max_deviation_mm, "
                                       "plane_max_mm, limit_mm, ok}; null before 0038.")
    frame_transform: dict[str, Any] | None = None
    has_motion: bool = Field(default=False, description="The motion / workspace block is saved with it (needed for a REAL run).")
    note: str | None = None
    is_active: bool
    measured_by: int | None = None
    measured_by_name: str = ""
    created_at: datetime
    retired_at: datetime | None = None
    retired_by_name: str = ""


class WritingAreaOut(BaseModel):
    """0040: the real sheet (null = the whole standard size), the margins that keep the pen off the printed decoration and
    the printed ruling, from the paper's specs. `sources`: SUPPLIER / MEASURED / ASSUMED per spec given."""
    sheet_width_mm: float | None = None
    sheet_height_mm: float | None = None
    margin_top_mm: float | None = None
    margin_bottom_mm: float | None = None
    margin_left_mm: float | None = None
    margin_right_mm: float | None = None
    line_pitch_mm: float | None = None
    first_line_mm: float | None = None
    sources: dict[str, str] = Field(default_factory=dict)


class WritingAreaIn(BaseModel):
    """0040: sent whole; a null field is removed. Sheet size: both or neither (neither = the whole standard size)."""
    sheet_width_mm: float | None = Field(default=None, ge=30, le=297)
    sheet_height_mm: float | None = Field(default=None, ge=30, le=297)
    margin_top_mm: float | None = Field(default=None, ge=0, le=150)
    margin_bottom_mm: float | None = Field(default=None, ge=0, le=150)
    margin_left_mm: float | None = Field(default=None, ge=0, le=150)
    margin_right_mm: float | None = Field(default=None, ge=0, le=150)
    line_pitch_mm: float | None = Field(default=None, ge=3, le=40)
    first_line_mm: float | None = Field(default=None, ge=0, le=300)


class PaperOfRobot(BaseModel):
    id: int
    code: str
    name: str
    size: str = Field(description="0040: the sheet, A4 / A5 / A6 or WxH in mm.")
    standard_size: str | None = None
    orientation: str = Field(default="PORTRAIT", description="0041: PORTRAIT / LANDSCAPE as the Manager entered the paper.")
    width_mm: float
    height_mm: float
    has_position: bool
    is_active: bool = True
    writing_area: WritingAreaOut | None = None


class PaperWritingAreaOut(BaseModel):
    paper_id: int
    name: str
    size: str
    standard_size: str
    width_mm: float
    height_mm: float
    writing_area: WritingAreaOut


class PaperSizeOfRobot(BaseModel):
    size: str
    standard_size: str | None = None
    custom: bool = Field(default=False, description="0040: a sheet that is not a whole A4 / A5 / A6.")
    paper_ids: list[int] = Field(default_factory=list, description="0040: every paper entered with this sheet.")
    width_mm: float
    height_mm: float
    has_position: bool
    papers: list[str] = Field(default_factory=list, description="Names of the papers on sale of this size.")


class PaperPositionsOut(BaseModel):
    robot_id: int
    robot_code: str
    positions: list[PaperPositionOut]
    sizes: list[PaperSizeOfRobot] = Field(default_factory=list, description="0037: A4, A5, A6, with whether this robot has a "
                                          "position in use for that size.")
    papers: list[PaperOfRobot] = Field(description="Every paper on sale, with whether this robot has a position in use for its size.")
    size_tolerance_mm: float = Field(default=10.0, description="P0-P1 / P0-P2 may differ from the paper's width / height by this much.")


class SavedPositionInfo(BaseModel):
    id: int
    paper_size: str = ""
    paper_type_id: int | None = None
    probes: int
    has_motion: bool
    measured_at: datetime
    measured_by_name: str = ""
    note: str | None = None


class CalibrationOut(_ORM):
    id: int
    job_id: int
    robot_id: int
    technician_id: int
    checklist: dict[str, Any] | None
    force_zero_offset: float | None
    probe_points: Any
    frame_transform: dict[str, Any] | None
    height_map: Any | None
    force_curve: Any | None
    is_valid: bool
    created_at: datetime


class SimulationIn(BaseModel):
    """FR-45: the workstation simulates the trajectory and reports the outcome; the server records it."""
    passed: bool
    errors: list[Annotated[str, StringConstraints(max_length=500)]] = Field(default_factory=list, max_length=100)
    report: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "SimulationIn":
        _bounded(self.report)
        return self


class JobEventIn(BaseModel):
    """Events the Robot Agent / app may post. DOWNLOADED, CALIBRATED, SIMULATED, START, WRITTEN, INCIDENT and
    HASH_MISMATCH are written by the server and refused here."""
    event_type: JobEventType
    stroke_index: int | None = Field(default=None, ge=0, le=10_000_000)
    progress_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    force_summary: dict[str, Any] | None = Field(default=None, description="{f_mean, f_max, rms_err_pct, in_band_pct, samples}")
    payload: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _size(self) -> "JobEventIn":
        _bounded(self.payload)
        return self


class JobEventOut(_ORM):
    id: int
    job_id: int
    event_type: JobEventType
    actor_id: int | None
    incident_id: int | None
    stroke_index: int | None
    force_summary: dict[str, Any] | None
    payload: dict[str, Any] | None
    occurred_at: datetime


class IncidentIn(BaseModel):
    type: IncidentType
    description: Reason
    robot_status_after: Literal["MAINTENANCE", "BROKEN"] | None = Field(
        default=None, description="Take the robot out of service (FR-39). Leave empty when the robot is fine.")


class IncidentOut(_ORM):
    id: int
    job_id: int | None
    robot_id: int | None
    reported_by: int
    type: IncidentType
    description: str
    robot_status_after: RobotStatus | None
    resolved_by: int | None
    resolved_at: datetime | None
    resolution_note: str | None
    created_at: datetime


class ResolveIncidentIn(BaseModel):
    note: Reason


class PackagePaper(BaseModel):
    name: str
    gsm: int
    surface: str
    size: str


class PackagePen(BaseModel):
    """PenProfile (BR-20): the force band the Robot Agent must keep and the speed cap."""
    name: str
    category: str
    stroke_width_mm: float
    f_target_n: float
    f_min_n: float
    f_max_n: float
    f_hard_n: float
    v_max_mm_s: float


class JobPackageOut(BaseModel):
    """FR-38 / UC-32. The trajectory itself is fetched from `trajectory_url`; the workstation must check that the
    SHA-256 of what it downloaded equals `package_hash` before it runs anything (MSG14 otherwise)."""
    job_id: int
    order_code: str
    order_type: str
    quantity: int
    is_rewrite: bool
    estimated_duration_min: int
    package_hash: str
    hash_algorithm: Literal["SHA-256"] = "SHA-256"
    trajectory_url: str
    trajectory_url_expires_in: int
    trajectory_format: str
    pages: int
    paper: PackagePaper | None
    pen: PackagePen | None
    ink_name: str | None
    ink_hex: str | None
    approach_note: str | None
    preview_url: str | None
    snapshot: "ProductionSnapshotBlock | None" = None    # U1: signed package; None = legacy job (hash check only)
    material_drift: list[str] = []                       # U1: catalog edits since the lock (the job uses the locked values)


class ProductionSnapshotBlock(BaseModel):
    """U1. Verify offline: Ed25519 signature of the UTF-8 bytes of `payload` with the public key `key_id`, then
    SHA-256(payload) == payload_sha256, then payload.sketch.trajectory_sha256 == SHA-256 of the downloaded trajectory."""
    snapshot_id: int
    package_id: str
    schema_: str = Field(alias="schema")
    payload: str
    payload_sha256: str
    signature: str
    key_id: str
    signature_algorithm: Literal["Ed25519"] = "Ed25519"
    model_config = {"populate_by_name": True}


JobPackageOut.model_rebuild()


class OpenRunInfo(BaseModel):
    run_id: str
    mode: str
    dry_run: bool
    started_at: datetime
    orphan: bool


class ManagerJobDetail(JobOut):
    """`GET /manager/jobs/{id}`: the job, plus what the Manager needs to decide on "written" (A02 / A06)."""
    quantity: int = Field(default=1, description="Copies this job writes (0046: a rewrite may write only the bad ones).")
    order_quantity: int = Field(default=1, description="Copies the order asks for.")
    copies_written: int = Field(default=0, description="Robot runs of this job that ended DONE (one per copy).")
    open_run: OpenRunInfo | None = Field(default=None, description="The run still open on the server; `orphan` = nobody is "
                                         "executing it, so `POST /manager/runs/{run_id}/close-orphan` may close it.")
    paper_held: int = Field(default=0, description="Sheets the job still holds (issued minus returned).")
    can_settle_stock: bool = Field(default=False, description="The job failed or was cancelled, still holds paper and was not "
                                                              "settled: `POST /manager/jobs/{id}/stock/settle {waste}`.")


class TechJobDetail(JobOut):
    order_type: str = ""
    quantity: int = Field(default=1, description="Copies THIS job writes (0046: a rewrite may write only the bad ones).")
    order_quantity: int = Field(default=1, description="Copies the whole order asks for.")
    eta: date | None = None
    paper_name: str | None = None
    paper_type_id: int | None = None
    paper_size: str | None = None
    sheet: dict[str, Any] | None = Field(default=None, description=(
        "0041: the sheet the job calibrates and writes on: {sheet, size, orientation, width_mm, height_mm, measured}."))
    ruled_lines: list[dict[str, Any]] = Field(default_factory=list, description=(
        "0041: on a ruled paper with a valid calibration, each printed line in robot coordinates "
        "[{no, y_mm, x_from_mm, x_to_mm, start: {x,y,z}, end: {x,y,z}}] (where the pen tip meets the line's two ends)."))
    sheet_mismatch: dict[str, Any] | None = Field(default=None, description=(
        "Owner 2026-12-06: {sketch: [sheet names the trajectory is laid out for], paper: the paper's sheet now, paper_mm} when "
        "they differ (the paper was measured again after the sketch); the job will not calibrate (409 PAPER_SIZE_MISMATCH) "
        "until the sketch is made again. null when they agree."))
    saved_position: SavedPositionInfo | None = Field(default=None, description="0036: the position saved for this job's paper on "
                                                     "this job's robot; `POST .../calibration/saved` takes it as the calibration.")
    pen_name: str | None = None
    ink_name: str | None = None
    approach_note: str | None = None
    calibration: CalibrationOut | None = None
    can_start: bool = Field(default=False, description="Downloaded, valid calibration and a passed simulation.")
    open_run: OpenRunInfo | None = Field(default=None, description="The robot run of this job that is still open on the server; "
                                         "`orphan` = nobody is executing it (agent offline or idle): it can be closed by hand.")
    copies_written: int = Field(default=0, description="Robot runs of this job that ended DONE (one per copy). 'Viết xong' needs "
                                "as many as `quantity`.")
    position_proven: bool = Field(default=False, description="Owner 2026-12-21: the current calibration came from a saved "
                                  "paper position that a REAL run already wrote on: the app offers to skip the dry run.")
    incidents: list[IncidentOut] = Field(default_factory=list)


class RefPaper(BaseModel):
    name: str
    gsm: int | None = None
    surface: str | None = None
    size: str | None = None
    need: int = Field(description="Sheets this job uses up: copies x sheets per copy (what `finish` deducts).")
    stock: int = Field(description="Catalog stock_qty now.")


class RefPen(BaseModel):
    name: str
    category: str | None = None
    stroke_width_mm: float | None = None
    need: int
    stock: int


class RefInk(BaseModel):
    name: str
    hex: str | None = None
    need: int
    stock: int


class JobReferenceOut(BaseModel):
    """What stays beside the job steps: the approved sketch, materials (need vs stock) and instructions. Read only."""
    job_id: int
    order_code: str
    quantity: int
    pages: int = Field(description="Sheets per copy, from the stored trajectory.")
    pages_assumed: bool = Field(description="True: storage could not answer, `pages` is 1 by assumption.")
    preview_url: str | None = Field(description="Signed link to the page-1 preview of the approved sketch; null when none.")
    preview_url_expires_in: int | None = None
    sketch_version: int | None = None
    paper: RefPaper | None = None
    pen: RefPen | None = None
    ink: RefInk | None = None
    approach_note: str | None = None


class JobCustomerSketch(BaseModel):
    revision_id: int
    pages: int
    preview_url: str = Field(description="`GET` it with `?page=n` (image/jpeg, the technician's token).")
    created_at: datetime


class JobCustomerPhoto(BaseModel):
    input_id: int
    mime_type: str | None = None
    is_pdf: bool = False
    url: str | None = Field(default=None, description="Photo turned and cropped as the customer set it (image/jpeg, the "
                                                      "technician's token); null for a PDF.")
    file_url: str | None = Field(default=None, description="A PDF only: signed link, valid 10 minutes.")


class JobCustomerOriginalOut(BaseModel):
    """What the customer sent with the order, beside the approved sketch. Read only."""
    job_id: int
    order_code: str
    sketch: JobCustomerSketch | None = Field(description="The sketch sent with the order; null when it was sent without one.")
    photos: list[JobCustomerPhoto] = Field(default_factory=list, description="The customer's original photos / PDFs, in order.")


# ---------------------------------------------------------------- stock in and out (migration 0033)
ItemKind = Literal["PAPER", "PEN", "INK"]
MoveKind = Literal["RECEIPT", "ISSUE", "RETURN", "ADJUST"]


class StockItemOut(BaseModel):
    item_kind: ItemKind
    item_id: int
    code: str | None = None
    name: str
    spec: str = ""
    unit: str = Field(description="tờ (paper) or cây (pen, ink: ink is counted in pens of that colour)")
    hex_code: str | None = None
    pen_type_id: int | None = Field(default=None, description="Ink only: the pen type it belongs to")
    is_active: bool
    stock_qty: int
    min_qty: int
    kept_for_jobs: int = Field(description="Paper only: at least one sheet per copy for each SCHEDULED job not issued yet")
    free: int = Field(description="stock_qty - kept_for_jobs (negative: scheduled jobs will be short)")
    status: Literal["OK", "LOW", "SHORT"] = Field(description="SHORT: free < 0; LOW: stock_qty < min_qty")


class ReceiptLineIn(BaseModel):
    item_kind: ItemKind
    item_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1_000_000)


class ReceiptIn(BaseModel):
    supplier: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    received_on: date | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    client_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=64)] | None = Field(
        default=None, description="A random id the form makes once: sending the same form twice returns the first receipt")
    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=100)


class ReceiptLineOut(BaseModel):
    item_kind: ItemKind
    item_id: int
    name: str
    quantity: int
    stock_after: int


class ReceiptOut(BaseModel):
    id: int
    code: str | None
    supplier: str | None
    received_on: date
    note: str | None
    created_by: int | None
    created_at: datetime
    lines: list[ReceiptLineOut]
    created: bool = Field(default=True, description="False: this client_ref was already saved; nothing was added again")


class StockMovementOut(BaseModel):
    id: int
    kind: MoveKind
    item_kind: ItemKind
    item_id: int
    item_name: str
    unit: str
    quantity: int = Field(description="Signed: + into the stock, - out of it")
    stock_after: int
    shortfall: int = 0
    job_id: int | None
    receipt_id: int | None
    receipt_code: str | None
    actor_id: int | None
    actor_name: str | None
    reason: str | None
    created_at: datetime


class JobStockLine(BaseModel):
    item_kind: ItemKind
    item_id: int
    name: str
    spec: str = ""
    unit: str
    hex_code: str | None = None
    need: int = Field(description="Paper: copies x sheets per copy. Pen and ink: 0, taken only when the pen is replaced")
    issued: int = Field(description="Taken for this job so far, minus what went back")
    stock: int


class JobStockOut(BaseModel):
    job_id: int
    pages: int
    pages_assumed: bool
    issued: bool = Field(description="The paper this job needs has been taken (or the order has no paper). Informative only since 2026-12-21: Prepare no longer waits for it")
    can_issue: bool = Field(description="The job is in a state where materials may be taken")
    lines: list[JobStockLine]
    movements: list[StockMovementOut]
    paper_held: int = Field(default=0, description="Sheets the job still holds (issued minus returned)")
    settled: bool = Field(default=False, description="The paper of this ended job was settled (automatically or by a person)")
    can_settle: bool = Field(default=False, description="The job failed or was cancelled and still holds paper: "
                                                        "`POST .../stock/settle {waste}` returns what was not spoiled")


class StockSettleIn(BaseModel):
    waste: int = Field(default=0, ge=0, le=100_000, description="Sheets spoiled (not returned). The rest of what the job holds "
                                                                "goes back to the shelf.")


class StockSettleOut(BaseModel):
    job_id: int
    held: int = Field(description="Sheets the job held before settling")
    waste: int
    returned: int


class IssueIn(BaseModel):
    paper: int = Field(ge=0, le=100_000, description="Sheets to take now (need + spare on the first issue)")
    new_pen: bool = Field(default=False, description="Take one new pen and one ink of the order's colour (Q1)")
    seen_issued: int = Field(ge=0, description="`lines[PAPER].issued` the screen showed: a different value means someone "
                                               "else took stock for this job meanwhile (409 STOCK_CHANGED)")


class FinishIn(BaseModel):
    waste: int = Field(default=0, ge=0, le=100_000, description="Sheets spoiled at the robot, not returned")


# ---------------------------------------------------------------- cancellation after the deposit and refunds (Phase 4d-1)
class CancelPreviewOut(BaseModel):
    order_id: int
    order_status: str
    production_status: str
    allowed: bool
    rule: str | None = Field(description="NO_PAYMENT | BR14_BEFORE_SCHEDULE | BR14_AFTER_SCHEDULE | BR16_ETA_POSTPONED | "
                                         "WORKSHOP_CANCEL; null when not allowed")
    error_code: str | None = Field(description="Why not: ORDER_CANCEL_UNSUPPORTED | JOB_RUNNING | CANCEL_AFTER_WRITING_STARTED")
    message: str
    paid: Decimal
    refund_amount: Decimal
    deduction: Decimal = Field(description="Kept by the workshop: the setup fee S_type of the approved quotation.")
    setup_fee: Decimal
    eta_postponed_days: int
    threshold_days: int = Field(description="BR-16: beyond this cumulative postponement a started order may be cancelled.")
    account_required: bool = Field(description="True: the cancel request must carry `refund_account` (payOS transfer).")


class WorkshopCancelIn(BaseModel):
    reason: Reason


class OrphanRefundIn(BaseModel):
    reason: Reason
    amount: int | None = Field(default=None, gt=0, description="Default: the whole amount that reached us.")
    refund_account: RefundAccount | None = None


class RefundConfirmIn(BaseModel):
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = Field(
        description="Bank transfer / gateway refund reference.")
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    refund_account: RefundAccount | None = Field(default=None, description="The account actually paid, if it was not on file.")


class RefundOut(BaseModel):
    id: int
    order_id: int
    order_code: str
    amount: Decimal
    gateway: PaymentGateway
    status: PaymentStatus
    mode: str
    created_at: datetime
    paid_at: datetime | None
    refund: RefundInfo


class OrphanOut(BaseModel):
    payment_id: int = Field(description="Pass this to POST /workshop/payments/{payment_id}/refund.")
    order_id: int
    order_code: str
    order_status: str
    gateway: PaymentGateway
    types: list[str]
    received_amount: int
    payment_status: PaymentStatus


class RefundListOut(BaseModel):
    refunds: list[RefundOut]
    orphans: list[OrphanOut] = Field(description="Money flagged needs_refund that has no refund request yet.")



# ---------------------------------------------------------------- ETA and its postponements (Phase 4d-2)
class EtaChange(BaseModel):
    old_eta: date | None
    new_eta: date
    reason: str | None
    changed_at: datetime = Field(validation_alias="created_at")
    actor_id: int | None = Field(default=None, description="Workshop view only; null = the system.")


class EtaOut(BaseModel):
    order_id: int
    eta: date | None = Field(description="Null until the deposit succeeds (the quotation carries its own ETA before that).")
    postponed_days: int = Field(description="BR-16: days the ETA was moved later in total (the database adds them up).")
    threshold_days: int
    can_cancel_full_refund: bool = Field(description="postponed_days > threshold_days: the customer may cancel with a 100 % refund.")
    history: list[EtaChange]
    suggested_eta: date | None = Field(default=None, description="Workshop view only: BR-15 estimate if confirmed now.")


class EtaSetIn(BaseModel):
    eta: date
    reason: Reason


PaymentOut.model_rebuild()
