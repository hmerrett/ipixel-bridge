"""A pretend panel, for trying the service and the web page (and running the tests) without Bluetooth.

It has the same interface as :class:`~ipixel_bridge.panel.PanelLink`, acknowledges everything the
way a real panel does and keeps a list of what was sent.
"""

from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, Iterable, Optional

from . import protocol
from .aio import wait_event
from .panel import LinkStats, Messages, PanelBusy, PanelNotConnected
from .protocol import Status

UPLOADS = (protocol.CMD_PNG, protocol.CMD_GIF, protocol.CMD_TEXT)


class FakeLink:
    def __init__(self, address: str = "00:00:00:00:00:00", *, ack_timeout: float = 5.0,
                 on_connected: Optional[Callable[[], Awaitable[None]]] = None,
                 delay: float = 0.0, device_type: int = 0x84, **_ignored):
        self.address = address.upper() or "00:00:00:00:00:00"
        self.ack_timeout = ack_timeout
        self.on_connected = on_connected
        self.delay = delay                  # seconds per message, to feel like the real thing
        self.state = "idle"
        self.device: Optional[protocol.DeviceInfo] = None
        self.stats = LinkStats()
        self.sent: list[bytes] = []
        self.reject_next = 0                # answer the next N messages with REJECTED
        self.info_reply = bytes([0x0B, 0x00, 0x01, 0x80, device_type, 0, 0, 0, 0, 0, 0])
        self._connected = asyncio.Event()
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def start(self) -> asyncio.Task:
        if self._task is None:
            self._task = asyncio.create_task(self.connect(), name="fake-link")
        return self._task

    async def connect(self) -> None:
        self.device = protocol.parse_device_info(self.info_reply)
        self.stats.connects += 1
        self.stats.connected_since = time.time()
        self.state = "connected"
        self._connected.set()
        if self.on_connected:
            await self.on_connected()

    def drop(self) -> None:
        """Pretend the panel went away."""
        self._connected.clear()
        self.state = "waiting"
        self.stats.disconnects += 1
        self.stats.connected_since = None

    async def close(self) -> None:
        self.drop()
        self.state = "stopped"

    def reconnect_now(self) -> None:
        if not self.connected:
            asyncio.get_running_loop().create_task(self.connect())

    async def wait_connected(self, timeout: float) -> None:
        if not await wait_event(self._connected, timeout):
            raise PanelNotConnected(f"panel not connected ({self.state})")

    def _reply(self, message: bytes, last: bool) -> Optional[bytes]:
        cmd = protocol.command_id(message)
        if cmd == protocol.CMD_SET_TIME:
            return self.info_reply
        if not protocol.expects_reply(message):
            return None
        if self.reject_next:
            self.reject_next -= 1
            return bytes([5, 0, *cmd, Status.REJECTED])
        status = Status.OK if cmd in UPLOADS and not last else Status.DONE
        return bytes([5, 0, *cmd, status])

    def _record(self, message: bytes) -> None:
        self.sent.append(message)
        del self.sent[:-500]
        self.stats.messages += 1
        self.stats.bytes_sent += len(message)

    async def send(self, messages: Messages, *, retries: int = 3, timeout: Optional[float] = None,
                   wait: float = 0.0) -> Optional[bytes]:
        messages = [bytes(messages)] if isinstance(messages, (bytes, bytearray)) else [bytes(m) for m in messages]
        if wait:
            await self.wait_connected(wait)
        async with self._lock:
            for _attempt in range(retries + 1):
                if not self.connected:
                    raise PanelNotConnected(f"panel not connected ({self.state})")
                reply, rejected = None, False
                for n, message in enumerate(messages):
                    if self.delay:
                        await asyncio.sleep(self.delay)
                    self._record(message)
                    reply = self._reply(message, n == len(messages) - 1)
                    ack = protocol.parse_ack(reply) if reply else None
                    if ack is not None and ack.status == Status.REJECTED:
                        rejected = True
                        break
                if not rejected:
                    return reply
                self.stats.rejected += 1
                await asyncio.sleep(0.01)
            raise PanelBusy("the panel kept rejecting the upload")

    async def send_unacked(self, messages: Iterable[bytes]) -> None:
        async with self._lock:
            if not self.connected:
                raise PanelNotConnected(f"panel not connected ({self.state})")
            for message in messages:
                self._record(bytes(message))

    async def sync_clock(self) -> None:
        await self.send(protocol.set_time(), retries=0)

    def commands(self) -> list[str]:
        """Command ids of everything sent so far, as hex (handy in tests)."""
        return [protocol.command_id(m).hex() for m in self.sent]

    def status(self) -> dict:
        return {
            "address": self.address,
            "state": self.state,
            "connected": self.connected,
            "device": self.device.as_dict() if self.device else None,
            "write_size": 514 if self.connected else None,
            "stats": self.stats.as_dict(),
            "simulated": True,
        }
