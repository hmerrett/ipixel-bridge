"""Effects in the spirit of WLED's classics: a theatre-sign marquee and fireworks."""

from __future__ import annotations

import math

from ..render.canvas import hsv, mix, scale
from .base import SPEED, Param, blank, effect, frame_ms, overlay_text, plot

PALETTES = {
    "christmas": ["#ff1010", "#00c020", "#ffb000", "#ffffff"],
    "rainbow": ["#ff0000", "#ffa000", "#ffff00", "#00ff00", "#00a0ff", "#8000ff"],
    "ice": ["#ffffff", "#80c0ff", "#0040ff", "#40e0ff"],
    "fire": ["#ff0000", "#ff6000", "#ffc000", "#ffffa0"],
    "party": ["#ff00a0", "#a000ff", "#00a0ff", "#ffa000"],
    "ocean": ["#001060", "#0060ff", "#00c0c0", "#80ffff"],
    "forest": ["#004010", "#00a020", "#80c000", "#ffe000"],
    "candy": ["#ff0000", "#ffffff"],
}


def _palette(name: str, custom):
    if custom:
        return custom
    from ..render.canvas import parse_colour
    return [parse_colour(c) for c in PALETTES.get(name, PALETTES["christmas"])]


PALETTE = Param("palette", "choice", "christmas", "Colour palette", choices=list(PALETTES))
CUSTOM = Param("colours", "colours", "", "Custom colours (overrides the palette)")
TEXT = Param("text", "text", "", "Text to show on top")
TEXT_COLOUR = Param("text_colour", "colour", "#ffffff", "Text colour")


def _border(w: int, h: int) -> list[tuple[int, int]]:
    pts = [(x, 0) for x in range(w)] + [(w - 1, y) for y in range(1, h)]
    pts += [(x, h - 1) for x in range(w - 2, -1, -1)] + [(0, y) for y in range(h - 2, 0, -1)]
    return pts


@effect("marquee", "Marquee", "Chasing bulbs round the edge, like a theatre sign, with your text inside.",
        tags=["classic", "text"],
        params=[SPEED, PALETTE, CUSTOM, Param("text", "text", "Merry Christmas", "Text inside the border"),
                Param("text_colour", "colour", "#ffd040", "Text colour")])
def marquee(ctx, speed, palette, colours, text, text_colour):
    loop = 24
    pal = _palette(palette, colours)
    border = _border(ctx.width, ctx.height)
    frames = []
    for f in range(loop):
        img = blank(ctx)
        px = img.load()
        for i, (x, y) in enumerate(border):
            if (i + f // 2) % 4 == 0:
                px[x, y] = pal[(i // 4) % len(pal)]
            elif (i + f // 2) % 4 == 1:
                px[x, y] = scale(pal[(i // 4) % len(pal)], 0.15)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(70, speed)


@effect("fireworks", "Fireworks", "Rockets bursting into colour. Good for New Year's Eve.",
        tags=["classic", "party", "new year"],
        params=[SPEED, PALETTE, CUSTOM, Param("rockets", "int", 5, "Rockets per loop", 1, 12), TEXT, TEXT_COLOUR])
def fireworks(ctx, speed, palette, colours, rockets, text, text_colour):
    loop = 90
    pal = _palette(palette, colours or None) if palette != "christmas" or colours else \
        [hsv(i / 7) for i in range(7)]
    shows = []
    for i in range(rockets):
        start = int(i * loop / rockets + ctx.rng.randint(0, 6))
        sparks = []
        for n in range(30):
            angle = 2 * math.pi * n / 30 + ctx.rng.uniform(-0.1, 0.1)
            speed_ = ctx.rng.uniform(0.75, 1.0)
            sparks.append((math.cos(angle) * speed_, math.sin(angle) * speed_ * 0.7))
        shows.append({"start": start, "x": ctx.rng.randint(10, ctx.width - 10), "peak": ctx.rng.randint(4, 8),
                      "colour": ctx.rng.choice(pal), "sparks": sparks})
    frames = []
    climb, burst = 9, 20
    for f in range(loop):
        img = blank(ctx)
        px = img.load()
        for s in shows:
            age = (f - s["start"]) % loop
            if age < climb:
                y = ctx.height - 1 - (ctx.height - 1 - s["peak"]) * age / climb
                plot(px, ctx, s["x"], y, (255, 210, 140))
                plot(px, ctx, s["x"], y + 1, (120, 60, 20), add=True)
                plot(px, ctx, s["x"], y + 2, (50, 25, 10), add=True)
            elif age < climb + burst:
                k = age - climb
                fade = (1 - k / burst) ** 1.2
                r = 1.5 + 6.5 * (1 - (1 - k / burst) ** 2)
                colour = mix((255, 255, 255), s["colour"], min(1.0, k / 3))
                if k < 2:
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            plot(px, ctx, s["x"] + dx, s["peak"] + dy, (255, 255, 230), add=True)
                for dx, dy in s["sparks"]:
                    sx, sy = s["x"] + dx * r, s["peak"] + dy * r + 0.015 * k * k
                    plot(px, ctx, sx, sy, scale(colour, fade), add=True)
                    plot(px, ctx, s["x"] + dx * (r - 1.2), s["peak"] + dy * (r - 1.2) + 0.015 * k * k,
                         scale(colour, fade * 0.35), add=True)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(55, speed)
