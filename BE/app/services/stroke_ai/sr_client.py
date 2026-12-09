"""OT-1: a super-resolution model on the workshop's own machine enlarges a small photo before recovery (2026-12-09).

Recovery already runs small writing a second time on the photo enlarged 2x (`recovery_v2.UPSCALE_MAX`); bicubic by
default. With `OT1_SR_URL` set, that enlarged copy comes from the model instead (`scripts/sr_server.py`: Swin2SR x2 behind
`POST /upscale`, body = the image, answer = PNG): on the owner's 870 px letter the ink left without a stroke went
2.7 % -> 2.1 %, at ~20 s a photo on a GPU. The model only makes the picture recovery reads; every stroke is still traced
from pixels, and when it does not answer, answers late or with a picture of another size, bicubic is used as before.

The photo is sent to that address: it must be a machine of the workshop, like the advisor's (`vlm_advisor.py`)."""
from __future__ import annotations

import logging
import urllib.request

import cv2
import numpy as np

log = logging.getLogger(__name__)

MAX_ANSWER_BYTES = 60_000_000


def enabled() -> bool:
    from app.core.config import get_settings
    return bool((get_settings().ot1_sr_url or "").strip())


def enlarge(bgr: np.ndarray, factor: float = 2.0) -> np.ndarray | None:
    """`bgr` enlarged `factor` times by the configured model, or None (not configured, no answer, wrong size)."""
    from app.core.config import get_settings
    settings = get_settings()
    url = (settings.ot1_sr_url or "").strip()
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    try:
        ok, png = cv2.imencode(".png", bgr)
        if not ok:
            return None
        req = urllib.request.Request(url, data=png.tobytes(), headers={"Content-Type": "image/png"})
        with urllib.request.urlopen(req, timeout=settings.ot1_sr_timeout_seconds) as resp:   # noqa: S310 (scheme checked)
            body = resp.read(MAX_ANSWER_BYTES + 1)
        if len(body) > MAX_ANSWER_BYTES:
            return None
        big = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
        h, w = bgr.shape[:2]
        if big is None or big.shape[:2] != (int(round(h * factor)), int(round(w * factor))):
            log.warning("OT-1 super-resolution answered with another size")
            return None
        return big
    except Exception as exc:                                # not running, timeout: bicubic instead
        log.warning("OT-1 super-resolution gave no picture: %s", type(exc).__name__)
        return None
