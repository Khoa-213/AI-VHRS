from test_match import HAND, MARKS
from test_sketch import moved
from vhrs_strokes import pieces
from vhrs_strokes.match import KEPT, match_word
from vhrs_strokes.picture import scale_of


def test_a_short_word_is_left_alone():
    assert pieces.cut(HAND, MARKS) == [list(range(len(HAND)))]


def test_the_cuts_go_through_the_widest_gaps_and_accents_stay_with_their_letters():
    words = [moved(s, dx, 0) for dx in (0, 21, 42) for s in HAND]
    assert pieces.cut(words, MARKS * 3) == [list(range(k, k + len(HAND))) for k in (0, 6, 12)]


def test_a_line_without_gaps_is_cut_all_the_same():
    stems = [[[2.0 * k, 0], [2.0 * k + 3, 5]] for k in range(30)]
    got = pieces.cut(stems, [False] * 30)
    assert len(got) > 3 and [i for p in got for i in p] == list(range(30))
    assert all(max(stems[i][1][0] for i in p) - min(stems[i][0][0] for i in p) <= 2.5 * 5 for p in got)


def test_one_long_stroke_stays_whole():
    flourish = [[0, 5], [60, 5]]
    got = pieces.cut([flourish, [[70, 0], [70, 5]], [[75, 0], [75, 5]]], [False] * 3)
    assert got[0] == [0] and sorted(i for p in got for i in p) == [0, 1, 2]
    assert pieces.cut([flourish], [False]) == [[0]]


def test_the_size_of_the_writing_does_not_grow_with_the_line():
    line = [moved(s, 19 * n, 0) for n in range(6) for s in HAND]
    assert abs(scale_of(line) - 1.5 * 9) < 0.01 and scale_of(HAND) < 16
    assert scale_of([[[0, 0], [0, 10]]]) == 5 and scale_of([[[0, 0], [0, 10]], [[-4, 4], [4, 4]]]) == 10


def test_other_letters_on_a_long_line_do_not_pass():
    """2026-12-23, on the GPU machine: all 17 "words" of a page passed although InkSight wrote other letters."""
    shapes = {"i": [[0, 0], [0, 4]], "u": [[-1, 0], [-1, 4], [1, 4], [1, 0]]}

    def written(text):
        return [moved(shapes[c], 3 * k, 0) for k, c in enumerate(text)]
    assert match_word(written("iu" * 18), written("iu" * 18)).status != KEPT
    assert match_word(written("iu" * 18), written("ui" * 18)).status == KEPT


def test_ink_the_word_does_not_have_is_other_writing():
    extra = [moved(s, 0, 9) for s in HAND[:3]]
    assert match_word(HAND, HAND + extra, MARKS).reason in ("OTHER_INK", "DRAWN_TWICE")
    assert match_word(HAND, HAND + HAND, MARKS).reason == "DRAWN_TWICE"
