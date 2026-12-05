"""Christmas (and New Year) countdowns."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

from ..render import sprites
from ..render.canvas import Colour, mix, parse_colour, scale
from ..render.fonts import BOLD, SMALL, unifont
from .base import (SPEED, Param, blank, draw_flakes_smooth, effect, frame_ms, make_flakes, plot,
                   twinkle)

TIMEZONE = "Europe/London"   # replaced from the config at start-up

# Phrases from the christmas-wled script; {N} is the number of days.
PHRASES = [
    "{N} days until Christmas. Behave yourself. Santa is watching.",
    "Brace yourself. Christmas arrives in {N} days.",
    "{N} days until Santa squeezes down your chimney, Matron.",
    "Stockings get filled in {N} days.",
    "{N} days until Christmas. Die Hard at the ready!",
    "{N} sleeps before Santa comes!",
    "Expect turkey-related flatulence in {N} days.",
    "Expect spout-related flatulence in {N} days.",
    "Santa is loading the sleigh. ETA {N} days.",
    "Official Christmas countdown: {N} days.",
    "Approaching Christmas in {N} days. Hold tight.",
    "{N} days until Christmas.",
    "{N} nights until Christmas.",
    "{N} sleeps until Father Christmas does his rounds.",
    "{N} sleeps until the mince pies mysteriously vanish.",
    "{N} sleeps until Christmas.",
    "{N} sleeps until Christmas mayhem commences.",
    "{N} sleeps until the Christmas in-law invasion.",
    "Christmas in {N} days.",
    "{N} days until Santa judges your life choices.",
    "Only {N} sleeps until Christmas.",
    "Just {N} sleeps until Father Christmas does his rounds.",
    "{N} sleeps until mince pie day.",
    "{N} sleeps until Christmas chaos begins.",
    "{N} sleeps until the big day.",
    "{N} nights until Christmas. Brace yourself.",
]

NEW_YEAR_PHRASES = [
    "{N} sleeps until New Year.",
    "{N} days left of the year. Make them count.",
    "New Year in {N} days. Find your party hat.",
]

_SINGULAR = re.compile(r"\b1 (sleep|day|night)s\b")


def today(tz: Optional[str] = None) -> date:
    return datetime.now(ZoneInfo(tz or TIMEZONE)).date()


def parse_day(value: str) -> date:
    return date.fromisoformat(value) if value else today()


def next_christmas(day: date) -> date:
    xmas = date(day.year, 12, 25)
    return xmas if day <= xmas else date(day.year + 1, 12, 25)


def days_until_christmas(day: date) -> int:
    return (next_christmas(day) - day).days


def occasion(day: date, target: str = "auto") -> tuple[str, int]:
    """What to count down to: ('christmas', n), ('new_year', n) or a greeting with n=0."""
    if target == "new_year" or (target == "auto" and day.month == 12 and day.day > 25) \
            or (target == "auto" and day.month == 1 and day.day == 1):
        new_year = day if (day.month, day.day) == (1, 1) else date(day.year + 1, 1, 1)
        n = (new_year - day).days
        return ("new_year", n) if n > 0 else ("happy_new_year", 0)
    n = days_until_christmas(day)
    return ("christmas", n) if n > 0 else ("christmas_day", 0)


def phrase_for(n: int, rng, phrases=None, new_year: bool = False) -> str:
    pool = phrases or (NEW_YEAR_PHRASES if new_year else PHRASES)
    text = rng.choice(pool).replace("{N}", str(n))
    return _SINGULAR.sub(r"1 \1", text)


ADVENT = ["star", "tree", "snowman", "present", "bauble", "candy_cane", "holly", "bell", "robin",
          "pudding", "stocking", "gingerbread", "snowflake", "santa_hat", "cracker", "reindeer",
          "candle", "wreath", "mitten", "moon", "house", "small_tree", "sleigh", "star"]

GOLD: Colour = (255, 180, 0)
RED: Colour = (230, 25, 25)
WHITE: Colour = (255, 255, 255)


def _icon(name: str, day: date) -> sprites.Sprite:
    if name == "advent":
        return sprites.ICONS[ADVENT[(day.day - 1) % len(ADVENT)]] if day.month == 12 else sprites.TREE
    return sprites.ICONS.get(name, sprites.TREE)


def _wording(kind: str, n: int, unit: str, avail: int) -> tuple[str, str]:
    noun = {"sleeps": "sleep", "days": "day", "nights": "night"}.get(unit, unit)
    if n != 1:
        noun = unit
    place = "Christmas" if kind == "christmas" else "New Year"
    for a, b in ((noun, f"until {place}"), (f"{noun} until", place), (noun, f"to {place}"), (noun, "to go")):
        if SMALL.width(a) <= avail and SMALL.width(b) <= avail:
            return a, b
    return noun, "to go"


@effect("countdown", "Christmas countdown",
        "A twinkling tree, the number of sleeps left and 'until Christmas'. After Christmas it "
        "counts down to New Year.",
        tags=["christmas", "countdown"],
        params=[SPEED,
                Param("target", "choice", "auto", "auto, christmas or new_year", choices=["auto", "christmas", "new_year"]),
                Param("unit", "choice", "sleeps", "Word under the number", choices=["sleeps", "days", "nights"]),
                Param("icon", "text", "tree", "Sprite on the left (tree, snowman, robin...) or 'advent' for a new one each day"),
                Param("number_colour", "colour", "#ffb400", "Colour of the number"),
                Param("text_colour", "colour", "#ffffff", "Colour of the first line"),
                Param("accent_colour", "colour", "#e61919", "Colour of the second line"),
                Param("snow", "bool", True, "Falling snow behind"),
                Param("date", "text", "", "Pretend today is this date (YYYY-MM-DD)")])
def countdown(ctx, speed, target, unit, icon, number_colour, text_colour, accent_colour, snow, date):
    day = parse_day(date)
    kind, n = occasion(day, target)
    w, h = ctx.width, ctx.height
    sprite = _icon(icon if kind in ("christmas", "christmas_day") else "star", day)
    lights = sprite.lights()
    light_params = [(ctx.rng.choice((1, 2, 3)), ctx.rng.random(),
                     [(255, 20, 20), (255, 200, 0), (40, 90, 255), (255, 255, 255), (255, 40, 200)][i % 5])
                    for i in range(len(lights))]
    icon_x = 1
    icon_y = (h - sprite.height) // 2
    left = icon_x + sprite.width + 3
    flakes = make_flakes(ctx, 18 if snow else 0, max_rate=2)

    if kind in ("christmas_day", "happy_new_year"):
        lines = ("Merry", "Christmas!") if kind == "christmas_day" else ("Happy", "New Year!")
        number = None
    else:
        number = str(n)
        num_w = BOLD.width(number)
        lines = _wording(kind, n, unit, w - (left + num_w + 3))
    loop = 48
    frames = []
    for f in range(loop):
        t = f / loop
        img = blank(ctx, (0, 3, 14))
        if snow:
            draw_flakes_smooth(img, ctx, flakes, t, (70, 80, 110), 0.2)
        sprite.draw(img, icon_x, icon_y, lights={})
        px = img.load()
        for (lx, ly, _), (period, phase, colour) in zip(lights, light_params):
            plot(px, ctx, icon_x + lx, icon_y + ly, scale(colour, 0.2 + 0.8 * twinkle(t, period, phase) ** 2))
        if sprite is sprites.TREE:
            glint = twinkle(t, 1, 0.1) ** 6
            sx = icon_x + sprite.width // 2
            plot(px, ctx, sx, icon_y + 1, mix(GOLD, (255, 255, 230), glint))
        x = left
        if number is not None:
            mask = BOLD.mask(number)
            # a slow shine across the digits
            shine_x = (t * 3 % 1.0) * (mask.width + 12) - 6
            fill = img.copy()
            fpx = fill.load()
            for yy in range(mask.height):
                for xx in range(mask.width):
                    d = abs(xx - shine_x - (mask.height - yy) * 0.4)
                    fpx[x + xx, 2 + yy] = mix(number_colour, (255, 250, 220), max(0.0, 1 - d / 2.5) * 0.8)
            img.paste(fill.crop((x, 2, x + mask.width, 2 + mask.height)), (x, 2), mask)
            x += mask.width + 3
        avail = w - x
        for row, (text, colour) in enumerate(((lines[0], text_colour), (lines[1], accent_colour))):
            mask = SMALL.mask(text)
            tx = x + max(0, (avail - mask.width) // 2) if number is None else x
            img.paste(colour, (tx, row * 8), mask)
        frames.append(img)
    return frames, frame_ms(90, speed)


@effect("countdown_phrase", "Countdown phrase",
        "One of the cheeky countdown phrases, scrolling past with the number filled in.",
        tags=["christmas", "countdown", "text"],
        params=[SPEED,
                Param("target", "choice", "auto", "auto, christmas or new_year", choices=["auto", "christmas", "new_year"]),
                Param("phrase", "text", "", "Use this phrase instead of a random one ({N} is the number)"),
                Param("colour", "text", "", "Text colour (blank picks a festive one)"),
                Param("snow", "bool", False, "Falling snow behind (makes a bigger file)"),
                Param("step", "int", 1, "Pixels moved per frame", 1, 3),
                Param("date", "text", "", "Pretend today is this date (YYYY-MM-DD)")])
def countdown_phrase(ctx, speed, target, phrase, colour, snow, step, date):
    day = parse_day(date)
    kind, n = occasion(day, target)
    if kind == "christmas_day":
        text = "Merry Christmas!"
    elif kind == "happy_new_year":
        text = "Happy New Year!"
    elif phrase:
        text = _SINGULAR.sub(r"1 \1", phrase.replace("{N}", str(n)))
    else:
        text = phrase_for(n, ctx.rng, new_year=(kind == "new_year"))
    festive = [(255, 40, 40), (40, 220, 60), (255, 190, 0), (140, 200, 255), (255, 255, 255)]
    fill = parse_colour(colour) if colour else ctx.rng.choice(festive)
    font = unifont()
    mask = font.mask(text)
    w, h = ctx.width, ctx.height
    y = (h - mask.height) // 2
    travel = mask.width + w
    loop = max(1, travel // step)
    flakes = make_flakes(ctx, 20 if snow else 0, max_rate=2)
    frames = []
    for f in range(loop):
        img = blank(ctx)
        if snow:
            draw_flakes_smooth(img, ctx, flakes, f / loop, (60, 70, 100), 0.2)
        img.paste(fill, (w - f * step, y), mask)
        frames.append(img)
    return frames, frame_ms(40 * step, speed)
