"""Christmas effects."""

from __future__ import annotations

import math

from PIL import Image

from ..render import sprites
from ..render.canvas import Colour, gradient, hsv, mix, scale
from ..render.fonts import SMALL, unifont
from .base import (SPEED, Param, blank, crossfade_loop, draw_flakes_smooth, effect, frame_ms,
                   make_flakes, overlay_text, plot, twinkle, vertical_gradient)

XMAS = "#ff1010,#00c020,#ffb000,#1050ff,#ffffff"
NIGHT_TOP = (0, 0, 12)
NIGHT_BOTTOM = (5, 12, 40)


def _ground_heights(ctx, base: float = 1.6, seed_phase: float = 0.0) -> list[int]:
    return [max(1, int(round(base + 0.9 * math.sin(x / 9.0 + seed_phase) + 0.5 * math.sin(x / 3.7 + 1.3))))
            for x in range(ctx.width)]


def _draw_ground(px, ctx, heights: list[int], t: float, sparkles: list[tuple[int, int]]) -> None:
    for x, gh in enumerate(heights):
        for k in range(gh):
            y = ctx.height - 1 - k
            px[x, y] = (230, 240, 255) if k == gh - 1 else (150, 170, 210)
    for i, (x, period) in enumerate(sparkles):
        y = ctx.height - heights[x]
        b = twinkle(t, period, i * 0.37) ** 8
        if b > 0.2:
            px[x, y] = mix((230, 240, 255), (255, 255, 255), b)
            if b > 0.8 and y > 0:
                plot(px, ctx, x, y - 1, scale((255, 255, 255), b * 0.5), add=True)


@effect("snowfall", "Snowfall",
        "Snow drifting down in layers, settling on the ground, with optional text over it.",
        tags=["christmas", "winter"],
        params=[SPEED,
                Param("flakes", "int", 45, "Number of snowflakes", 5, 200),
                Param("wind", "float", 0.4, "Sideways drift (negative blows left)", -1.5, 1.5),
                Param("colour", "colour", "#ffffff", "Snow colour"),
                Param("background", "colour", "#000a1e", "Sky colour"),
                Param("ground", "bool", True, "Snow lying on the ground"),
                Param("text", "text", "", "Text to show over the snow"),
                Param("text_colour", "colour", "#ff3030", "Text colour")])
def snowfall(ctx, speed, flakes, wind, colour, background, ground, text, text_colour):
    loop = 64
    snow = make_flakes(ctx, flakes)
    heights = _ground_heights(ctx)
    sparkles = [(ctx.rng.randrange(ctx.width), ctx.rng.choice((1, 2))) for _ in range(6)]
    frames = []
    for i in range(loop):
        t = i / loop
        img = blank(ctx, background)
        draw_flakes_smooth(img, ctx, snow, t, colour, wind)
        if ground:
            _draw_ground(img.load(), ctx, heights, t, sparkles)
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(90, speed)


def _wire_y(x: float, base: float, sag: float, span: float, offset: float) -> float:
    u = ((x + offset) % span) / span * 2 - 1
    return base + sag * (1 - u * u)


@effect("fairy_lights", "Fairy lights",
        "Strings of coloured bulbs that twinkle, chase or alternate.",
        tags=["christmas"],
        params=[SPEED,
                Param("mode", "choice", "twinkle", "Pattern", choices=["twinkle", "chase", "alternate", "steady", "rainbow"]),
                Param("colours", "colours", XMAS, "Bulb colours, comma separated"),
                Param("strands", "int", 2, "One or two strings", 1, 2),
                Param("spacing", "int", 6, "Pixels between bulbs", 4, 12),
                Param("background", "colour", "#000000", "Background colour"),
                Param("text", "text", "", "Text to show between the strings"),
                Param("text_colour", "colour", "#ffffff", "Text colour")])
