"""ORM mapping for the material catalog and pricing (existing tables; schema owned by SQL migrations)."""
import enum
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, FetchedValue, ForeignKey, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import ENUM, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core import media
from app.db.session import Base


class PaperSize(str, enum.Enum):
    A6 = "A6"
    A5 = "A5"
    A4 = "A4"
    # 0041 (owner 2026-11-30): the common small sizes and a few special ones; nominal sizes in stroke_ai/trajectory.CLASS_MM
    A7 = "A7"
    A8 = "A8"
    B5 = "B5"
    B6 = "B6"
    DL = "DL"
    SQ150 = "SQ150"


class PaperOrientation(str, enum.Enum):
    """0041: how the sheet lies while it is written on."""
    PORTRAIT = "PORTRAIT"
    LANDSCAPE = "LANDSCAPE"


class TemplateKind(str, enum.Enum):
    TYPOGRAPHY = "TYPOGRAPHY"
    CALLIGRAPHY = "CALLIGRAPHY"
    SINGLE_LINE_FONT = "SINGLE_LINE_FONT"


class PaperType(Base):
    __tablename__ = "paper_types"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    gsm: Mapped[int] = mapped_column(SmallInteger)
    surface: Mapped[str] = mapped_column(ENUM("PLAIN", "ART", "GLOSSY", "COATED", "CARD", "OTHER",
                                              name="paper_surface", create_type=False))
    size: Mapped[PaperSize] = mapped_column(Enum(PaperSize, name="paper_size", create_type=False))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    stock_qty: Mapped[int] = mapped_column(Integer, default=0)
    min_qty: Mapped[int] = mapped_column(Integer, default=10, server_default="10")     # 0033: Manager minimum level
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    specs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")     # U6
    image_path: Mapped[str | None] = mapped_column(Text)        # 0030: the workshop's photo, path in the public media bucket
    image_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    face_path: Mapped[str | None] = mapped_column(Text)         # 0039: flat picture of one sheet, drawn under the sketch
    face_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 0040: the real sheet when it is not a whole A4 / A5 / A6 (a letter, a card); `size` is then the standard size that
    # holds it (price, stock, parcel). Both NULL = the sheet is `size` itself.
    sheet_width_mm: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    sheet_height_mm: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    # 0041 (owner 2026-11-30): `size` is the class the Manager files the paper under (A4 ... A8, B5, B6, DL, SQ150) and this
    # is how the sheet lies while written on; the measured size above is given that way round (width across).
    orientation: Mapped[PaperOrientation] = mapped_column(Enum(PaperOrientation, name="paper_orientation", create_type=False),
                                                          default=PaperOrientation.PORTRAIT, server_default="PORTRAIT")

    @property
    def sheet(self) -> str:
        """The sheet the robot writes on: "A4" / "A5" / "A6" or "WxH" (stroke_ai.trajectory.sheet_key): the measured size,
        else the class's nominal size lying as chosen (an upright A4 / A5 / A6 keeps its name, as before 0041)."""
        from app.services.stroke_ai.trajectory import nominal_mm, sheet_key
        if self.sheet_width_mm is not None and self.sheet_height_mm is not None:
            return sheet_key(float(self.sheet_width_mm), float(self.sheet_height_mm))
        orient = getattr(self.orientation, "value", self.orientation) or "PORTRAIT"
        return sheet_key(*nominal_mm(self.size, orient))

    @property
    def sheet_measured(self) -> bool:
        return self.sheet_width_mm is not None and self.sheet_height_mm is not None

    @property
    def sheet_mm(self) -> list[float]:
        """[width, height] of `sheet` in mm."""
        from app.services.stroke_ai.trajectory import sheet_mm
        return list(sheet_mm(self.sheet))

    @property
    def image_url(self) -> str | None:
        return media.public_url(self.image_path)

    @property
    def face_url(self) -> str | None:
        return media.public_url(self.face_path)

    @property
    def tone_hex(self) -> str | None:
        """The sheet's colour (`specs.tone_hex`), for the web app to show a swatch; the sketch is drawn with it."""
        item = (self.specs or {}).get("tone_hex")
        return item.get("value") if isinstance(item, dict) else None

    @property
    def writing(self) -> dict[str, Any] | None:
        from app.services import paper_look
        return paper_look.writing(self)


