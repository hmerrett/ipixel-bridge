"""Content: something the panel can show, already turned into protocol messages.

Everything shown goes through :class:`Content`, which keeps the messages, a preview image for
the web page and a description of where it came from (so it can be re-rendered later).
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from PIL import Image, ImageSequence

from . import protocol
from .effects import get_effect
from .effects import countdown as countdown_fx
from .render.canvas import fit_image, parse_colour
from .render.encode import to_gif, to_png
from .render.fonts import unifont

MAX_GIF_BYTES = 200 * 1024


@dataclass
class Content:
    kind: str                                   # png, gif, text, clock, live
    label: str
    messages: list[bytes] = field(default_factory=list, repr=False)
    build: Optional[Callable[[], list[bytes]]] = field(default=None, repr=False)
    preview: Optional[bytes] = field(default=None, repr=False)
    preview_type: str = "image/png"
    loop_seconds: Optional[float] = None
    frames: int = 1
    source: dict = field(default_factory=dict)

    def payload(self) -> list[bytes]:
        return self.build() if self.build else self.messages

    @property
    def size(self) -> int:
        return sum(len(m) for m in self.messages)

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "frames": self.frames,
                "loop_seconds": self.loop_seconds, "bytes": self.size or None, "source": self.source}


def _fingerprint(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


class RenderCache:
    """A small thread-safe LRU of rendered effects (rendering is the slow part on a Pi)."""

    def __init__(self, size: int = 48):
        self.size = size
        self._items: OrderedDict[str, Content] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Content]:
        with self._lock:
            item = self._items.get(key)
            if item is not None:
                self._items.move_to_end(key)
            return item

    def put(self, key: str, value: Content) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)


CACHE = RenderCache()


def _shrink_gif(frames: list[Image.Image], durations: list[int], limit: int) -> bytes:
    """Encode, dropping every other frame (and doubling its time) until under ``limit``."""
    data = to_gif(frames, durations)
    while len(data) > limit and len(frames) > 2:
        frames = frames[::2]
        durations = [d * 2 for d in durations[::2]]
        data = to_gif(frames, durations)
    return data


def from_frames(frames: list[Image.Image], durations, label: str, source: Optional[dict] = None,
                max_bytes: Optional[int] = None) -> Content:
    max_bytes = max_bytes or MAX_GIF_BYTES
    if isinstance(durations, int):
        durations = [durations] * len(frames)
    if len(frames) == 1:
        png = to_png(frames[0])
        return Content("png", label, protocol.upload("png", png), preview=png, source=source or {})
    gif = _shrink_gif(list(frames), list(durations), max_bytes)
    return Content("gif", label, protocol.upload("gif", gif), preview=gif, preview_type="image/gif",
                   loop_seconds=sum(durations) / 1000, frames=len(frames), source=source or {})


def still(img: Image.Image, label: str, source: Optional[dict] = None) -> Content:
    return from_frames([img], 1000, label, source)


def from_image_bytes(data: bytes, width: int, height: int, *, fit: str = "contain",
                     background: str = "#000000", label: str = "image",
                     source: Optional[dict] = None, max_bytes: Optional[int] = None) -> Content:
    """Any image Pillow can open (PNG, JPEG, GIF, WebP...) scaled to the panel."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Could not read the image: {exc}") from None
    bg = parse_colour(background, (0, 0, 0))
    n = getattr(img, "n_frames", 1)
    source = source or {"type": "image"}
    if n <= 1:
        return still(fit_image(img, width, height, fit, bg), label, source)
    frames, durations = [], []
    for frame in ImageSequence.Iterator(img):
        frames.append(fit_image(frame.convert("RGBA"), width, height, fit, bg))
        durations.append(int(frame.info.get("duration", img.info.get("duration", 100)) or 100))
    return from_frames(frames, durations, label, source, max_bytes)


