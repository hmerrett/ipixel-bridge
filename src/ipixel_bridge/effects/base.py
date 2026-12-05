"""Effect registry and the building blocks effects share.

An effect is a function that renders a seamless loop of frames. The bridge encodes the loop
as a GIF and uploads it once; the panel then plays it by itself, which is far smoother than
streaming frames over Bluetooth (about 5-6 frames a second at best).
"""

from __future__ import annotations

import inspect
import math
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from PIL import Image

from ..render.canvas import Colour, mix, parse_colour, parse_colours, scale


@dataclass
class Param:
    name: str
    kind: str                      # int, float, bool, colour, colours, text, choice
    default: Any
    help: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    choices: Optional[Sequence[str]] = None

    def coerce(self, value: Any) -> Any:
        if value is None:
            value = self.default
        if self.kind == "colours":
            if value in (None, "", []):
                return []
            return parse_colours(value, [])
        if self.kind == "int":
            value = int(float(value))
        elif self.kind == "float":
            value = float(value)
        elif self.kind == "bool":
            if isinstance(value, str):
                value = value.strip().lower() in ("1", "true", "yes", "on")
            value = bool(value)
        elif self.kind == "colour":
            return parse_colour(value)
        elif self.kind == "choice":
            value = str(value).lower()
            if self.choices and value not in self.choices:
                raise ValueError(f"{self.name} must be one of {', '.join(self.choices)}")
            return value
        elif self.kind == "text":
            return str(value)
        if self.min is not None and value < self.min:
            value = type(value)(self.min)
        if self.max is not None and value > self.max:
            value = type(value)(self.max)
        return value

    def as_dict(self) -> dict:
        d = {"name": self.name, "type": self.kind, "default": self.default, "help": self.help}
        if self.min is not None:
            d["min"] = self.min
        if self.max is not None:
            d["max"] = self.max
        if self.choices:
            d["choices"] = list(self.choices)
        return d


@dataclass
class Ctx:
    width: int
    height: int
    rng: random.Random


Frames = tuple[list[Image.Image], int]


@dataclass
class Effect:
    name: str
    title: str
    description: str
    tags: list[str]
    params: list[Param]
    fn: Callable[..., Frames] = field(repr=False)

    def coerce(self, values: Optional[dict]) -> dict:
        values = dict(values or {})
        out = {}
        for p in self.params:
            out[p.name] = p.coerce(values.pop(p.name, None))
        values.pop("seed", None)
        if values:
            raise ValueError(f"Unknown parameter(s) for {self.name}: {', '.join(sorted(values))}")
        return out

    def render(self, width: int, height: int, params: Optional[dict] = None, seed: int = 1) -> Frames:
        args = self.coerce(params)
        ctx = Ctx(width=width, height=height, rng=random.Random(seed))
        frames, frame_ms = self.fn(ctx, **args)
        return frames, frame_ms

    def as_dict(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description,
                "tags": self.tags, "params": [p.as_dict() for p in self.params]}


REGISTRY: dict[str, Effect] = {}

SPEED = Param("speed", "float", 1.0, "Animation speed (1 = normal)", 0.25, 4.0)


def effect(name: str, title: str, description: str, *, tags: Sequence[str] = (),
           params: Sequence[Param] = ()):
    def decorate(fn):
        sig = inspect.signature(fn)
        missing = [p.name for p in params if p.name not in sig.parameters]
        if missing:
            raise TypeError(f"{name}: function lacks parameters {missing}")
        REGISTRY[name] = Effect(name, title, description, list(tags), list(params), fn)
        return fn
    return decorate


def frame_ms(base: float, speed: float) -> int:
    """Frame time for a given speed, kept within what the panel can show."""
    return int(max(30, min(400, base / max(0.1, speed))))


# ---------------------------------------------------------------------------- helpers

def blank(ctx: Ctx, colour: Colour = (0, 0, 0)) -> Image.Image:
    return Image.new("RGB", (ctx.width, ctx.height), colour)


def plot(px, ctx: Ctx, x: float, y: float, colour: Colour, add: bool = False) -> None:
    xi, yi = int(x), int(y)
    if 0 <= xi < ctx.width and 0 <= yi < ctx.height:
        if add:
            old = px[xi, yi]
            px[xi, yi] = (min(255, old[0] + colour[0]), min(255, old[1] + colour[1]),
                          min(255, old[2] + colour[2]))
        else:
            px[xi, yi] = colour


