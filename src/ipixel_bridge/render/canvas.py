"""Colour parsing and drawing helpers shared by the renderers and effects."""

from __future__ import annotations

import colorsys
import math
from typing import Callable, Iterable, Optional, Sequence, Union

from PIL import Image

from .fonts import Font

Colour = tuple[int, int, int]
ColourLike = Union[str, Sequence[int]]

NAMED_COLOURS: dict[str, Colour] = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "warm white": (255, 180, 90),
    "warmwhite": (255, 180, 90),
    "red": (255, 0, 0),
    "dark red": (130, 0, 0),
    "green": (0, 200, 0),
    "dark green": (0, 90, 20),
    "blue": (0, 60, 255),
    "ice": (140, 200, 255),
    "cyan": (0, 220, 220),
    "gold": (255, 180, 0),
    "yellow": (255, 230, 0),
    "orange": (255, 100, 0),
    "pink": (255, 70, 150),
    "purple": (150, 0, 220),
    "magenta": (230, 0, 200),
    "silver": (170, 170, 190),
    "grey": (100, 100, 100),
    "gray": (100, 100, 100),
    "brown": (130, 70, 20),
    "navy": (0, 0, 60),
}


def parse_colour(value: Optional[ColourLike], default: Colour = (255, 255, 255)) -> Colour:
    """Accept '#rrggbb', 'rrggbb', '#rgb', a colour name or an (r, g, b) sequence."""
    if value is None or value == "":
        return default
    if isinstance(value, (list, tuple)):
        r, g, b = (max(0, min(255, int(v))) for v in value[:3])
        return (r, g, b)
    text = str(value).strip().lower()
    if text in NAMED_COLOURS:
        return NAMED_COLOURS[text]
    text = text.lstrip("#")
    if len(text) == 3:
        text = "".join(c * 2 for c in text)
    if len(text) != 6:
        raise ValueError(f"Not a colour: {value!r}")
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        raise ValueError(f"Not a colour: {value!r}") from None


def parse_colours(values: Union[None, str, Iterable[ColourLike]], default: Sequence[Colour]) -> list[Colour]:
    if values is None or values == "" or values == []:
        return list(default)
    if isinstance(values, str):
        values = [v for v in values.replace(";", ",").split(",") if v.strip()]
    return [parse_colour(v) for v in values]


def hex_colour(colour: Colour) -> str:
    return "#%02x%02x%02x" % colour


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> Colour:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (int(r * 255), int(g * 255), int(b * 255))


def scale(colour: Colour, factor: float) -> Colour:
    factor = max(0.0, factor)
    return tuple(max(0, min(255, int(c * factor))) for c in colour)  # type: ignore[return-value]


def mix(a: Colour, b: Colour, t: float) -> Colour:
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def add(a: Colour, b: Colour) -> Colour:
    return tuple(min(255, a[i] + b[i]) for i in range(3))  # type: ignore[return-value]


def gradient(colours: Sequence[Colour], t: float) -> Colour:
    """Sample a looping gradient through ``colours`` at position t (0-1)."""
    if len(colours) == 1:
        return colours[0]
    t = (t % 1.0) * len(colours)
    i = int(t)
    return mix(colours[i % len(colours)], colours[(i + 1) % len(colours)], t - i)


def wave(t: float) -> float:
    """0..1..0 over one period, smooth."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * t)


def canvas(width: int, height: int, background: Colour = (0, 0, 0)) -> Image.Image:
    return Image.new("RGB", (width, height), background)


def text_mask(font: Font, text: str) -> Image.Image:
    return font.mask(text)


def draw_text(img: Image.Image, font: Font, text: str, x: int, y: int,
              colour: Union[Colour, Callable[[int, int], Colour]] = (255, 255, 255),
              shadow: Optional[Colour] = None) -> int:
    """Draw text at (x, y); ``colour`` may be a function of (x, y) for fills. Returns width."""
    mask = font.mask(text)
    if shadow is not None:
        img.paste(shadow, (x + 1, y + 1), mask)
    if callable(colour):
        fill = Image.new("RGB", mask.size)
        fpx = fill.load()
        for yy in range(mask.size[1]):
            for xx in range(mask.size[0]):
                fpx[xx, yy] = colour(x + xx, y + yy)
        img.paste(fill, (x, y), mask)
    else:
        img.paste(colour, (x, y), mask)
    return mask.size[0]


def centred_x(width: int, font: Font, text: str) -> int:
    return max(0, (width - font.width(text)) // 2)


def fit_image(img: Image.Image, width: int, height: int, mode: str = "contain",
              background: Colour = (0, 0, 0), resample: Optional[str] = None) -> Image.Image:
    """Resize to the panel. Modes: contain (letterbox), cover (crop), stretch."""
    img = flatten(img, background)
    if img.size == (width, height):
        return img
    if resample is None:
        resample = "nearest" if img.width <= width and img.height <= height else "lanczos"
    method = {"nearest": Image.Resampling.NEAREST, "lanczos": Image.Resampling.LANCZOS,
              "box": Image.Resampling.BOX, "bilinear": Image.Resampling.BILINEAR}[resample]
    if mode == "stretch":
        return img.resize((width, height), method)
    ratio = (max if mode == "cover" else min)(width / img.width, height / img.height)
    size = (max(1, round(img.width * ratio)), max(1, round(img.height * ratio)))
    resized = img.resize(size, method)
    out = Image.new("RGB", (width, height), background)
    out.paste(resized, ((width - size[0]) // 2, (height - size[1]) // 2))
    return out


def flatten(img: Image.Image, background: Colour = (0, 0, 0)) -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (*background, 255))
        return Image.alpha_composite(base, rgba).convert("RGB")
    return img.convert("RGB")