def effect(name: str, params: Optional[dict], width: int, height: int, *, seed: int = 1,
           use_cache: bool = True) -> Content:
    fx = get_effect(name)
    params = dict(params or {})
    seed = int(params.pop("seed", seed))
    dated = "countdown" in fx.tags
    day = countdown_fx.today().isoformat() if dated and not params.get("date") else None
    key = _fingerprint(name, params, width, height, seed, day)
    if use_cache:
        hit = CACHE.get(key)
        if hit is not None:
            return hit
    frames, frame_ms = fx.render(width, height, params, seed=seed)
    content = from_frames(frames, frame_ms, fx.title,
                          {"type": "effect", "name": name, "params": params, "seed": seed})
    CACHE.put(key, content)
    return content


def text_preview(text: str, colour: str, background: Optional[str], width: int, height: int) -> bytes:
    font = unifont()
    img = Image.new("RGB", (width, height), parse_colour(background, (0, 0, 0)))
    mask = font.mask(text)
    x = max(0, (width - mask.width) // 2) if mask.width <= width else 0
    img.paste(parse_colour(colour), (x, (height - mask.height) // 2), mask)
    return to_png(img)


ANIMATIONS = ["static", "scroll_left", "scroll_right", "blink", "fade", "snowflake"]


def native_text(text: str, *, colour: str = "#ffffff", background: Optional[str] = None,
                animation: str = "scroll_left", speed: int = 80, rainbow: int = 0,
                width: int = 96, height: int = 16) -> Content:
    """Text drawn and animated by the panel itself: tiny upload, smooth scrolling."""
    if not text or not text.strip():
        raise ValueError("Text is empty")
    if animation not in ANIMATIONS:
        raise ValueError(f"animation must be one of {', '.join(ANIMATIONS)}")
    colour_hex = "%02x%02x%02x" % parse_colour(colour)
    bg_hex = "%02x%02x%02x" % parse_colour(background) if background else None
    messages = protocol.text_upload(text, colour=colour_hex, background=bg_hex, animation=animation,
                                    speed=int(speed), rainbow=int(rainbow), width=width, height=height)
    return Content("text", f"text: {text[:40]}", messages,
                   preview=text_preview(text, colour, background, width, height),
                   source={"type": "text", "text": text, "colour": colour, "background": background,
                           "animation": animation, "speed": speed, "rainbow": rainbow})


def clock(style: int = 1, show_date: bool = True, format_24: bool = True,
          width: int = 96, height: int = 16) -> Content:
    """The panel's built-in clock. The message carries today's date, so build it when sent."""
    def build() -> list[bytes]:
        now = datetime.now(countdown_fx.ZoneInfo(countdown_fx.TIMEZONE))
        return [protocol.set_time(now), protocol.clock_mode(style, show_date, format_24, now)]

    preview = Image.new("RGB", (width, height))
    from .render.fonts import SMALL
    now = datetime.now(countdown_fx.ZoneInfo(countdown_fx.TIMEZONE))
    label = now.strftime("%H:%M" if format_24 else "%I:%M %p")
    preview.paste((255, 255, 255), ((width - SMALL.width(label)) // 2, 4), SMALL.mask(label))
    return Content("clock", f"clock style {style}", build=build, preview=to_png(preview),
                   source={"type": "clock", "style": style, "show_date": show_date, "format_24": format_24})


def from_source(source: dict, width: int, height: int, seed: int = 1) -> Content:
    """Rebuild content from the description saved in Content.source."""
    kind = source.get("type")
    if kind == "effect":
        return effect(source["name"], source.get("params"), width, height, seed=source.get("seed", seed))
    if kind == "text":
        return native_text(source["text"], colour=source.get("colour", "#ffffff"),
                           background=source.get("background"),
                           animation=source.get("animation", "scroll_left"),
                           speed=source.get("speed", 80), rainbow=source.get("rainbow", 0),
                           width=width, height=height)
    if kind == "clock":
        return clock(source.get("style", 1), source.get("show_date", True), source.get("format_24", True),
                     width, height)
    if kind == "file":
        with open(source["path"], "rb") as fh:
            return from_image_bytes(fh.read(), width, height, fit=source.get("fit", "contain"),
                                    label=source.get("label") or source["path"].rsplit("/", 1)[-1],
                                    source=source)
    raise ValueError(f"Cannot rebuild content of type {kind!r}")
