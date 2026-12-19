"""The standard character (KTC) of the price model: what "one character" of FR-29 costs the machine.

FR-29 prices the writing as  max(W_min, N x u_type) x K_cx. The two parameters get a measurable meaning here:

    t_KTC  = machine seconds for ONE character of the reference page below (the writing-time model of trajectory.py,
             fitted to the real FR3 runs), so
    u_type = R_hour x t_KTC / 3600      the machine cost of one standard character (pricing.u_from_hourly_rate)
    K_cx   = T_job / (N x t_KTC)        how many times longer this order takes than N standard characters

and N x u_type x K_cx = T_job x R_hour: the writing fee is machine time x machine rate. FR-29 keeps three K_cx levels, so
`engine.judge_complexity` takes the level whose K is nearest to the measured ratio.

The reference page is a CHOICE, not a measurement (owner approved the approach 2026-12-19): the letter height an order gets
when the customer names none (text_to_stroke.DEFAULT_FONT_SIZE_MM, 8 mm), the catalogue's first template (TPL-001,
hershey:futural), A4, the Vietnamese letter the writing-flow benchmark already uses (scripts/simulate_robot_writing.py).
8 mm and not the 5 mm of the first proposal: an order at the default size then has ratio 1.0 = SIMPLE, the level FR-10
assumes for the instant estimate, and "medium-sized letters" is how FR-29 words SIMPLE. Changing any of them changes
t_KTC, so u_type must be derived again.
"""
from functools import lru_cache

from app.services.pricing import count_text_chars
from app.services.stroke_ai import path_order, text_to_stroke
from app.services.stroke_ai import trajectory as tj

REF_FONT_URI = "hershey:futural"
REF_FONT_SIZE_MM = text_to_stroke.DEFAULT_FONT_SIZE_MM
REF_PAPER_SIZE = "A4"
REF_PEN_V_MAX_MM_S = 40.0             # BALL07 (SRS 3.6.2); above the robot's measured writing speed, so it does not bind
REF_TEXT = ("Gửi con gái yêu của mẹ,\nHôm nay trời Hà Nội đã sang thu, lá vàng rơi đầy trên con đường quen thuộc. "
            "Mẹ nhớ những buổi chiều hai mẹ con cùng đi dạo, con cười và kể cho mẹ nghe đủ chuyện ở trường. "
            "Mong con luôn mạnh khoẻ, học giỏi và vui vẻ. Thương con thật nhiều.")


@lru_cache(maxsize=1)
def standard() -> dict:
    """The reference page as numbers: characters, stroke length, pen lifts, travel, machine seconds, seconds per character."""
    pages = text_to_stroke.compose_text(REF_TEXT, font_name=text_to_stroke.font_name_from_uri(REF_FONT_URI),
                                        paper_size=REF_PAPER_SIZE, font_size_mm=REF_FONT_SIZE_MM, seed=0)
    path_order.optimise_pages(pages)                       # the same step every generated sketch goes through
    m = tj.compute_metrics(pages, REF_PEN_V_MAX_MM_S)
    chars = count_text_chars(REF_TEXT)
    seconds = tj.estimate_seconds(m.total_stroke_mm, m.travel_mm, m.pen_lift_count, REF_PEN_V_MAX_MM_S)
    return {"font_uri": REF_FONT_URI, "font_size_mm": REF_FONT_SIZE_MM, "paper_size": REF_PAPER_SIZE, "chars": chars,
            "total_stroke_mm": m.total_stroke_mm, "pen_lift_count": m.pen_lift_count, "travel_mm": m.travel_mm,
            "seconds": round(seconds, 2), "t_ktc_sec": round(seconds / chars, 4),
            "stroke_mm_per_char": round(m.total_stroke_mm / chars, 2), "lifts_per_char": round(m.pen_lift_count / chars, 3)}


def t_ktc_sec() -> float:
    return standard()["t_ktc_sec"]
