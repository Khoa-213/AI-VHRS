import cv2
import numpy as np
import pytest

from vhrs_strokes.picture import draw_word, jpeg

WIDE = [[[50.0, 100.0], [90.0, 100.0]], [[60.0, 95.0], [60.0, 105.0]]]     # 40 x 10 mm


def test_the_word_is_centred_with_black_above_and_below():
    img, _ = draw_word(WIDE)
    assert img.shape == (224, 224) and img.dtype == np.uint8
    assert (img[0] == 0).all() and (img[-1] == 0).all()          # outside the word's box
    assert img[112, 4] == 255 and img[112, 112] < 60             # paper at the border, ink on the line


def test_there_and_back_to_millimetres():
    _, at = draw_word(WIDE)
    p = np.array([[50.0, 100.0], [90.0, 95.0]])
    px = at.to_px(p)
    assert (px >= 0).all() and (px <= 224).all()
    np.testing.assert_allclose(at.to_mm(px), p, atol=1e-9)


def test_ink_lies_where_the_placement_says():
    for strokes in (WIDE, [[[10.0, 10.0], [10.0, 60.0]]], [[[0.0, 0.0], [7.0, 9.0]]]):
        img, at = draw_word(strokes)
        for s in strokes:
            x, y = np.round(at.to_px(np.mean(s, axis=0))).astype(int)
            assert img[y, x] < 60


def test_a_word_without_size_is_refused():
    with pytest.raises(ValueError):
        draw_word([[[5.0, 5.0], [5.0, 5.0]]])


def test_jpeg_has_three_channels():
    img, _ = draw_word(WIDE)
    assert cv2.imdecode(np.frombuffer(jpeg(img), np.uint8), cv2.IMREAD_UNCHANGED).shape == (224, 224, 3)
