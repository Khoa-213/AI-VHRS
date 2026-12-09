"""OT-1 R5 (trial): train the small ink network on the tiles of `r5_synth.py` and export it to ONNX for `cv2.dnn`.

    python scripts/r5_train.py DATA_DIR VAL_DIR OUT_DIR [EPOCHS [START.pt]]

Needs PyTorch and `onnx` (training machine only; the backend runs the exported file with OpenCV). Plain CNN on purpose:
Conv, BatchNorm, ReLU, MaxPool, bilinear Resize, Concat, so OpenCV reads it. Input BGR / 255, output ink probability.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

GROUPS = ("clean", "blurry", "kraft", "colour", "mixed")
CROP = 256                                  # training crop of the 320 px tiles
LR = float(__import__("os").environ.get("R5_LR", "2e-3"))
SIZE = 512                                  # the exported network's tile


def block(i: int, o: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True),
                         nn.Conv2d(o, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True))


class InkNet(nn.Module):
    def __init__(self, c: int = 24):
        super().__init__()
        self.e1, self.e2, self.e3, self.e4 = block(3, c), block(c, 2 * c), block(2 * c, 4 * c), block(4 * c, 6 * c)
        self.d3, self.d2, self.d1 = block(10 * c, 4 * c), block(6 * c, 2 * c), block(3 * c, c)
        self.out = nn.Conv2d(c, 1, 1)
        self.up = nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False)

    def forward(self, x):
        a = self.e1(x)
        b = self.e2(F.max_pool2d(a, 2))
        c = self.e3(F.max_pool2d(b, 2))
        d = self.e4(F.max_pool2d(c, 2))
        c = self.d3(torch.cat([self.up(d), c], 1))
        b = self.d2(torch.cat([self.up(c), b], 1))
        a = self.d1(torch.cat([self.up(b), a], 1))
        return self.out(a)


class Export(nn.Module):
    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, x):
        return torch.sigmoid(self.net(x))


def load(folder: Path):
    z = [np.load(f) for f in sorted(folder.glob("tiles_*.npz"))]
    return (np.concatenate([a["img"] for a in z]), np.concatenate([a["gt"] for a in z]),
            np.concatenate([a["w"] for a in z]), np.concatenate([a["group"] for a in z]))


def loss_fn(logit, y, w):
    bce = (F.binary_cross_entropy_with_logits(logit, y, reduction="none") * w).sum() / w.sum()
    p = torch.sigmoid(logit)
    dice = 1 - (2 * (p * y * w).sum() + 1) / ((p * w).sum() + (y * w).sum() + 1)
    return bce + dice


def main() -> None:
    data, val, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    epochs = int(sys.argv[4]) if len(sys.argv) > 4 else 12
    out.mkdir(parents=True, exist_ok=True)
    dev = torch.device("mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu")
    X, Y, W, _ = load(data)
    VX, VY, VW, VG = load(val)
    print("train", X.shape, "val", VX.shape, "device", dev, flush=True)
    net = InkNet().to(dev)
    print("params", sum(p.numel() for p in net.parameters()), flush=True)
    if len(sys.argv) > 5:                                           # go on from an earlier model
        net.load_state_dict(torch.load(sys.argv[5], map_location=dev))
    bs = 32
    steps = len(X) // bs
    opt = torch.optim.AdamW(net.parameters(), LR, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, LR, total_steps=epochs * steps, pct_start=0.1)
    rng = np.random.default_rng(0)
    for ep in range(epochs):
        net.train()
        order, t0, tot = rng.permutation(len(X)), time.time(), 0.0
        for s in range(steps):
            idx = np.sort(order[s * bs:(s + 1) * bs])
            x = torch.from_numpy(X[idx]).to(dev).permute(0, 3, 1, 2).contiguous().float() / 255
            y = (torch.from_numpy(Y[idx]).to(dev).float() / 255).unsqueeze(1)
            w = torch.from_numpy(W[idx]).to(dev).float().unsqueeze(1)
            cy, cx = int(rng.integers(0, x.shape[2] - CROP + 1)), int(rng.integers(0, x.shape[3] - CROP + 1))
            x, y, w = (t[:, :, cy:cy + CROP, cx:cx + CROP].contiguous() for t in (x, y, w))
            if rng.random() < 0.5:                                   # mirror
                x, y, w = x.flip(3).contiguous(), y.flip(3).contiguous(), w.flip(3).contiguous()
            gain = torch.from_numpy(rng.uniform(0.75, 1.15, (len(idx), 3, 1, 1)).astype(np.float32)).to(dev)
            x = (x * gain + float(rng.uniform(-0.06, 0.06))).clamp(0, 1)     # white balance and exposure
            loss = loss_fn(net(x), y, w)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
            tot += loss.item()
        net.eval()
        tp = np.zeros(5), np.zeros(5), np.zeros(5)
        with torch.no_grad():
            for i in range(0, len(VX), 50):
                x = torch.from_numpy(VX[i:i + 50]).to(dev).permute(0, 3, 1, 2).contiguous().float() / 255
                p = (torch.sigmoid(net(x))[:, 0] > 0.5).cpu().numpy()
                g = VY[i:i + 50] > 127
                for k in range(len(p)):
                    grp = VG[i + k]
                    tp[0][grp] += (p[k] & g[k]).sum(); tp[1][grp] += (p[k] & ~g[k]).sum(); tp[2][grp] += (~p[k] & g[k]).sum()
        f1 = 2 * tp[0] / np.maximum(2 * tp[0] + tp[1] + tp[2], 1)
        print(f"epoch {ep + 1}/{epochs} loss {tot / steps:.4f} {time.time() - t0:.0f}s  pixel F1 " +
              " ".join(f"{g} {v * 100:.1f}" for g, v in zip(GROUPS, f1)), flush=True)
        torch.save(net.state_dict(), out / "inknet.pt")
    net = net.cpu().eval()
    torch.onnx.export(Export(net), torch.zeros(1, 3, SIZE, SIZE), str(out / "inknet.onnx"), opset_version=12,
                      input_names=["image"], output_names=["ink"], dynamo=False)
    print("exported", out / "inknet.onnx", flush=True)


if __name__ == "__main__":
    main()
