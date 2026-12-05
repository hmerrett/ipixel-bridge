"""General-purpose effects in the spirit of WLED's classics."""

from __future__ import annotations

import math

from PIL import Image

from ..render.canvas import gradient, hsv, mix, scale
from .base import (SPEED, Param, blank, crossfade_loop, effect, frame_ms, overlay_text, plot,
                   twinkle)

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


@effect("rainbow", "Rainbow", "A rainbow sweeping across the panel.", tags=["classic"],
        params=[SPEED, Param("width", "float", 1.0, "How many rainbows fit across", 0.25, 4.0),
                Param("angle", "float", 0.0, "Tilt", -2.0, 2.0), TEXT, TEXT_COLOUR])
def rainbow(ctx, speed, width, angle, text, text_colour):
    loop = 48
    frames = []
    for f in range(loop):
        img = blank(ctx)
        px = img.load()
        for y in range(ctx.height):
            for x in range(ctx.width):
                px[x, y] = hsv((x + y * angle) / ctx.width * width - f / loop)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(60, speed)


@effect("plasma", "Plasma", "Smoothly swirling colour.", tags=["classic"],
        params=[SPEED, PALETTE, CUSTOM, TEXT, TEXT_COLOUR])
def plasma(ctx, speed, palette, colours, text, text_colour):
    loop = 48
    pal = _palette(palette, colours)
    frames = []
    for f in range(loop):
        a = 2 * math.pi * f / loop
        img = blank(ctx)
        px = img.load()
        for y in range(ctx.height):
            for x in range(ctx.width):
                v = (math.sin(x / 7.0 + a) + math.sin((y + x / 2) / 5.0 - a)
                     + math.sin(math.hypot(x - 48 + 20 * math.cos(a), y - 8 + 6 * math.sin(a)) / 4.0)) / 3
                px[x, y] = gradient(pal, v * 0.5 + 0.5 + f / loop)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(70, speed)


@effect("twinkle", "Twinkle", "Pixels fading in and out at random, like stars or fairy lights.",
        tags=["classic", "christmas"],
        params=[SPEED, PALETTE, CUSTOM, Param("density", "int", 60, "How many twinkles", 5, 400),
                Param("background", "colour", "#000000", "Background"), TEXT, TEXT_COLOUR])
def twinkle_fx(ctx, speed, palette, colours, density, background, text, text_colour):
    loop = 48
    pal = _palette(palette, colours)
    points = [(ctx.rng.randrange(ctx.width), ctx.rng.randrange(ctx.height), ctx.rng.choice(pal),
               ctx.rng.choice((1, 2, 3)), ctx.rng.random()) for _ in range(density)]
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, background)
        px = img.load()
        for x, y, c, period, phase in points:
            level = twinkle(t, period, phase) ** 3
            if level > 0.02:
                px[x, y] = mix(background, c, level)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(80, speed)


@effect("matrix", "Digital rain", "Green code raining down the panel.", tags=["classic"],
        params=[SPEED, Param("colour", "colour", "#00ff40", "Rain colour"),
                Param("density", "int", 30, "Number of drops", 4, 120)])
def matrix(ctx, speed, colour, density):
    loop = 48
    h = ctx.height
    drops = [(ctx.rng.randrange(ctx.width), ctx.rng.random(), ctx.rng.choice((1, 2, 3)),
              ctx.rng.randint(4, 10)) for _ in range(density)]
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx)
        px = img.load()
        span = h + 12
        for x, phase, rate, tail in drops:
            head = ((phase + t * rate) % 1.0) * span - 6
            for k in range(tail):
                y = int(head) - k
                if 0 <= y < h:
                    c = (200, 255, 200) if k == 0 else scale(colour, (1 - k / tail) ** 1.5)
                    plot(px, ctx, x, y, c, add=True)
        frames.append(img)
    return frames, frame_ms(60, speed)


@effect("scanner", "Scanner", "A glowing bar sweeping back and forth.", tags=["classic"],
        params=[SPEED, Param("colour", "colour", "#ff0000", "Bar colour"),
                Param("size", "int", 6, "Bar width", 2, 30), TEXT, TEXT_COLOUR])
def scanner(ctx, speed, colour, size, text, text_colour):
    loop = 60
    frames = []
    for f in range(loop):
        p = 0.5 - 0.5 * math.cos(2 * math.pi * f / loop)
        centre = p * (ctx.width - 1)
        img = blank(ctx)
        px = img.load()
        for x in range(ctx.width):
            d = abs(x - centre)
            level = max(0.0, 1 - d / size) ** 2
            if level > 0:
                for y in range(ctx.height):
                    px[x, y] = scale(colour, level)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(40, speed)


