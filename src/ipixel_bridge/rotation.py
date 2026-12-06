"""The rotation: a playlist of items shown in turn, plus quiet hours and interruptions."""

from __future__ import annotations

import asyncio
import copy
import itertools
import logging
import time
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from . import content as content_mod
from . import protocol
from .aio import wait_event
from .content import Content
from .display import Display
from .panel import PanelError, PanelNotConnected

log = logging.getLogger(__name__)

XMAS_SEASON = ["12-01", "12-26"]

# The countdown is the panel's main job, so the built-in rotation puts two countdown cards
# before every scene. The three kinds of card take turns.
COUNTDOWN_CARDS: list[dict] = [
    {"type": "effect", "name": "countdown", "duration": 15, "title": "Countdown"},
    {"type": "effect", "name": "countdown_phrase", "duration": 10, "full_loop": True, "vary": True,
     "title": "Countdown phrase"},
    {"type": "effect", "name": "countdown", "params": {"icon": "advent"}, "duration": 15,
     "title": "Advent countdown"},
]

# Each entry is one slot in the rotation. The two in the last slot never run on the same day.
SCENES: list[list[dict]] = [
    [{"type": "effect", "name": "snowfall", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "christmas_trees", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "fairy_lights", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "sleigh", "duration": 20, "full_loop": True, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "robin", "duration": 20, "full_loop": True, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "fireplace", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "starry_night", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "marquee", "duration": 20, "between": XMAS_SEASON}],
    [{"type": "effect", "name": "merry_christmas", "duration": 15, "between": ["12-15", "12-26"]},
     {"type": "effect", "name": "fireworks", "duration": 20, "between": ["12-27", "01-02"],
      "params": {"text": "Happy New Year"}}],
]


def with_countdown(slots: list[list[dict]], cards: list[dict], per_slot: int = 2) -> list[dict]:
    """Put ``per_slot`` countdown cards before each slot, taking the cards in turn."""
    deck = itertools.cycle(cards)
    items: list[dict] = []
    for slot in slots:
        items += [copy.deepcopy(next(deck)) for _ in range(per_slot)]
        items += copy.deepcopy(slot)
    return items


DEFAULT_ITEMS: list[dict] = with_countdown(SCENES, COUNTDOWN_CARDS)

ITEM_TYPES = {"effect", "text", "clock", "file"}