def crossfade_loop(frames: list[Image.Image], overlap: int) -> list[Image.Image]:
    """Make a stochastic animation loop by blending its tail into its head."""
    overlap = max(1, min(overlap, len(frames) // 2))
    body = frames[:-overlap]
    tail = frames[-overlap:]
    for i in range(overlap):
        t = (i + 1) / (overlap + 1)
        body[i] = Image.blend(tail[i], body[i], t)
    return body


def vertical_gradient(ctx: Ctx, top: Colour, bottom: Colour) -> Image.Image:
    img = blank(ctx)
    px = img.load()
    for y in range(ctx.height):
        c = mix(top, bottom, y / max(1, ctx.height - 1))
        for x in range(ctx.width):
            px[x, y] = c
    return img


@dataclass
class Flake:
    x: float
    y: float
    rate: int        # rows per loop = rate * height
    sway: float
    phase: float
    bright: float


def make_flakes(ctx: Ctx, count: int, max_rate: int = 4) -> list[Flake]:
    flakes = []
    for _ in range(count):
        rate = ctx.rng.randint(1, max_rate)
        flakes.append(Flake(x=ctx.rng.uniform(0, ctx.width), y=ctx.rng.uniform(0, ctx.height),
                            rate=rate, sway=ctx.rng.uniform(0.3, 1.2), phase=ctx.rng.uniform(0, 6.283),
                            bright=0.35 + 0.65 * rate / max_rate))
    return flakes


def draw_flakes(px, ctx: Ctx, flakes: list[Flake], t: float, colour: Colour, wind: float = 0.0) -> None:
    """Draw snow at loop position t (0-1). Each flake falls a whole number of screens per
    loop, so the animation repeats seamlessly."""
    h = ctx.height
    for f in flakes:
        fall = (f.y + f.rate * h * t) % h
        x = f.x + wind * fall + f.sway * math.sin(2 * math.pi * t * f.rate + f.phase)
        plot(px, ctx, x % ctx.width, fall, scale(colour, f.bright))


def twinkle(t: float, period: int, phase: float) -> float:
    """0-1 brightness that repeats ``period`` times per loop."""
    return 0.5 + 0.5 * math.sin(2 * math.pi * (t * period + phase))


def palette_colours(value, default: Sequence[str]) -> list[Colour]:
    return parse_colours(value, [parse_colour(c) for c in default])


def draw_flakes_smooth(img: Image.Image, ctx: Ctx, flakes: list[Flake], t: float, colour: Colour,
                       wind: float = 0.0) -> None:
    """Like draw_flakes, but splits each flake across two rows for sub-pixel motion."""
    px = img.load()
    h = ctx.height
    for f in flakes:
        fall = (f.y + f.rate * h * t) % h
        x = int((f.x + wind * fall + f.sway * math.sin(2 * math.pi * t * f.rate + f.phase)) % ctx.width)
        y0 = int(fall)
        frac = fall - y0
        plot(px, ctx, x, y0, scale(colour, f.bright * (1 - frac)), add=True)
        plot(px, ctx, x, (y0 + 1) % h if y0 + 1 >= h else y0 + 1, scale(colour, f.bright * frac), add=True)


def overlay_text(img: Image.Image, text: str, colour: Colour, outline: Colour = (0, 0, 0),
                 y: Optional[int] = None) -> None:
    """Draw short text centred with a dark outline so it reads over busy backgrounds."""
    if not text:
        return
    from ..render.fonts import SMALL, unifont

    w, h = img.size
    big = unifont()
    lines: list[str]
    if big.width(text) <= w - 2 and big is not SMALL:
        font, lines = big, [text]
    elif SMALL.width(text) <= w - 2:
        font, lines = SMALL, [text]
    else:
        font = SMALL
        words = text.split()
        best = None
        for i in range(1, len(words)):
            a, b = " ".join(words[:i]), " ".join(words[i:])
            widest = max(SMALL.width(a), SMALL.width(b))
            if best is None or widest < best[0]:
                best = (widest, [a, b])
        lines = best[1] if best and best[0] <= w else [text]
    total = font.height * len(lines)
    top = (h - total) // 2 + (1 if font is SMALL and len(lines) == 1 else 0) if y is None else y
    for n, line in enumerate(lines):
        mask = font.mask(line)
        x = (w - mask.width) // 2
        yy = top + n * font.height
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            img.paste(outline, (x + dx, yy + dy), mask)
        img.paste(colour, (x, yy), mask)