@effect("colour_wipe", "Colour wipe", "Colours wiping across one after another.", tags=["classic"],
        params=[SPEED, PALETTE, CUSTOM, TEXT, TEXT_COLOUR])
def colour_wipe(ctx, speed, palette, colours, text, text_colour):
    pal = _palette(palette, colours)
    per = ctx.width // 2
    loop = per * len(pal)
    frames = []
    for f in range(loop):
        stage, p = divmod(f, per)
        edge = (p + 1) / per * ctx.width
        new, old = pal[stage % len(pal)], pal[(stage - 1) % len(pal)]
        img = blank(ctx)
        px = img.load()
        for x in range(ctx.width):
            c = new if x < edge else old
            for y in range(ctx.height):
                px[x, y] = c
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(30, speed)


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


@effect("confetti", "Confetti", "Bursts of colourful confetti.", tags=["classic", "party"],
        params=[SPEED, PALETTE, CUSTOM, Param("density", "int", 8, "New pieces per frame", 1, 40), TEXT, TEXT_COLOUR])
def confetti(ctx, speed, palette, colours, density, text, text_colour):
    pal = _palette(palette, colours)
    pieces = []
    raw = []
    for _ in range(80):
        for _ in range(density):
            pieces.append([ctx.rng.randrange(ctx.width), ctx.rng.randrange(ctx.height), ctx.rng.choice(pal), 1.0])
        img = blank(ctx)
        px = img.load()
        for p in pieces:
            plot(px, ctx, p[0], p[1], scale(p[2], p[3]), add=True)
            p[3] -= 0.12
        pieces = [p for p in pieces if p[3] > 0]
        raw.append(img)
    frames = crossfade_loop(raw[10:], 8)
    for img in frames:
        overlay_text(img, text, text_colour)
    return frames, frame_ms(60, speed)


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


@effect("aurora", "Aurora", "Northern lights rippling across the sky.", tags=["classic", "winter"],
        params=[SPEED, Param("colours", "colours", "#00ff70,#00c0a0,#8040ff", "Aurora colours"), TEXT, TEXT_COLOUR])
def aurora(ctx, speed, colours, text, text_colour):
    loop = 80
    frames = []
    for f in range(loop):
        a = 2 * math.pi * f / loop
        img = blank(ctx, (0, 0, 8))
        px = img.load()
        for x in range(ctx.width):
            centre = 6 + 3 * math.sin(x / 13 + a) + 1.5 * math.sin(x / 5 - 2 * a)
            spread = 3 + 1.5 * math.sin(x / 9 + a)
            c = gradient(colours, x / ctx.width + f / loop)
            for y in range(ctx.height):
                level = max(0.0, 1 - abs(y - centre) / spread) * (0.6 + 0.4 * math.sin(x / 3 + 3 * a))
                if level > 0:
                    px[x, y] = scale(c, level)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(70, speed)


@effect("breathe", "Breathe", "The whole panel slowly fading in and out.", tags=["classic"],
        params=[SPEED, Param("colour", "colour", "#ff2000", "Colour"), TEXT, TEXT_COLOUR])
def breathe(ctx, speed, colour, text, text_colour):
    loop = 40
    frames = []
    for f in range(loop):
        level = 0.08 + 0.92 * (0.5 - 0.5 * math.cos(2 * math.pi * f / loop)) ** 2
        img = blank(ctx, scale(colour, level))
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(70, speed)


@effect("meteor", "Meteor shower", "Meteors with glowing tails streaking across.", tags=["classic"],
        params=[SPEED, Param("colour", "colour", "#ffffff", "Meteor colour"),
                Param("count", "int", 5, "Meteors per loop", 1, 20)])
def meteor(ctx, speed, colour, count):
    loop = 64
    rocks = [(ctx.rng.random(), ctx.rng.randrange(ctx.height), ctx.rng.choice((1, 2)), ctx.rng.randint(8, 18))
             for _ in range(count)]
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx)
        px = img.load()
        span = ctx.width + 24
        for phase, y, rate, tail in rocks:
            head = ((phase + t * rate) % 1.0) * span - 4
            for k in range(tail):
                plot(px, ctx, head - k, y + k * 0.08, scale(colour, (1 - k / tail) ** 2), add=True)
        frames.append(img)
    return frames, frame_ms(45, speed)
