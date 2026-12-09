"""Swin2SR x2 as a tiny HTTP service for the workshop's own AI machine (trial, 2026-12-09).

Runs on the machine that already hosts the OT-1 advisor, NOT in the backend: the backend stays free of torch.

    pip install torch transformers pillow numpy
    python sr_server.py                 # listens on 0.0.0.0:8188, downloads the model on the first run

    GET  /health            -> {"ok": true, "device": "cuda" | "cpu", "model": "..."}
    POST /upscale  (body: the image file, any format Pillow reads) -> PNG, twice as wide and high

The picture is processed in overlapping tiles so memory stays bounded.
"""
from __future__ import annotations

import io
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch
from PIL import Image
from transformers import Swin2SRForImageSuperResolution

MODEL_ID = "caidas/swin2SR-classical-sr-x2-64"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8188
TILE, OVERLAP, WINDOW = 256, 16, 8
MAX_BYTES = 30 * 1024 * 1024

device = "cuda" if torch.cuda.is_available() else "cpu"
print(f"loading {MODEL_ID} on {device} ...", flush=True)
model = Swin2SRForImageSuperResolution.from_pretrained(MODEL_ID).eval().to(device)
print("ready", flush=True)


def _tile(rgb: np.ndarray) -> np.ndarray:
    """One tile (H, W, 3 uint8) -> (2H, 2W, 3 float32 0..255). Padded to a multiple of the model's window."""
    h, w = rgb.shape[:2]
    ph, pw = (-h) % WINDOW, (-w) % WINDOW
    padded = np.pad(rgb, ((0, ph), (0, pw), (0, 0)), mode="reflect")
    x = torch.from_numpy(padded).permute(2, 0, 1).float().div(255).unsqueeze(0).to(device)
    with torch.no_grad():
        y = model(pixel_values=x).reconstruction[0].clamp(0, 1)
    return y.permute(1, 2, 0).cpu().numpy()[: 2 * h, : 2 * w] * 255.0


def upscale(rgb: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[:2]
    acc = np.zeros((2 * h, 2 * w, 3), np.float32)
    weight = np.zeros((2 * h, 2 * w, 1), np.float32)
    step = TILE - OVERLAP
    for y in range(0, h, step):
        for x in range(0, w, step):
            y2, x2 = min(y + TILE, h), min(x + TILE, w)
            y1, x1 = max(0, y2 - TILE), max(0, x2 - TILE)
            acc[2 * y1: 2 * y2, 2 * x1: 2 * x2] += _tile(rgb[y1:y2, x1:x2])
            weight[2 * y1: 2 * y2, 2 * x1: 2 * x2] += 1.0
    return np.clip(acc / np.maximum(weight, 1.0), 0, 255).astype(np.uint8)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, json.dumps({"ok": True, "device": device, "model": MODEL_ID}).encode(), "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/upscale":
            return self._send(404, b"not found", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= MAX_BYTES:
            return self._send(413, b"image missing or too large", "text/plain")
        try:
            rgb = np.asarray(Image.open(io.BytesIO(self.rfile.read(n))).convert("RGB"))
            t = time.time()
            out = upscale(rgb)
            buf = io.BytesIO()
            Image.fromarray(out).save(buf, "PNG")
            print(f"{rgb.shape[1]}x{rgb.shape[0]} -> {out.shape[1]}x{out.shape[0]} in {time.time() - t:.1f} s", flush=True)
            self._send(200, buf.getvalue(), "image/png")
        except Exception as e:  # the caller goes on without the enlargement
            print("failed:", repr(e), flush=True)
            self._send(500, repr(e).encode(), "text/plain")

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    print(f"listening on 0.0.0.0:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