class PenType(Base):
    __tablename__ = "pen_types"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(ENUM("BALLPOINT", "GEL", "FINELINER", "FOUNTAIN", "BRUSH", "MARKER",
                                               name="pen_category", create_type=False))
    stroke_width_mm: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    f_target_n: Mapped[Decimal] = mapped_column(Numeric(4, 2))     # force profile (BR-20), used by the robot phase
    f_min_n: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    f_max_n: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    f_hard_n: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    v_max_mm_s: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    surcharge: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    stock_qty: Mapped[int] = mapped_column(Integer, default=0)
    min_qty: Mapped[int] = mapped_column(Integer, default=1, server_default="1")       # 0033
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    specs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")     # U6
    image_path: Mapped[str | None] = mapped_column(Text)        # 0030: the workshop's photo, path in the public media bucket
    image_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def image_url(self) -> str | None:
        return media.public_url(self.image_path)


class InkColor(Base):
    __tablename__ = "ink_colors"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pen_type_id: Mapped[int] = mapped_column(ForeignKey("pen_types.id"))
    name: Mapped[str] = mapped_column(String(60))
    hex_code: Mapped[str | None] = mapped_column(String(7))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    stock_qty: Mapped[int] = mapped_column(Integer, default=0)
    min_qty: Mapped[int] = mapped_column(Integer, default=1, server_default="1")       # 0033 (unit: pens of this colour)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    specs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")     # U6
    image_path: Mapped[str | None] = mapped_column(Text)        # 0030: the workshop's photo, path in the public media bucket
    image_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def image_url(self) -> str | None:
        return media.public_url(self.image_path)


class MaterialProfile(Base):
    """U6: what a paper + pen + ink combination really does on a test sheet (migration 0019)."""
    __tablename__ = "material_profiles"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    paper_type_id: Mapped[int] = mapped_column(ForeignKey("paper_types.id"))
    pen_type_id: Mapped[int] = mapped_column(ForeignKey("pen_types.id"))
    ink_color_id: Mapped[int] = mapped_column(ForeignKey("ink_colors.id"))
    robot_id: Mapped[int | None] = mapped_column(ForeignKey("robots.id"))
    line_width_mm: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    darkness: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    bleed_mm: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    v_max_mm_s: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    status: Mapped[str] = mapped_column(String(12), default="UNCALIBRATED")
    method: Mapped[str | None] = mapped_column(Text)
    evidence_uri: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    measured_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class PaperPenCompat(Base):
    __tablename__ = "paper_pen_compats"
    paper_type_id: Mapped[int] = mapped_column(ForeignKey("paper_types.id"), primary_key=True)
    pen_type_id: Mapped[int] = mapped_column(ForeignKey("pen_types.id"), primary_key=True)
    is_compatible: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(String(255))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))


class Template(Base):
    __tablename__ = "templates"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[TemplateKind] = mapped_column(Enum(TemplateKind, name="template_kind", create_type=False))
    font_uri: Mapped[str] = mapped_column(Text)          # "hershey:<font>" for single-line fonts
    preview_url: Mapped[str | None] = mapped_column(Text)   # stored preview: path in the public media bucket (or a full URL)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))

    @property
    def preview_image_url(self) -> str:
        """What the web app shows for this template: its stored preview or, without one, the sample this API draws."""
        if self.preview_url and self.preview_url.startswith(("http://", "https://")):
            return self.preview_url
        return media.public_url(self.preview_url) or media.api_url(f"/catalog/templates/{self.id}/preview")


class PricingConfig(Base):
    __tablename__ = "pricing_configs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean)
    u_ot1: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    u_ot2: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    u_ot3: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    w_min: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    s_ot1: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    s_ot2: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    s_ot3: Mapped[Decimal] = mapped_column(Numeric(14, 0))
    k_simple: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    k_medium: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    k_complex: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    discount_tiers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    p_min_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    adjust_threshold_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))   # BR-09
    canvas_mm_per_char: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=FetchedValue())


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