def normalise_item(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError("Each rotation item must be an object")
    item = copy.deepcopy(item)
    kind = item.get("type")
    if kind == "countdown":
        kind, item["name"] = "effect", "countdown"
    if kind == "image":
        kind = "file"
    if kind not in ITEM_TYPES:
        raise ValueError(f"Unknown item type {kind!r} (effect, text, clock or file)")
    item["type"] = kind
    if kind == "effect":
        from .effects import get_effect
        fx = get_effect(item.get("name", ""))
        fx.coerce(item.get("params"))   # validate now rather than at 3am
    if kind == "text" and not str(item.get("text", "")).strip():
        raise ValueError("A text item needs some text")
    if kind == "file" and not item.get("path"):
        raise ValueError("A file item needs a path")
    item["duration"] = max(3.0, float(item.get("duration", 20)))
    item.setdefault("enabled", True)
    for key in ("between", "hours"):
        if key in item and item[key] is not None:
            if not (isinstance(item[key], (list, tuple)) and len(item[key]) == 2):
                raise ValueError(f"'{key}' must be a pair like [\"12-01\", \"12-24\"]")
            item[key] = [str(v) for v in item[key]]
    return item


def _in_range(value: str, start: str, end: str) -> bool:
    return start <= value <= end if start <= end else (value >= start or value <= end)


def item_active(item: dict, now: datetime) -> bool:
    if not item.get("enabled", True):
        return False
    if item.get("between"):
        start, end = item["between"]
        if not _in_range(now.strftime("%m-%d"), start, end):
            return False
    if item.get("hours"):
        start, end = item["hours"]
        if not _in_range(now.strftime("%H:%M"), start, end):
            return False
    return True


def item_title(item: dict) -> str:
    if item.get("title"):
        return item["title"]
    if item["type"] == "effect":
        return item.get("name", "effect")
    if item["type"] == "text":
        return f"text: {item.get('text', '')[:30]}"
    if item["type"] == "file":
        return item.get("path", "file").rsplit("/", 1)[-1]
    return item["type"]


class Rotation:
    def __init__(self, display: Display, *, items: Optional[list[dict]] = None, enabled: bool = True,
                 timezone: str = "Europe/London", media_dir=None, night: Optional[dict] = None,
                 manual_hold: float = 300, max_gif_bytes: int = content_mod.MAX_GIF_BYTES):
        self.display = display
        self.tz = ZoneInfo(timezone)
        self.media_dir = media_dir
        self.night_cfg = night or {"enabled": False}
        self.manual_hold = manual_hold
        self.max_gif_bytes = max_gif_bytes
        # The configured items (or the built-in rotation), checked now so mistakes show at start-up.
        self.base_items = [normalise_item(i) for i in (items or DEFAULT_ITEMS)]
        saved = display.state.get("rotation_items")
        self.items = self._saved_items(saved) if saved is not None else copy.deepcopy(self.base_items)
        saved_enabled = display.state.get("rotation_enabled")
        self.mode = "running" if (enabled if saved_enabled is None else saved_enabled) else "stopped"
        self.hold_until: Optional[float] = None
        self.index = -1
        self.current: Optional[dict] = None
        self.errors: dict[str, str] = {}
        self._seq = 0
        self._wake = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._interrupt_task: Optional[asyncio.Task] = None
        self._before_interrupt: Optional[tuple[str, Optional[float], Optional[Content]]] = None
        self._night_on = False
        self._night_connects = -1
        self._night_saved_brightness: Optional[int] = None

    # ------------------------------------------------------------------ control

    def start_task(self) -> asyncio.Task:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="rotation")
        return self._task

    async def close(self) -> None:
        for task in (self._task, self._interrupt_task):
            if task:
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

    def _poke(self) -> None:
        self._wake.set()

    def start(self) -> None:
        self.mode = "running"
        self.hold_until = None
        self.display.state.update(rotation_enabled=True)
        self._poke()

    def stop(self) -> None:
        self.mode = "stopped"
        self.hold_until = None
        self.current = None
        self.display.state.update(rotation_enabled=False)
        self._poke()

    def pause(self, seconds: Optional[float] = None) -> None:
        """Pause for ``seconds`` (None or 0 = until resumed). A stopped rotation stays stopped."""
        if self.mode == "stopped":
            return
        self.mode = "paused"
        self.hold_until = time.time() + seconds if seconds else None
        self._poke()

    def hold_for_manual(self, hold: Optional[float] = None) -> None:
        """Something was pushed by hand: give it the screen for a while."""
        self._cancel_interrupt()
        seconds = self.manual_hold if hold is None else hold
        if seconds < 0:
            self.stop()
        else:
            self.pause(seconds)

    def resume(self) -> None:
        if self.mode != "stopped":
            self.mode = "running"
            self.hold_until = None
            self._poke()

    def next(self) -> None:
        if self.mode == "stopped":
            self.mode = "running"
            self.display.state.update(rotation_enabled=True)
        self.mode = "running" if self.mode == "paused" else self.mode
        self.hold_until = None
        self._poke()

    def _saved_items(self, saved: list) -> list[dict]:
        """Items saved through the API. Any that no longer work (an effect that has since been
        removed, say) are skipped, so an upgrade cannot stop the service starting."""
        items = []
        for item in saved:
            try:
                items.append(normalise_item(item))
            except (ValueError, KeyError, TypeError) as exc:
                log.warning("Skipping a saved rotation item that no longer works (%s): %s",
                            exc.args[0] if exc.args else exc, item)
        if saved and not items:
            log.warning("None of the saved rotation items work any more; using the configured (or built-in) rotation")
            return copy.deepcopy(self.base_items)
        return items

    def set_items(self, items: list[dict]) -> None:
        self.items = [normalise_item(i) for i in items]
        self.display.state.update(rotation_items=self.items)
        self.index = -1
        self._poke()

    def reset_items(self) -> None:
        self.items = copy.deepcopy(self.base_items)
        self.display.state.update(rotation_items=None)
        self.index = -1
        self._poke()

    # ------------------------------------------------------------------ interruptions

    def _cancel_interrupt(self) -> None:
        if self._interrupt_task and not self._interrupt_task.done():
            self._interrupt_task.cancel()
        self._interrupt_task = None
        self._before_interrupt = None

    async def interrupt(self, content: Content, duration: float) -> None:
        """Show something briefly (a notification), then carry on as before."""
        if self._before_interrupt is None:
            self._before_interrupt = (self.mode, self.hold_until, self.display.current)
        if self._interrupt_task and not self._interrupt_task.done():
            self._interrupt_task.cancel()
        if self.mode != "stopped":
            self.mode, self.hold_until = "paused", None
        await self.display.show(content, wait=5, remember=False)
        self._interrupt_task = asyncio.create_task(self._end_interrupt(duration), name="interrupt")

    async def _end_interrupt(self, duration: float) -> None:
        await asyncio.sleep(duration)
        before, self._before_interrupt = self._before_interrupt, None
        if before is None:
            return
        mode, hold_until, previous = before
        if mode == "running":
            self.mode, self.hold_until = "running", None
            self._poke()
            return
        self.mode, self.hold_until = mode, hold_until
        if previous is not None:
            try:
                await self.display.show(previous, wait=5)
            except PanelError as exc:
                log.warning("Could not put back %s after a notification: %s", previous.label, exc)

    # ------------------------------------------------------------------ night

    def _now(self) -> datetime:
        return datetime.now(self.tz)

    def night_active(self, now: Optional[datetime] = None) -> bool:
        cfg = self.night_cfg
        if not cfg.get("enabled"):
            return False
        now = now or self._now()
        return _in_range(now.strftime("%H:%M"), str(cfg.get("start", "23:30")), str(cfg.get("end", "07:00")))

    async def _apply_night(self) -> None:
        if not self.display.link.connected:
            return
        active = self.night_active()
        connects = self.display.link.stats.connects
        if active == self._night_on and (not active or connects == self._night_connects):
            return
        mode = self.night_cfg.get("mode", "off")
        try:
            if active:
                log.info("Quiet hours: %s", "switching off" if mode == "off" else "dimming")
                if mode == "off":
                    await self.display.link.send(protocol.set_power(False))
                else:
                    await self.display.link.send(protocol.set_brightness(int(self.night_cfg.get("brightness", 5))))
            elif self._night_on:
                log.info("Quiet hours over")
                if mode == "off":
                    await self.display.link.send(protocol.set_power(bool(self.display.state.get("power", True))))
                else:
                    level = self.display.state.get("brightness")
                    if level is not None:
                        await self.display.link.send(protocol.set_brightness(int(level)))
            self._night_on = active
            self._night_connects = connects
        except PanelError as exc:
            log.warning("Quiet hours change failed: %s", exc)

    # ------------------------------------------------------------------ main loop

    async def _wait(self, seconds: float) -> None:
        self._wake.clear()
        await wait_event(self._wake, max(0.0, seconds))

    def _running(self) -> bool:
        if self.mode == "paused" and self.hold_until and time.time() >= self.hold_until:
            self.mode, self.hold_until = "running", None
        return self.mode == "running"

    def _next_item(self) -> Optional[dict]:
        now = self._now()
        for _ in range(len(self.items)):
            self.index = (self.index + 1) % len(self.items)
            item = self.items[self.index]
            if item_active(item, now):
                return item
        return None

    def render_item(self, item: dict) -> Content:
        w, h = self.display.width, self.display.height
        kind = item["type"]
        if kind == "effect":
            seed = self._seq if item.get("vary") else int(item.get("seed", 1))
            return content_mod.effect(item["name"], item.get("params"), w, h, seed=seed)
        if kind == "text":
            return content_mod.native_text(item["text"], colour=item.get("colour", "#ffffff"),
                                           background=item.get("background"),
                                           animation=item.get("animation", "scroll_left"),
                                           speed=item.get("speed", 80), rainbow=item.get("rainbow", 0),
                                           width=w, height=h)
        if kind == "clock":
            return content_mod.clock(int(item.get("style", 1)), bool(item.get("show_date", True)),
                                     bool(item.get("format_24", True)), w, h)
        if kind == "file":
            from pathlib import Path
            path = Path(item["path"])
            if not path.is_absolute() and self.media_dir:
                path = Path(self.media_dir) / path
            return content_mod.from_source({"type": "file", "path": str(path), "fit": item.get("fit", "contain"),
                                            "label": item.get("title")}, w, h)
        raise ValueError(f"Unknown item type {kind}")

    async def run(self) -> None:
        while True:
            try:
                await self._apply_night()
                night_off = self._night_on and self.night_cfg.get("mode", "off") == "off"
                switched_off = not self.display.state.get("power", True)   # nothing to show it on
                if night_off or switched_off or not self._running() or not self.items:
                    if self.mode != "running" or switched_off:
                        self.current = None
                    await self._wait(15 if night_off or switched_off else 5)
                    continue
                if not self.display.link.connected:
                    await self._wait(2)
                    continue
                item = self._next_item()
                if item is None:
                    self.current = None
                    await self._wait(10)
                    continue
                self._seq += 1
                title = item_title(item)
                try:
                    content = await asyncio.to_thread(self.render_item, item)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Skipping %s: %s", title, exc)
                    self.errors[title] = str(exc)
                    await self._wait(1)
                    continue
                if not self._running():
                    continue
                try:
                    await self.display.show(content, wait=10)
                except PanelNotConnected:
                    self.index -= 1
                    await self._wait(2)
                    continue
                except PanelError as exc:
                    log.warning("Could not show %s: %s", title, exc)
                    self.errors[title] = str(exc)
                    await self._wait(2)
                    continue
                self.errors.pop(title, None)
                duration = float(item["duration"])
                if item.get("full_loop") and content.loop_seconds:
                    loops = max(1, -(-duration // content.loop_seconds))
                    duration = loops * content.loop_seconds
                self.current = {"index": self.index, "title": title, "started": time.time(),
                                "until": time.time() + duration}
                await self._wait(duration)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Rotation loop error")
                await asyncio.sleep(5)

    def status(self) -> dict:
        self._running()
        return {
            "mode": self.mode,
            "hold_until": self.hold_until,
            "current": self.current,
            "night": {"enabled": bool(self.night_cfg.get("enabled")), "active": self._night_on,
                      "start": self.night_cfg.get("start"), "end": self.night_cfg.get("end"),
                      "mode": self.night_cfg.get("mode")},
            "items": [{**i, "active_now": item_active(i, self._now())} for i in self.items],
            "errors": self.errors,
        }
