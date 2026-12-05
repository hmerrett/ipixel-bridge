"""Realtime UDP input, so WLED-compatible senders (xLights, LedFx, Hyperion...) can drive the panel.

Supported: DDP (port 4048) and WLED's own realtime UDP protocols WARLS, DRGB and DNRGB
(port 21324). Pixels are mapped row by row from the top-left. Frames go through the live
mode, which tops out at about 5-6 frames a second on these panels.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from PIL import Image

log = logging.getLogger(__name__)


class FrameBuffer:
    def __init__(self, width: int, height: int, serpentine: bool = False):
        self.width, self.height, self.serpentine = width, height, serpentine
        self.data = bytearray(width * height * 3)

    def write(self, offset_bytes: int, payload: bytes) -> None:
        end = min(len(self.data), offset_bytes + len(payload))
        if offset_bytes < len(self.data):
            self.data[offset_bytes:end] = payload[:end - offset_bytes]

    def set_led(self, index: int, rgb: bytes) -> None:
        if 0 <= index < self.width * self.height:
            self.data[index * 3:index * 3 + 3] = rgb[:3]

    def image(self) -> Image.Image:
        img = Image.frombytes("RGB", (self.width, self.height), bytes(self.data))
        if self.serpentine:
            rows = [img.crop((0, y, self.width, y + 1)) for y in range(self.height)]
            for y in range(1, self.height, 2):
                img.paste(rows[y].transpose(Image.Transpose.FLIP_LEFT_RIGHT), (0, y))
        return img


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, handler):
        self.handler = handler

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            self.handler(data, addr)
        except Exception as exc:  # noqa: BLE001
            log.debug("Bad realtime packet from %s: %s", addr, exc)


class Realtime:
    def __init__(self, app_state, *, ddp_port: int = 4048, wled_port: int = 21324,
                 timeout: float = 5.0, serpentine: bool = False):
        self.app = app_state
        self.ddp_port, self.wled_port = ddp_port, wled_port
        self.timeout = timeout
        self.serpentine = serpentine
        self.buffer: Optional[FrameBuffer] = None
        self.last_packet = 0.0
        self.active = False
        self.source: Optional[str] = None
        self.packets = 0
        self._transports = []
        self._watchdog: Optional[asyncio.Task] = None
        self._wled_timeout = timeout
        self._rotation_before: tuple[str, Optional[float]] = ("running", None)

    def _buf(self) -> FrameBuffer:
        d = self.app.display
        if self.buffer is None or (self.buffer.width, self.buffer.height) != (d.width, d.height):
            self.buffer = FrameBuffer(d.width, d.height, self.serpentine)
        return self.buffer

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        for port, handler in ((self.ddp_port, self._ddp), (self.wled_port, self._wled)):
            if not port:
                continue
            try:
                transport, _ = await loop.create_datagram_endpoint(lambda h=handler: _Protocol(h),
                                                                   local_addr=("0.0.0.0", port))
                self._transports.append(transport)
                log.info("Listening for realtime UDP on port %d", port)
            except OSError as exc:
                log.warning("Could not listen on UDP port %d: %s", port, exc)
        self._watchdog = asyncio.create_task(self._watch(), name="realtime-watchdog")

    async def close(self) -> None:
        for t in self._transports:
            t.close()
        if self._watchdog:
            self._watchdog.cancel()

    def _begin(self, source: str) -> None:
        self.last_packet = time.monotonic()
        self.packets += 1
        if not self.active:
            self.active = True
            self.source = source
            log.info("Realtime input started (%s)", source)
            rot = self.app.rotation
            self._rotation_before = (rot.mode, rot.hold_until)
            rot.pause(None)

    def _push(self) -> None:
        self.app.display.push_frame(self._buf().image())

    def _ddp(self, data: bytes, addr) -> None:
        if len(data) < 10:
            return
        flags = data[0]
        if flags & 0xC0 != 0x40:   # version 1
            return
        header = 14 if flags & 0x10 else 10
        offset = int.from_bytes(data[4:8], "big")
        length = int.from_bytes(data[8:10], "big")
        self._begin(f"DDP from {addr[0]}")
        self._wled_timeout = self.timeout
        self._buf().write(offset, data[header:header + length])
        if flags & 0x01:  # push
            self._push()

    def _wled(self, data: bytes, addr) -> None:
        if len(data) < 2 or data[0] == 0:
            return
        kind, seconds = data[0], data[1]
        buf = self._buf()
        if kind == 1:      # WARLS: index, r, g, b
            for i in range(2, len(data) - 3, 4):
                buf.set_led(data[i], data[i + 1:i + 4])
        elif kind == 2:    # DRGB: r, g, b from LED 0
            buf.write(0, data[2:])
        elif kind == 3:    # DRGBW
            for n, i in enumerate(range(2, len(data) - 3, 4)):
                buf.set_led(n, data[i:i + 3])
        elif kind == 4 and len(data) >= 4:   # DNRGB: start index then r, g, b
            start = (data[2] << 8) | data[3]
            buf.write(start * 3, data[4:])
        else:
            return
        self._begin(f"WLED UDP from {addr[0]}")
        self._wled_timeout = 3600 * 24 if seconds == 255 else max(1, seconds or self.timeout)
        self._push()

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(1)
            if self.active and time.monotonic() - self.last_packet > self._wled_timeout:
                self.active = False
                log.info("Realtime input stopped; back to normal")
                await self.app.display.stop_live()
                rot = self.app.rotation
                mode, hold_until = self._rotation_before
                if mode == "paused" and (hold_until is None or hold_until > time.time()):
                    rot.pause(hold_until - time.time() if hold_until else None)
                elif mode != "stopped":
                    rot.resume()
                if rot.mode != "running" and self.app.display.current is not None \
                        and self.app.display.current.kind == "live":
                    self.app.display.current = None

    def status(self) -> dict:
        return {"enabled": True, "active": self.active, "source": self.source, "packets": self.packets,
                "ddp_port": self.ddp_port, "wled_udp_port": self.wled_port}
