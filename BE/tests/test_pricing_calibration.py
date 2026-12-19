"""Price calibration (owner, 2026-12-19): FR-29's u_type and K_cx read as machine time. Pure: no DB.

    u_type = R_hour x t_KTC / 3600          K_cx = T_job / (N x t_KTC)          N x u x K = T_job x R_hour
"""
from decimal import Decimal

import pytest

from app.models.order import OrderType
from app.services import pricing as p
from app.services.stroke_ai import engine, path_order, reference
from app.services.stroke_ai import text_to_stroke as tts
from app.services.stroke_ai import trajectory as tj

D = Decimal
T = reference.t_ktc_sec()


def _m(seconds: int) -> tj.Metrics:
    return tj.Metrics(total_stroke_mm=1000.0, pen_lift_count=100, travel_mm=500.0, estimated_writing_sec=seconds)


def _judge(seconds: int, chars: int = 100, **kw):
    base = dict(order_type=OrderType.OT3_TEMPLATE, pen_category="BALLPOINT", metrics=_m(seconds), chars=chars,
                has_canvas=False, similarity=None)
    return engine.judge_complexity(**{**base, **kw})


def test_the_standard_character_is_the_reference_page_through_the_product_engine():
    std = reference.standard()
    assert std["chars"] == p.count_text_chars(reference.REF_TEXT) == 204
    assert std["font_size_mm"] == tts.DEFAULT_FONT_SIZE_MM == 8.0 and std["font_uri"] == "hershey:futural"
    pages = tts.compose_text(reference.REF_TEXT, font_name="futural", paper_size="A4", font_size_mm=8.0, seed=0)
    path_order.optimise_pages(pages)
    m = tj.compute_metrics(pages, 40.0)
    assert (std["total_stroke_mm"], std["pen_lift_count"], std["travel_mm"]) == (m.total_stroke_mm, m.pen_lift_count, m.travel_mm)
    assert std["t_ktc_sec"] == round(tj.estimate_seconds(m.total_stroke_mm, m.travel_mm, m.pen_lift_count, 40.0) / 204, 4)
    # the same letter through the whole OT-3 engine at the default size is the standard: ratio 1.0, SIMPLE
    g = engine.generate_ot3(reference.REF_TEXT, None, font_uri="hershey:futural", font_size_mm=None, alignment=None,
                            paper_size="A4", seed=0, v_max_mm_s=40.0, pen_category="BALLPOINT", chars=204)
    assert g.complexity == "SIMPLE" and g.engine["complexity"]["ratio"] == 1.0 and g.engine["complexity_basis"] == "time-ratio"


def test_level_is_the_one_whose_k_is_nearest_to_the_time_ratio():
    per = T * 100                                            # seconds of 100 standard characters
    for ratio, level in ((0.5, "SIMPLE"), (1.0, "SIMPLE"), (1.12, "SIMPLE"), (1.18, "MEDIUM"), (1.3, "MEDIUM"),
                         (1.42, "MEDIUM"), (1.48, "COMPLEX"), (1.6, "COMPLEX"), (3.0, "COMPLEX")):
        got, rec = _judge(round(per * ratio))
        assert got == level and rec["by_ratio"] == level and abs(rec["ratio"] - ratio) < 0.01, ratio
        assert rec["basis"] == "time-ratio" and rec["t_ktc_sec"] == T and "floor" not in rec


def test_the_price_lists_own_k_values_move_the_level():
    sec = round(T * 100 * 1.9)
    assert _judge(sec)[0] == "COMPLEX"                                                        # FR-29's 1.0 / 1.3 / 1.6
    wide = {"SIMPLE": D("1.0"), "MEDIUM": D("2.0"), "COMPLEX": D("3.0")}
    level, rec = _judge(sec, k_levels=wide)
    assert level == "MEDIUM" and rec["k_levels"] == {"SIMPLE": 1.0, "MEDIUM": 2.0, "COMPLEX": 3.0}


