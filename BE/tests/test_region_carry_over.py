"""A restoration the Staff drew on keeps which strokes come from the customer's ink (`regions.carry_over`). No database."""
from types import SimpleNamespace

from app.services import sketch_geometry as geo
from app.services.stroke_ai import regions as rg
from app.services.stroke_ai.trajectory import Page, Stroke


def _line(x: float, y: float) -> Stroke:
    return Stroke([(x, y), (x + 5, y)], "manual")


def _base():
    """One page, two traced words: strokes 0-1 and stroke 2."""
    page = Page("A5", [_line(10, 10), _line(16, 10), _line(40, 10)])
    drafts = [rg.RegionDraft(1, 1, 0, 2, (10, 10, 21, 10), "ORIGINAL", 0.9),
              rg.RegionDraft(1, 2, 2, 3, (40, 10, 45, 10), "ORIGINAL", 0.8)]
    rows = [SimpleNamespace(page_no=1, region_no=d.region_no, source="AUTO", edited_by=None, note=None, metrics=None)
            for d in drafts]
    return geo.from_generated([page], {"name": "t"}, drafts), page.strokes, rows


def _summary(out):
    return [(r.region_no, r.stroke_start, r.stroke_end, r.label, r.source) for r in out]


def test_drawn_strokes_are_marked_redrawn_and_traced_words_stay():
    doc, strokes, rows = _base()
    saved = Page("A5", strokes + [_line(10, 30), _line(16, 30), _line(100, 100)])
    out = rg.carry_over(doc, [saved], rows, actor_id=7)
    assert _summary(out) == [(1, 0, 2, "ORIGINAL", "AUTO"), (2, 2, 3, "ORIGINAL", "AUTO"),
                             (3, 3, 5, "RESTORED", "STAFF"), (4, 5, 6, "RESTORED", "STAFF")]    # near ones joined
    assert out[2].edited_by == 7 and out[2].confidence is None


def test_a_word_that_lost_a_stroke_is_no_longer_original():
    doc, strokes, rows = _base()
    out = rg.carry_over(doc, [Page("A5", strokes[1:])], rows, actor_id=7)
    assert _summary(out) == [(1, 0, 1, "RESTORED", "STAFF"), (2, 1, 2, "ORIGINAL", "AUTO")]


def test_a_new_page_is_all_redrawn():
    doc, strokes, rows = _base()
    out = rg.carry_over(doc, [Page("A5", strokes), Page("A5", [_line(10, 10.5)])], rows, actor_id=7)
    assert [(r.page_no, r.region_no, r.label) for r in out][-1] == (2, 1, "RESTORED")


def test_a_sketch_with_nothing_left_from_the_photo_gets_no_regions():
    doc, _, rows = _base()
    assert rg.carry_over(doc, [Page("A5", [_line(10, 30)])], rows, actor_id=7) is None
