"""python -m vhrs_strokes download | check | offline | bench | run"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from vhrs_strokes import cards, config, speed, weights
from vhrs_strokes.thresholds import BATCH

ROOT = Path(__file__).resolve().parents[1]


def _model(folder: Path | None, batch: int):
    began = time.perf_counter()
    several, how = cards.found(), speed.load()
    if several and (len(several) > 1 or how.per_card > 1):
        model = cards.Cards(several, folder, batch, per_card=how.per_card, xla=how.xla)
    else:
        from vhrs_strokes.model import InkSight
        model = InkSight(folder, batch, how.xla)
        model.warm_up()
    print(f"InkSight {weights.REVISION[:12]} ready in {time.perf_counter() - began:.0f} s on {cards.names(model.gpus) or 'CPU'}, "
          f"{model.batch} pictures per call, {how}")
    return model


def offline(args) -> int:
    import cv2

    from vhrs_strokes import numbered, redraw
    from vhrs_strokes.sketch import apply_order, order_sketch
    document = json.loads(args.document.read_text("utf-8"))
    trajectory = json.loads(args.trajectory.read_text("utf-8")) if args.trajectory else None
    model = _model(args.model_dir, args.batch)
    ink: dict[tuple[int, str], list] = {}
    result = order_sketch(document, model.derender, trajectory,
                          seen=lambda page, word, strokes: ink.__setitem__((page, word), strokes))
    result["model"], result["model_revision"] = weights.MODEL, weights.REVISION
    after = apply_order(document, result)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ink.json").write_text(json.dumps(redraw.of_sketch(document, ink)), "utf-8")
    (args.out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    for n, (old, new) in enumerate(zip(document["pages"], after["pages"]), start=1):
        no = old.get("no", n)
        guide = {"strokes": [{"word": w, "points": [list(p) for p in s]} for (page, w), strokes in ink.items() if page == no
                             for s in strokes]}
        for name, page in (("before", old), ("after", new), ("inksight", guide)):
            cv2.imwrite(str(args.out / f"page{no}_{name}.png"), numbered.draw(page))
    print(json.dumps(result["stats"], ensure_ascii=False))
    print(f"written to {args.out}")
    return 0


def bench(args) -> int:
    return speed.bench(json.loads(args.document.read_text("utf-8")), args.model_dir, args.out)


def run(args) -> int:
    from vhrs_strokes.link import KeyRefused, Link
    cfg = config.load(args.config)                    # before the model: a missing setting shows at once
    model = _model(args.model_dir, args.batch)
    if not model.gpus and not args.allow_cpu:
        print("No GPU found, so this computer does not take jobs. Use `offline` here, or --allow-cpu if this is meant.",
              file=sys.stderr)
        return 2
    print(f"taking jobs from {cfg.backend_url} as {cfg.name}")
    link = Link(cfg, speed.Remembered(model.derender), device=cards.names(model.gpus) or "CPU")
    try:
        link.run_forever()
    except KeyRefused as exc:
        print(f"{exc}: check {config.KEY_VARIABLE} on both sides.", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("stopped")
    return 0


def main(argv: list[str] | None = None) -> int:
    top = argparse.ArgumentParser(prog="vhrs_strokes")
    top.add_argument("--model-dir", type=Path, default=None, help="default: ~/.cache/vhrs-stroke-worker/<revision>")
    top.add_argument("--batch", type=int, choices=(1, 2, 4, 8, 16, 32), default=BATCH, help="pictures per call of the model")
    sub = top.add_subparsers(dest="command", required=True)
    sub.add_parser("download", help="fetch the pinned InkSight files")
    sub.add_parser("check", help="load the model and try the sample picture")
    o = sub.add_parser("offline", help="one sketch from files; talks to no server")
    o.add_argument("--document", type=Path, required=True, help="document.json (vhrs-sketch/2)")
    o.add_argument("--trajectory", type=Path, help="trajectory.json of the same version")
    o.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("bench", help="try the ways to run the model and keep the fastest one that draws exactly the same")
    b.add_argument("--document", type=Path, required=True, help="document.json of a real sketch, about 20 words")
    b.add_argument("--out", type=Path, default=ROOT / "bench.txt", help="where the times are written")
    r = sub.add_parser("run", help="take jobs from the backend (the GPU machine only)")
    r.add_argument("--config", type=Path, default=ROOT / "worker.json")
    r.add_argument("--allow-cpu", action="store_true")
    args = top.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        if args.command == "download":
            print(weights.download(args.model_dir or weights.default_dir()))
            return 0
        if args.command == "check":
            _model(args.model_dir, args.batch)
            return 0
        return {"offline": offline, "bench": bench, "run": run}[args.command](args)
    except (config.ConfigError, weights.WeightsError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except cards.NoCards as exc:
        print(exc, file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