def test_floors_of_fr29_wording_only_raise_the_level():
    easy = round(T * 100)                                                                     # ratio 1.0
    assert _judge(easy, has_canvas=True) == ("COMPLEX", {**_judge(easy)[1], "floor": "canvas"})
    for pen in ("FOUNTAIN", "BRUSH"):
        level, rec = _judge(easy, pen_category=pen)
        assert level == "COMPLEX" and rec["floor"] == "pen" and rec["by_ratio"] == "SIMPLE"
    kw = dict(order_type=OrderType.OT1_COPY_RESTORE, similarity_method="ink-iou-v1")
    assert _judge(easy, similarity=60.0, **kw)[0] == "COMPLEX"                                # v1: much correction
    level, rec = _judge(easy, similarity=80.0, **kw)
    assert level == "MEDIUM" and rec["floor"] == "similarity"
    assert _judge(easy, similarity=90.0, **kw)[0] == "SIMPLE"
    assert _judge(easy, similarity=10.0, order_type=OrderType.OT1_COPY_RESTORE, similarity_method="ink-f1-v2")[0] == "SIMPLE"
    level, rec = _judge(easy, order_type=OrderType.OT2_LEARNED_STYLE)                         # OT-2 is never SIMPLE
    assert level == "MEDIUM" and rec["floor"] == "learned-style" and rec["by_ratio"] == "SIMPLE"
    assert _judge(round(T * 100 * 2), order_type=OrderType.OT2_LEARNED_STYLE)[0] == "COMPLEX"
    hard = round(T * 100 * 2)                                                                 # a floor never lowers
    level, rec = _judge(hard, similarity=80.0, **kw)
    assert level == "COMPLEX" and "floor" not in rec


def test_without_a_character_count_the_ratio_is_not_invented():
    level, rec = _judge(500, chars=0)
    assert level == "MEDIUM" and rec["basis"] == "no-character-count" and "ratio" not in rec
    assert _judge(500, chars=0, pen_category="BRUSH")[0] == "COMPLEX"


def test_letter_size_reaches_the_level_through_the_time():
    def level(size):
        g = engine.generate_ot3(reference.REF_TEXT, None, font_uri="hershey:futural", font_size_mm=size, alignment=None,
                                paper_size="A4", seed=0, v_max_mm_s=40.0, pen_category="BALLPOINT", chars=204)
        return g.complexity, g.engine["complexity"]["ratio"]
    assert level(5)[0] == "SIMPLE" and level(5)[1] < 1.0      # smaller than the standard: quicker, never below SIMPLE
    assert level(12) == ("MEDIUM", 1.3)
    assert level(16)[0] == "COMPLEX"


def test_u_from_the_hourly_rate_and_back():
    t = D(str(T))
    assert p.u_from_hourly_rate(D(360000), D("5")) == D(500)                                  # 360,000 / 3600 x 5 s
    assert p.u_from_hourly_rate(D(0), t) == D(0)
    u = p.u_from_hourly_rate(D(200000), t)
    assert abs(p.hourly_rate_of_u(u, t) - D(200000)) <= D(400)                                # u is rounded to 1 d
    for bad in ((D(-1), t), (D(1), D(0))):
        with pytest.raises(ValueError):
            p.u_from_hourly_rate(*bad)
    with pytest.raises(ValueError):
        p.hourly_rate_of_u(D(300), D(0))


def test_fr29_formula_equals_machine_time_times_rate_when_k_is_the_ratio():
    """N x u x K_cx = T_job x R_hour: with u from the rate and K_cx equal to the measured ratio, FR-29's writing fee IS
    machine time x machine rate (above W_min). The three levels only round K_cx."""
    rate, chars, seconds = D(200000), 320, 2600
    t = D(str(T))
    u_exact = rate * t / D(3600)
    k_exact = D(seconds) / (D(chars) * t)
    params = p.PricingParams(u_per_char=u_exact, w_min=D(0), setup_fee=D(0), k_by_complexity={"X": k_exact},
                             discount_tiers=(), p_min_pct=D(50))
    fee = p.compute_price(params, chars=chars, quantity=1, complexity="X").writing_fee
    assert fee == p.round_money(D(seconds) * rate / D(3600))
