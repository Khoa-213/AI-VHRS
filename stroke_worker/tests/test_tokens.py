from vhrs_strokes.tokens import decode


def ink(*tokens: int) -> str:
    return "".join(f"<ink_token_{t}>" for t in tokens)


def test_two_strokes_in_the_order_written():
    assert decode("xin " + ink(450, 10, 225 + 20, 30, 225 + 40, 450, 0, 225, 224, 449)) == [
        [(10, 20), (30, 40)], [(0, 0), (224, 224)]]


def test_nothing_drawn():
    assert decode("") == [] and decode("only text") == [] and decode(ink(450)) == []


def test_empty_strokes_are_skipped():
    assert decode(ink(450, 450, 450, 5, 230, 450)) == [[(5, 5)]]


def test_an_odd_token_does_not_shift_the_next_stroke():
    assert decode(ink(450, 10, 235, 77, 450, 20, 245)) == [[(10, 10)], [(20, 20)]]
    assert decode(ink(450, 10, 235, 77)) == [[(10, 10)]]


def test_points_outside_the_picture_are_dropped():
    # x = 300 is outside; y token 100 gives y = -125; 451 is no valid y
    assert decode(ink(450, 300, 235, 10, 100, 10, 451, 12, 237)) == [[(12, 12)]]


def test_points_before_the_first_start_are_kept():
    assert decode(ink(10, 235, 450, 20, 245)) == [[(10, 10)], [(20, 20)]]