def fairy_lights(ctx, speed, mode, colours, strands, spacing, background, text, text_colour):
    loop = 48
    w, h = ctx.width, ctx.height
    if strands == 1:
        layout = [(1.0, 8.0, 48.0, 0.0)]
    else:
        layout = [(0.0, 2.5, 32.0, 0.0), (h - 7.0, 2.5, 32.0, 16.0)]
    bulbs = []
    for s, (base, sag, span, off) in enumerate(layout):
        for n, x in enumerate(range(2 + s * (spacing // 2), w, spacing)):
            y = int(round(_wire_y(x, base, sag, span, off)))
            bulbs.append({"x": x, "y": y, "c": colours[(n + s) % len(colours)],
                          "period": ctx.rng.choice((1, 2, 3, 4)), "phase": ctx.rng.random(),
                          "i": len(bulbs)})
    count = max(1, len(bulbs))
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, background)
        px = img.load()
        for base, sag, span, off in layout:
            for x in range(w):
                plot(px, ctx, x, _wire_y(x, base, sag, span, off), (0, 40, 8))
        for b in bulbs:
            colour = b["c"]
            if mode == "twinkle":
                level = 0.15 + 0.85 * twinkle(t, b["period"], b["phase"]) ** 2
            elif mode == "chase":
                level = 0.1 + 0.9 * max(0.0, math.cos(2 * math.pi * (t * 2 - b["i"] / 8))) ** 3
            elif mode == "alternate":
                v = 0.5 + 0.5 * math.cos(2 * math.pi * t * 2)
                level = 0.1 + 0.9 * (v if b["i"] % 2 else 1 - v)
            elif mode == "rainbow":
                colour = hsv(b["i"] / count + t)
                level = 1.0
            else:
                level = 1.0 if (b["phase"] > 0.08 or (f // 3) % 2) else 0.35
            # A C9-style bulb: socket, a three-wide body and a tip.
            core = scale(colour, level)
            side = scale(colour, level * 0.55)
            x, y = b["x"], b["y"]
            plot(px, ctx, x, y, (0, 70, 12))
            for dy in (1, 2):
                plot(px, ctx, x, y + dy, core)
                plot(px, ctx, x - 1, y + dy, side)
                plot(px, ctx, x + 1, y + dy, side)
            plot(px, ctx, x, y + 3, scale(colour, level * 0.8))
        overlay_text(img, text, text_colour)
        frames.append(img)
    return frames, frame_ms(85, speed)


@effect("christmas_trees", "Christmas trees",
        "A row of trees with twinkling baubles, glinting stars and falling snow.",
        tags=["christmas"],
        params=[SPEED,
                Param("trees", "int", 4, "Number of trees", 1, 7),
                Param("colours", "colours", "#ff1010,#ffb000,#1050ff,#ffffff,#ff30c0", "Bauble colours"),
                Param("snow", "bool", True, "Falling snow"),
                Param("background", "colour", "#000814", "Sky colour")])
def christmas_trees(ctx, speed, trees, colours, snow, background):
    loop = 48
    tree = sprites.TREE
    lights = tree.lights()
    gap = ctx.width / trees
    positions = [int(gap * i + (gap - tree.width) / 2) for i in range(trees)]
    flakes = make_flakes(ctx, 26 if snow else 0, max_rate=3)
    params = {(n, i): (ctx.rng.choice((1, 2, 3)), ctx.rng.random(), colours[(i + n) % len(colours)])
              for n in range(trees) for i in range(len(lights))}
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, background)
        if snow:
            draw_flakes_smooth(img, ctx, flakes, t, (110, 120, 150), 0.2)
        for n, x0 in enumerate(positions):
            tree.draw(img, x0, 0, lights={})
            px = img.load()
            for i, (lx, ly, _slot) in enumerate(lights):
                period, phase, colour = params[(n, i)]
                level = 0.2 + 0.8 * twinkle(t, period, phase) ** 2
                plot(px, ctx, x0 + lx, ly, scale(colour, level))
            glint = twinkle(t, 1, n * 0.25) ** 6
            star_x = x0 + tree.width // 2
            plot(px, ctx, star_x, 1, mix((255, 190, 0), (255, 255, 230), glint))
            if glint > 0.6:
                for dx, dy in ((-2, 1), (2, 1), (0, -1)):
                    plot(px, ctx, star_x + dx, 1 + dy, scale((255, 240, 160), glint * 0.7), add=True)
        frames.append(img)
    return frames, frame_ms(90, speed)


@effect("candy_cane", "Candy cane",
        "Scrolling diagonal candy stripes, with optional text.",
        tags=["christmas"],
        params=[SPEED,
                Param("colours", "colours", "#ff0000,#ffffff", "Stripe colours"),
                Param("stripe", "int", 4, "Stripe width in pixels", 2, 12),
                Param("text", "text", "", "Text to show over the stripes"),
                Param("text_colour", "colour", "#00a020", "Text colour")])
def candy_cane(ctx, speed, colours, stripe, text, text_colour):
    period = stripe * len(colours)
    loop = period * max(1, 24 // period) if period < 24 else period
    frames = []
    for f in range(loop):
        img = blank(ctx)
        px = img.load()
        shift = f * period / loop * (loop // period)
        for y in range(ctx.height):
            for x in range(ctx.width):
                p = (x + y - shift) % period
                idx = int(p // stripe)
                frac = p - idx * stripe
                c = colours[idx % len(colours)]
                if frac > stripe - 1:  # soften the leading edge
                    c = mix(c, colours[(idx + 1) % len(colours)], frac - (stripe - 1))
                px[x, y] = c
        overlay_text(img, text, text_colour, outline=(255, 255, 255))
        frames.append(img)
    return frames, frame_ms(70, speed)


_FIRE = [(0, 0, 0), (31, 7, 7), (47, 15, 7), (71, 15, 7), (87, 23, 7), (103, 31, 7), (119, 31, 7),
         (143, 39, 7), (159, 47, 7), (175, 63, 7), (191, 71, 7), (199, 71, 7), (223, 79, 7),
         (223, 87, 7), (223, 87, 7), (215, 95, 7), (215, 103, 15), (207, 111, 15), (207, 119, 15),
         (207, 127, 15), (207, 135, 23), (199, 135, 23), (199, 143, 23), (199, 151, 31),
         (191, 159, 31), (191, 159, 31), (191, 167, 39), (191, 167, 39), (191, 175, 47),
         (183, 175, 47), (183, 183, 47), (183, 183, 55), (207, 207, 111), (223, 223, 159),
         (239, 239, 199), (255, 255, 255)]


def _fire_frames(ctx, count: int, palette: list[Colour], logs: bool, height: float) -> list[Image.Image]:
    """The classic 'Doom' fire, tuned so flames reach ``height`` of a short panel."""
    w, h = ctx.width, ctx.height
    top = len(palette) - 1
    source_row = h - 1
    reach = max(2.0, height * h)
    mean_decay = top / reach          # palette steps lost per row climbed
    heat = [[0] * w for _ in range(h)]
    out = []
    rng = ctx.rng
    for _ in range(count + 30):
        for x in range(w):
            heat[source_row][x] = top if rng.random() > 0.15 else top - rng.randint(4, 12)
        for y in range(1, h):
            for x in range(w):
                r = rng.randint(0, 3)
                dst = (x - r + 1) % w
                decay = max(0, int(rng.gauss(mean_decay, mean_decay * 0.6) + 0.5))
                heat[y - 1][dst] = max(0, heat[y][x] - decay)
        img = Image.new("RGB", (w, h))
        px = img.load()
        for y in range(h):
            for x in range(w):
                px[x, y] = palette[heat[y][x]]
        if logs:
            for x in range(w):
                # bottom row: charred wood with the odd glowing ember
                px[x, h - 1] = (255, 120, 20) if rng.random() < 0.06 else (45, 18, 4)
                # logs on the row above, with gaps for the flames
                seg = x % 14
                if seg < 11:
                    px[x, h - 2] = (110, 55, 15) if seg in (0, 10) else (80, 38, 10)
        out.append(img)
    return out[30:]


@effect("fireplace", "Fireplace",
        "A crackling log fire to warm the room.",
        tags=["christmas", "winter", "classic"],
        params=[SPEED,
                Param("logs", "bool", True, "Draw logs along the bottom"),
                Param("height", "float", 0.55, "How tall the flames reach (0-1)", 0.1, 0.95)])
def fireplace(ctx, speed, logs, height):
    frames = crossfade_loop(_fire_frames(ctx, 72, _FIRE, logs, height), 12)
    return frames, frame_ms(70, speed)


def _team_width(reindeer: int) -> int:
    return sprites.SLEIGH.width + 3 + reindeer * (sprites.REINDEER_A.width + 2)


@effect("sleigh", "Santa's sleigh",
        "Father Christmas and his reindeer crossing a starry sky above snowy rooftops.",
        tags=["christmas"],
        params=[SPEED,
                Param("reindeer", "int", 3, "Number of reindeer (the first one has a red nose)", 1, 5),
                Param("direction", "choice", "right", "Direction of travel", choices=["right", "left"]),
                Param("stars", "int", 18, "Number of stars", 0, 60)])
def sleigh(ctx, speed, reindeer, direction, stars):
    w, h = ctx.width, ctx.height
    team_w = _team_width(reindeer)
    loop = w + team_w + 24
    sky = vertical_gradient(ctx, NIGHT_TOP, NIGHT_BOTTOM)
    star_list = [(ctx.rng.randrange(w), ctx.rng.randrange(h - 5), ctx.rng.choice((1, 2, 3)), ctx.rng.random())
                 for _ in range(stars)]
    roofs = []
    x = 0
    while x < w:
        rw = ctx.rng.randint(8, 16)
        roofs.append((x, rw, ctx.rng.randint(2, 4)))
        x += rw + ctx.rng.randint(0, 3)
    trail: list[list[float]] = []
    frames = []
    for f in range(loop):
        t = f / loop
        img = sky.copy()
        px = img.load()
        for sx, sy, period, phase in star_list:
            plot(px, ctx, sx, sy, scale((255, 255, 220), 0.25 + 0.75 * twinkle(t, period, phase) ** 3))
        sprites.MOON.draw(img, w - 12, 1)
        for rx, rw, rh in roofs:
            for xx in range(rx, min(w, rx + rw)):
                for yy in range(h - rh, h):
                    px[xx, yy] = (210, 225, 255) if yy == h - rh else (40, 30, 45)
            if rw > 10:
                wx = rx + rw // 2
                plot(px, ctx, wx, h - 1, (255, 200, 80))
        # the team
        lead = f - team_w if direction == "right" else w - f
        bob = 3 + 2 * math.sin(2 * math.pi * f / 40)
        flip = direction == "left"
        positions = []
        sx = lead
        sleigh_x = sx if not flip else sx + team_w - sprites.SLEIGH.width
        positions.append(("sleigh", sleigh_x, bob))
        for n in range(reindeer):
            off = sprites.SLEIGH.width + 3 + n * (sprites.REINDEER_A.width + 2)
            rx = sx + off if not flip else sx + team_w - off - sprites.REINDEER_A.width
            positions.append(("deer", rx, bob - 1 + math.sin(2 * math.pi * f / 40 + n) * 0.8))
        # sparkle trail from the back of the sleigh
        tail_x = sleigh_x if not flip else sleigh_x + sprites.SLEIGH.width
        if 0 <= tail_x < w and f % 2 == 0:
            trail.append([tail_x, bob + 7 + ctx.rng.uniform(-1, 1), 1.0])
        for p in trail:
            plot(px, ctx, p[0], p[1], scale((255, 230, 120), p[2]), add=True)
            p[1] += 0.15
            p[2] -= 0.07
        trail[:] = [p for p in trail if p[2] > 0]
        for i, (kind, xx, yy) in enumerate(positions):
            if kind == "sleigh":
                sprites.SLEIGH.draw(img, xx, yy, flip=flip)
            else:
                deer = sprites.REINDEER_A if (f // 3 + i) % 2 else sprites.REINDEER_B
                deer.draw(img, xx, yy, flip=flip)
        # reins between the reindeer and the sleigh
        if reindeer:
            rein_y = int(bob) + 5
            x_from = (sleigh_x + sprites.SLEIGH.width) if not flip else positions[-1][1] + sprites.REINDEER_A.width
            x_to = positions[1][1] if not flip else sleigh_x
            for xx in range(int(min(x_from, x_to)), int(max(x_from, x_to))):
                plot(px, ctx, xx, rein_y, (120, 70, 20))
            nose_deer = positions[-1]
            nose_x = nose_deer[1] + (sprites.REINDEER_A.width - 1 if not flip else 0)
            plot(px, ctx, nose_x, nose_deer[2] + 3, (255, 30, 30))
        frames.append(img)
    return frames, frame_ms(55, speed)


def _layout_text(ctx, text: str):
    big = unifont()
    if big is not SMALL and big.width(text) <= ctx.width:
        return "static", big, [text]
    if SMALL.width(text) <= ctx.width:
        return "static", SMALL, [text]
    words = text.split()
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if SMALL.width(a) <= ctx.width and SMALL.width(b) <= ctx.width:
            return "static", SMALL, [a, b]
    return "scroll", big, [text]


@effect("merry_christmas", "Merry Christmas",
        "Festive text with a glittering fill and snow. Scrolls if it will not fit.",
        tags=["christmas", "text"],
        params=[SPEED,
                Param("text", "text", "Merry Christmas!", "The message"),
                Param("style", "choice", "glitter", "Letter fill", choices=["glitter", "candy", "rainbow", "solid"]),
                Param("colours", "colours", "#ff1010,#00c020,#ffb000", "Fill colours"),
                Param("snow", "bool", True, "Falling snow behind the text"),
                Param("layout", "choice", "auto", "auto, scroll or static", choices=["auto", "scroll", "static"])])
def merry_christmas(ctx, speed, text, style, colours, snow, layout):
    w, h = ctx.width, ctx.height
    mode, font, lines = _layout_text(ctx, text)
    if layout == "scroll":
        mode, font, lines = "scroll", unifont(), [text]
    masks = [font.mask(line) for line in lines]
    flakes = make_flakes(ctx, 28 if snow else 0, max_rate=3)
    if mode == "static":
        loop, base_ms = 48, 85
    else:
        loop, base_ms = masks[0].width + w, 45
    glitter = {}

    def fill(x: int, y: int, t: float) -> Colour:
        if style == "solid":
            return colours[0]
        if style == "rainbow":
            return hsv(x / 64 + t)
        if style == "candy":
            return colours[0] if ((x + y + int(t * 16)) // 3) % 2 else (255, 255, 255)
        key = (x, y)
        if key not in glitter:
            glitter[key] = (ctx.rng.choice(colours), ctx.rng.choice((1, 2, 3)), ctx.rng.random())
        colour, period, phase = glitter[key]
        return scale(colour, 0.45 + 0.55 * twinkle(t, period, phase))

    frames = []
    total_h = font.height * len(lines)
    top = (h - total_h) // 2
    if font is SMALL and len(lines) == 1:
        top += 1
    for f in range(loop):
        t = f / loop
        img = blank(ctx)
        if snow:
            draw_flakes_smooth(img, ctx, flakes, t, (90, 100, 130), 0.3)
        px = img.load()
        for n, mask in enumerate(masks):
            if mode == "static":
                ox = (w - mask.width) // 2
            else:
                ox = w - f
            oy = top + n * font.height
            mp = mask.load()
            for my in range(mask.height):
                for mx in range(mask.width):
                    if mp[mx, my]:
                        x, y = ox + mx, oy + my
                        if 0 <= x < w and 0 <= y < h:
                            # The fill moves with the letters, so glitter sticks to them.
                            px[x, y] = fill(mx, my + n * 20, t)
        frames.append(img)
    return frames, frame_ms(base_ms, speed)


@effect("baubles", "Swinging baubles",
        "Shiny baubles swinging gently on their threads.",
        tags=["christmas"],
        params=[SPEED,
                Param("count", "int", 6, "Number of baubles", 1, 12),
                Param("colours", "colours", "#e00000,#ffb000,#0050ff,#c000c0,#00a030,#c0c0d0", "Bauble colours"),
                Param("background", "colour", "#000000", "Background colour")])
def baubles(ctx, speed, count, colours, background):
    loop = 60
    w, h = ctx.width, ctx.height
    gap = w / count
    items = []
    for i in range(count):
        radius = ctx.rng.choice((2, 3, 3))
        length = ctx.rng.randint(3, h - 2 * radius - 2)
        items.append({"x": gap * i + gap / 2, "len": length, "r": radius,
                      "c": colours[i % len(colours)], "amp": ctx.rng.uniform(0.25, 0.5),
                      "k": ctx.rng.choice((1, 2)), "phase": ctx.rng.random()})
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, background)
        px = img.load()
        for it in items:
            angle = it["amp"] * math.sin(2 * math.pi * (t * it["k"] + it["phase"]))
            cx = it["x"] + math.sin(angle) * (it["len"] + it["r"])
            cy = math.cos(angle) * (it["len"] + it["r"])
            steps = int(it["len"]) + 1
            for s in range(steps):
                plot(px, ctx, it["x"] + math.sin(angle) * s, math.cos(angle) * s, (90, 90, 90))
            plot(px, ctx, it["x"] + math.sin(angle) * it["len"], math.cos(angle) * it["len"], (200, 160, 40))
            r = it["r"]
            for yy in range(-r, r + 1):
                for xx in range(-r, r + 1):
                    d = math.hypot(xx, yy)
                    if d <= r + 0.3:
                        shade = 1.0 - 0.45 * (d / (r + 0.3)) ** 2
                        light = max(0.0, 1 - math.hypot(xx + r * 0.45, yy + r * 0.45) / (r * 0.8))
                        c = mix(scale(it["c"], shade), (255, 255, 255), light * 0.8)
                        plot(px, ctx, cx + xx, cy + yy, c)
        frames.append(img)
    return frames, frame_ms(70, speed)


@effect("starry_night", "Starry night",
        "Twinkling stars, a shooting star and a cosy cottage in the snow.",
        tags=["christmas", "winter"],
        params=[SPEED,
                Param("stars", "int", 30, "Number of stars", 0, 80),
                Param("cottage", "bool", True, "Draw the cottage and trees")])
def starry_night(ctx, speed, stars, cottage):
    loop = 96
    w, h = ctx.width, ctx.height
    sky = vertical_gradient(ctx, NIGHT_TOP, NIGHT_BOTTOM)
    star_list = [(ctx.rng.randrange(w), ctx.rng.randrange(h - 4), ctx.rng.choice((1, 2, 3, 4)), ctx.rng.random(),
                  ctx.rng.uniform(0.5, 1.0)) for _ in range(stars)]
    heights = _ground_heights(ctx, 1.4, 2.0)
    house_x = w - 34
    smoke = [(ctx.rng.random(), ctx.rng.uniform(-0.6, 0.6)) for _ in range(6)]
    frames = []
    for f in range(loop):
        t = f / loop
        img = sky.copy()
        px = img.load()
        for sx, sy, period, phase, b in star_list:
            plot(px, ctx, sx, sy, scale((255, 255, 230), b * (0.2 + 0.8 * twinkle(t, period, phase) ** 4)))
        sprites.MOON.draw(img, 6, 1)
        # one shooting star per loop, during the first third
        if t < 0.3:
            p = t / 0.3
            hx, hy = 30 + p * 50, 1 + p * 6
            for k in range(6):
                plot(px, ctx, hx - k * 1.6, hy - k * 0.2 * 1.6, scale((255, 255, 255), (1 - k / 6) * (1 - p * 0.5)), add=True)
        for x, gh in enumerate(heights):
            for k in range(gh):
                px[x, h - 1 - k] = (230, 240, 255) if k == gh - 1 else (160, 180, 220)
        if cottage:
            sprites.SMALL_TREE.draw(img, house_x - 18, h - 11, lights={})
            sprites.SMALL_TREE.draw(img, house_x - 10, h - 10, lights={})
            sprites.HOUSE.draw(img, house_x, h - 13)
            glow = 0.75 + 0.25 * twinkle(t, 6, 0.3)
            for wx, wy in ((house_x + 2, h - 5), (house_x + 3, h - 5), (house_x + 2, h - 4), (house_x + 3, h - 4),
                           (house_x + 10, h - 5), (house_x + 11, h - 5), (house_x + 10, h - 4), (house_x + 11, h - 4)):
                plot(px, ctx, wx, wy, scale((255, 190, 70), glow))
            chimney_x, chimney_y = house_x + 7, h - 14
            for phase, drift in smoke:
                age = (t * 3 + phase) % 1.0
                plot(px, ctx, chimney_x + drift * age * 6 + age * 3, chimney_y - age * 6,
                     scale((150, 150, 160), 1 - age))
        frames.append(img)
    return frames, frame_ms(85, speed)


@effect("robin", "Robin in the snow",
        "A robin hopping about under a sprig of holly while the snow falls.",
        tags=["christmas", "winter"],
        params=[SPEED, Param("snow", "bool", True, "Falling snow")])
def robin(ctx, speed, snow):
    w, h = ctx.width, ctx.height
    loop = 160
    heights = _ground_heights(ctx, 2.0, 0.7)
    flakes = make_flakes(ctx, 22 if snow else 0, max_rate=2)
    bird = sprites.ROBIN
    # waypoints: hop right in five hops, pause, hop back
    path = []
    xs = [6, 20, 34, 48, 62, 62, 62, 48, 34, 20, 6, 6]
    for a, b in zip(xs, xs[1:]):
        for s in range(loop // (len(xs) - 1)):
            p = s / (loop // (len(xs) - 1))
            jump = 0 if a == b else math.sin(math.pi * p) * 4
            path.append((a + (b - a) * p, jump, b < a or (a == b and path and path[-1][2])))
    path += [path[-1]] * (loop - len(path))
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, (0, 6, 20))
        if snow:
            draw_flakes_smooth(img, ctx, flakes, t, (200, 210, 230), 0.25)
        px = img.load()
        for x, gh in enumerate(heights):
            for k in range(gh):
                px[x, h - 1 - k] = (230, 240, 255) if k == gh - 1 else (160, 180, 220)
        sprites.HOLLY.draw(img, w - 15, 0)
        x, jump, facing_left = path[f]
        ground = h - max(heights[int(min(w - 1, x + 6))], 1)
        bird.draw(img, x, ground - bird.height - jump + 1, flip=not facing_left)
        frames.append(img)
    return frames, frame_ms(60, speed)
