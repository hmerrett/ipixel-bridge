"""What the panel is showing, and how it gets there.

:class:`Display` sits between the API/rotation and the Bluetooth link. It remembers the
current content, brightness and power so it can put everything back after a reconnect, and it
runs the live mode, where frames are pushed as fast as the panel will take them.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from PIL import Image

from . import protocol
from .content import Content, still
from .panel import PanelBusy, PanelError, PanelLink, PanelNotConnected
from .render.encode import to_png
from .state import State

log = logging.getLogger(__name__)

# set_pixel commands go about 30 ms apart (see PanelLink.send_unacked), while a whole picture
# takes about 0.2 s whatever is on it, so beyond this many writes the picture is quicker.
PIXEL_WRITES_MAX = 8


class Display:
    def __init__(self, link: PanelLink, state: State, *, width: int = 0, height: int = 0,
                 orientation: Optional[int] = None):
        self.link = link
        self.state = state
        self._width = width
        self._height = height
        self.orientation = orientation
        self.current: Optional[Content] = None
        self.shown_at: Optional[float] = None
        self.last_error: Optional[str] = None
        self._show_lock = asyncio.Lock()
        # set_pixel drawing: the panel only draws set_pixel in its "fun mode"
        self.fun_mode = False
        self._pixels: Optional[Image.Image] = None     # the drawing, while it is on show
        # live mode
        self._live_frame: Optional[Image.Image] = None
        self._live_event = asyncio.Event()
        self._live_task: Optional[asyncio.Task] = None
        self._live_last_png: Optional[bytes] = None
        self.live_stats = {"frames_in": 0, "frames_sent": 0, "dropped": 0, "fps": 0.0}

    # ------------------------------------------------------------------ geometry

    @property
    def width(self) -> int:
        if self._width:
            return self._width
        return self.link.device.width if self.link.device else 96

    @property
    def height(self) -> int:
        if self._height:
            return self._height
        return self.link.device.height if self.link.device else 16

    # ------------------------------------------------------------------ showing things

    async def show(self, content: Content, *, wait: float = 8.0, remember: bool = True) -> None:
        """Upload content. Raises PanelError if the panel is unavailable.

        ``remember`` saves it as the thing to put back after a restart (not for notifications).
        """
        if content.kind != "live":
            await self.stop_live()
        async with self._show_lock:
            await self._leave_fun_mode(wait)
            messages = content.payload()
            if messages:
                await self.link.send(messages, wait=wait, timeout=self._upload_timeout(content))
            self.current = content
            self.shown_at = time.time()
            if remember:   # notifications are shown but not remembered across restarts
                self.state.update(last_source=content.source if content.source.get("type") != "image" else None)
            self.last_error = None
        log.info("Showing %s (%s, %d bytes)", content.label, content.kind, content.size)

    async def set_brightness(self, level: int) -> None:
        level = max(0, min(100, int(level)))
        await self.link.send(protocol.set_brightness(level), wait=5)
        self.state.update(brightness=level)

    async def set_power(self, on: bool) -> None:
        await self.link.send(protocol.set_power(bool(on)), wait=5)
        self.state.update(power=bool(on))

    async def set_orientation(self, value: int) -> None:
        await self.link.send(protocol.set_orientation(int(value)), wait=5)
        self.orientation = int(value)
        self.state.update(orientation=int(value))

    async def set_pixels(self, pixels: list[tuple[int, int, tuple[int, int, int]]], *,
                         clear: bool = False) -> str:
        """Set individual pixels, on top of what earlier calls drew (or on black, with ``clear``).

        A few changes go as the panel's own set_pixel commands, about 30 ms each, which only
        work in its fun mode; starting fun mode blanks the screen. Anything bigger goes as one
        picture. Returns how it was sent: "set_pixel" or "picture".
        """
        await self.stop_live()
        async with self._show_lock:
            w, h = self.width, self.height
            before = self._drawing()
            after = Image.new("RGB", (w, h)) if clear or before is None else before.copy()
            px = after.load()
            for x, y, rgb in pixels:
                px[x, y] = tuple(rgb)
            lit = [(x, y, px[x, y]) for y in range(h) for x in range(w) if px[x, y] != (0, 0, 0)]
            if self.fun_mode and before is not None:
                old = before.load()
                changed = [(x, y, px[x, y]) for y in range(h) for x in range(w) if px[x, y] != old[x, y]]
                # Starting fun mode again blanks the screen, which can beat turning pixels off.
                restart = len(lit) + 2 < len(changed)
            else:
                changed, restart = lit, True
            writes = len(lit) + 1 + int(self.fun_mode) if restart else len(changed)
            png = to_png(after)
            content = Content("png", "pixels", protocol.upload("png", png), preview=png,
                              source={"type": "pixels"})
            if writes > PIXEL_WRITES_MAX:
                await self._leave_fun_mode()
                await self.link.send(content.payload(), wait=5, timeout=self._upload_timeout(content))
                sent_as = "picture"
            else:
                if restart:
                    await self._leave_fun_mode()
                    await self.link.send(protocol.set_fun_mode(True), wait=5)
                    self.fun_mode = True
                todo = lit if restart else changed
                if todo:
                    await self.link.send_unacked(protocol.set_pixel(x, y, rgb) for x, y, rgb in todo)
                sent_as = "set_pixel"
            self._pixels = after
            self.current = content
            self.shown_at = time.time()
            return sent_as

    def _drawing(self) -> Optional[Image.Image]:
        """The set_pixel drawing, if that is what the panel is showing."""
        if self._pixels is not None and self.current is not None \
                and self.current.source.get("type") == "pixels":
            return self._pixels
        return None

    async def _leave_fun_mode(self, wait: float = 5.0) -> None:
        if self.fun_mode:
            self.fun_mode = False
            await self.link.send(protocol.set_fun_mode(False), wait=wait)

    def _upload_timeout(self, content: Content) -> float:
        return max(self.link.ack_timeout, 2.0 + content.size / 20000)

    async def restore(self) -> None:
        """Called after every (re)connect: put brightness, power and content back."""
        # The panel may still be in fun mode, where nothing else shows. A set_pixel drawing
        # is put back as a picture.
        await self._leave_fun_mode(wait=0)
        brightness = self.state.get("brightness")
        if brightness is not None:
            await self.link.send(protocol.set_brightness(int(brightness)))
        orientation = self.state.get("orientation", self.orientation)
        if orientation is not None and orientation >= 0:
            await self.link.send(protocol.set_orientation(int(orientation)))
        power = self.state.get("power", True)
        await self.link.send(protocol.set_power(bool(power)))
        if not power:
            return
        if self._live_task and not self._live_task.done():
            self._live_last_png = None   # resend the next frame in full
            self._live_event.set()
            return
        if self.current is not None:
            try:
                await self.show(self.current, wait=0, remember=False)
            except PanelError as exc:
                log.warning("Could not restore %s after reconnecting: %s", self.current.label, exc)

    # ------------------------------------------------------------------ live mode

    @property
    def live(self) -> bool:
        return self._live_task is not None and not self._live_task.done()

    def push_frame(self, img: Image.Image) -> None:
        """Queue a frame for live mode. Only the newest frame is kept; older ones are dropped."""
        if img.size != (self.width, self.height):
            img = img.resize((self.width, self.height), Image.Resampling.NEAREST)
        if self._live_frame is not None:
            self.live_stats["dropped"] += 1
        self._live_frame = img.convert("RGB")
        self.live_stats["frames_in"] += 1
        self._live_event.set()
        if not self.live:
            self._live_task = asyncio.create_task(self._live_loop(), name="live-frames")

    async def stop_live(self) -> None:
        task, self._live_task = self._live_task, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._live_frame = None
        self._live_last_png = None

    async def _live_loop(self) -> None:
        sent_times: list[float] = []
        while True:
            await self._live_event.wait()
            self._live_event.clear()
            frame, self._live_frame = self._live_frame, None
            if frame is None:
                continue
            png = to_png(frame)
            if png == self._live_last_png:
                continue
            try:
                await self._leave_fun_mode(wait=0)
            except PanelError:
                pass
            try:
                await self.link.send(protocol.upload("png", png), retries=1, wait=2)
            except PanelBusy:
                self._live_frame = self._live_frame or frame
                self._live_event.set()
                await asyncio.sleep(0.05)
                continue
            except PanelNotConnected:
                self._live_frame = self._live_frame or frame
                await asyncio.sleep(1)
                self._live_event.set()
                continue
            except PanelError as exc:
                log.debug("Live frame failed: %s", exc)
                continue
            self._live_last_png = png
            now = time.monotonic()
            sent_times = [t for t in sent_times if now - t < 3.0] + [now]
            self.live_stats["frames_sent"] += 1
            self.live_stats["fps"] = round(len(sent_times) / 3.0, 1)
            self.current = Content("live", "live frames", preview=png, source={"type": "live"})
            self.shown_at = time.time()

    # ------------------------------------------------------------------ status

    def status(self) -> dict:
        return {
            "width": self.width,
            "height": self.height,
            "brightness": self.state.get("brightness"),
            "power": self.state.get("power", True),
            "orientation": self.state.get("orientation", self.orientation),
            "showing": self.current.describe() if self.current else None,
            "shown_at": self.shown_at,
            "live": self.live,
            "live_stats": self.live_stats if self.live else None,
        }

    def preview(self) -> tuple[bytes, str]:
        if self.current and self.current.preview:
            return self.current.preview, self.current.preview_type
        return to_png(Image.new("RGB", (self.width, self.height))), "image/png"

    def blank(self) -> Content:
        return still(Image.new("RGB", (self.width, self.height)), "blank", {"type": "blank"})
