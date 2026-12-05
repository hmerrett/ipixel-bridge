"""Render effects to enlarged GIFs and a contact sheet, without a panel.

    python tools/preview.py [effect ...] --out previews/
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from PIL import Image, ImageDraw

from ipixel_bridge.effects import REGISTRY
from ipixel_bridge.render.encode import to_gif


def enlarge(img: Image.Image, factor: int) -> Image.Image:
    big = img.resize((img.width * factor, img.height * factor), Image.NEAREST)
    # draw a faint grid so it looks like LEDs
    draw = ImageDraw.Draw(big)
    for x in range(0, big.width, factor):
        draw.line([(x, 0), (x, big.height)], fill=(0, 0, 0))
    for y in range(0, big.height, factor):
        draw.line([(0, y), (big.width, y)], fill=(0, 0, 0))
    return big


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("effects", nargs="*")
    ap.add_argument("--out", default="previews")
    ap.add_argument("--width", type=int, default=96)
    ap.add_argument("--height", type=int, default=16)
    ap.add_argument("--samples", type=int, default=4, help="frames per effect on the contact sheet")
    ap.add_argument("--scale", type=int, default=4)
    ap.add_argument("--gifs", action="store_true", help="also write enlarged GIFs")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    names = args.effects or list(REGISTRY)
    rows = []
    for name in names:
        fx = REGISTRY[name]
        t0 = time.perf_counter()
        frames, ms = fx.render(args.width, args.height)
        t1 = time.perf_counter()
        gif = to_gif(frames, ms)
        t2 = time.perf_counter()
        print(f"{name:16s} frames={len(frames):4d} {ms:3d}ms loop={len(frames) * ms / 1000:5.1f}s "
              f"gif={len(gif) / 1024:6.1f}KB render={t1 - t0:5.2f}s encode={t2 - t1:5.2f}s")
        (out / f"{name}.gif").write_bytes(gif)
        if args.gifs:
            to_gif([enlarge(f, args.scale) for f in frames], ms)
            (out / f"{name}@{args.scale}x.gif").write_bytes(to_gif([enlarge(f, args.scale) for f in frames], ms))
        picks = [frames[int(i * len(frames) / args.samples)] for i in range(args.samples)]
        rows.append((name, picks))
    s = args.scale
    sheet = Image.new("RGB", (args.samples * (args.width * s + 6), len(rows) * (args.height * s + 14)), (40, 40, 48))
    draw = ImageDraw.Draw(sheet)
    for r, (name, picks) in enumerate(rows):
        y = r * (args.height * s + 14)
        draw.text((2, y), name, fill=(220, 220, 220))
        for c, img in enumerate(picks):
            sheet.paste(enlarge(img, s), (c * (args.width * s + 6), y + 12))
    sheet.save(out / "contact_sheet.png")
    print("wrote", out / "contact_sheet.png")


if __name__ == "__main__":
    main()
