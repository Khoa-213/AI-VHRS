"""2026-12-10: a photo's upload must not queue behind a restoration already running (it only wants a character count)."""
import threading
import time

import cv2
import numpy as np
import pytest

from app.services import char_estimate
from app.services.stroke_ai import recovery_v2 as R2


def _photo() -> bytes:
    img = np.full((900, 700, 3), 235, np.uint8)
    for k, y in enumerate((300, 420, 540)):
        cv2.putText(img, "Hello there" if k != 1 else "co cong mai sat", (60, y), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.6, (40, 30, 20), 3)
    return cv2.imencode(".png", img)[1].tobytes()


def test_the_upload_count_does_not_wait_for_a_running_recovery():
    R2._ONE_AT_A_TIME.acquire()                             # a restoration is running
    try:
        started = time.monotonic()
        assert char_estimate.from_photo(_photo()) is None   # the caller keeps its rough count
        assert time.monotonic() - started < 1.0
        with pytest.raises(R2.RecoveryBusy):
            R2.recover_page(_photo(), paper_size="A5", wait=False)
    finally:
        R2._ONE_AT_A_TIME.release()


def test_a_restoration_still_waits_its_turn_and_the_count_works_when_idle():
    assert char_estimate.from_photo(_photo()) is not None
    R2._ONE_AT_A_TIME.acquire()
    done = threading.Event()
    worker = threading.Thread(target=lambda: (R2.recover_page(_photo(), paper_size="A5"), done.set()))
    worker.start()
    time.sleep(0.3)
    assert not done.is_set()                                # queued behind the lock, as before
    R2._ONE_AT_A_TIME.release()
    worker.join(30)
    assert done.is_set()


def test_the_count_on_the_restoration_does_not_follow_the_paper_size():
    counts = []
    for sheet in ("A6", "A5", "A4"):
        page, _, g = R2.recover_page(_photo(), paper_size=sheet)
        counts.append(char_estimate.from_restored(page, g["mm_per_px"], g["size"]))
    assert min(counts) > 0 and max(counts) - min(counts) <= 1
    low, high, est = char_estimate.from_photo(_photo())
    assert low <= counts[1] <= high                         # and stays inside the range shown at the upload
