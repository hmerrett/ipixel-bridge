"""Test patterns for setting up a panel: which way round it is, colour order and GIF timing."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ..render.canvas import centred_x, draw_text, hsv
from ..render.fonts import SMALL
from .base import Param, effect

WHITE = (255, 255, 255)


@effect("testcard", "Test card",
        "For checking the panel is the right way round and the colours are in the right order: "
        "red down the left edge and green down the right (each two pixels wide, so both columns "
        "showing means nothing is cut off), blue along the top, a yellow pixel in the top-left "
        "corner and a rainbow along the bottom.",
        tags=["test"])
def testcard(ctx):
    w, h = ctx.width, ctx.height
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1, h - 1], fill=(255, 0, 0))
    d.rectangle([w - 2, 0, w - 1, h - 1], fill=(0, 255, 0))
    d.line([2, 0, w - 3, 0], fill=(0, 0, 255))
    for x in range(2, w - 2):
        img.putpixel((x, h - 1), hsv((x - 2) / max(1, w - 4)))
    img.putpixel((0, 0), (255, 255, 0))
    y = max(1, (h - SMALL.height) // 2)
    draw_text(img, SMALL, "LEFT", 4, y, WHITE)
    draw_text(img, SMALL, "RIGHT", w - 4 - SMALL.width("RIGHT"), y, WHITE)
    if w >= 64:
        label = "TOP"
        x = centred_x(w, SMALL, label)
        draw_text(img, SMALL, label, x, y, (255, 200, 0))
        cx = x - 6
        for row in range(4):   # a small arrow pointing up
            d.line([cx - row, y + 1 + row, cx + row, y + 1 + row], fill=(255, 200, 0))
        d.line([cx, y + 5, cx, y + 7], fill=(255, 200, 0))
    return [img], 1000


@effect("stopwatch", "Stopwatch",
        "Counts tenths of a second, for timing how fast the panel really plays a GIF against a "
        "real stopwatch. A bar fills along the bottom once per loop.",
        tags=["test"],
        params=[Param("seconds", "int", 10, "Length of the loop in seconds", 2, 30),
                Param("step", "int", 100, "Milliseconds per frame", 30, 1000)])
def stopwatch(ctx, seconds, step):
    w, h = ctx.width, ctx.height
    frames = []
    total = max(2, seconds * 1000 // step)
    for n in range(total):
        img = Image.new("RGB", (w, h))
        label = f"{n * step / 1000:.1f} s"
        draw_text(img, SMALL, label, centred_x(w, SMALL, label), max(0, (h - SMALL.height) // 2 - 1), WHITE)
        filled = round((n + 1) * w / total)
        if filled:
            ImageDraw.Draw(img).line([0, h - 1, filled - 1, h - 1], fill=(0, 160, 255))
        frames.append(img)
    return frames, step
