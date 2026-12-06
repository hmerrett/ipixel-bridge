"""A long-lived Bluetooth LE link to one iPixel Color panel.

:class:`PanelLink` owns the BleakClient. It connects in the background, reconnects with a
back-off when the panel drops or is switched off, serialises every write behind one lock
and matches each acknowledgement to the command that caused it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Iterable, Optional, Union

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from . import protocol
from .aio import wait_event
from .protocol import Status

log = logging.getLogger(__name__)


class PanelError(Exception):
    """Something went wrong talking to the panel."""


class PanelNotConnected(PanelError):
    pass


class PanelTimeout(PanelError):
    pass


class PanelBusy(PanelError):
    """The panel kept rejecting an upload because it was still busy with the last one."""


@dataclass
class LinkStats:
    connects: int = 0
    disconnects: int = 0
    failed_connects: int = 0
    messages: int = 0
    bytes_sent: int = 0
    rejected: int = 0
    timeouts: int = 0
    connected_since: Optional[float] = None
    last_error: Optional[str] = None
    last_error_at: Optional[float] = None

    def as_dict(self) -> dict:
        return {
            "connects": self.connects,
            "disconnects": self.disconnects,
            "failed_connects": self.failed_connects,
            "messages": self.messages,
            "bytes_sent": self.bytes_sent,
            "rejected": self.rejected,
            "timeouts": self.timeouts,
            "connected_for": round(time.time() - self.connected_since) if self.connected_since else None,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
        }


Messages = Union[bytes, bytearray, Iterable[bytes]]


async def _bluez_mtu(char) -> Optional[int]:
    """The link's current ATT MTU, read straight from BlueZ (Linux only; None if unavailable)."""
    obj = getattr(char, "obj", None)
    path = obj[0] if isinstance(obj, tuple) and obj else getattr(char, "path", None)
    if not isinstance(path, str) or not path.startswith("/org/bluez/"):
        return None
    try:
        from dbus_fast import BusType, Message, MessageType
        from dbus_fast.aio import MessageBus
    except ImportError:
        return None
    bus = None
    try:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        reply = await bus.call(Message(
            destination="org.bluez", path=path, interface="org.freedesktop.DBus.Properties",
            member="Get", signature="ss", body=["org.bluez.GattCharacteristic1", "MTU"]))
        if reply.message_type != MessageType.METHOD_RETURN:
            return None
        return int(reply.body[0].value)
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not read the MTU from BlueZ: %s", exc)
        return None
    finally:
        if bus is not None:
            bus.disconnect()


async def _bluez_drop_leftover(address: str, adapter: Optional[str] = None) -> bool:
    """Disconnect the panel if BlueZ on this machine still has it connected.

    A program killed before it can disconnect (a crash, kill -9) leaves BlueZ holding the link
    open. The panel does not advertise while connected, so nothing could find it again. Linux
    only; returns True if a connection was dropped.
    """
    try:
        from dbus_fast import BusType, Message, MessageType
        from dbus_fast.aio import MessageBus
    except ImportError:
        return False
    bus = None
    try:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        reply = await bus.call(Message(destination="org.bluez", path="/",
                                       interface="org.freedesktop.DBus.ObjectManager",
                                       member="GetManagedObjects"))
        if reply.message_type != MessageType.METHOD_RETURN:
            return False
        dropped = False
        for path, interfaces in reply.body[0].items():
            device = interfaces.get("org.bluez.Device1")
            if not device or str(device["Address"].value).upper() != address.upper():
                continue
            if adapter and not path.startswith(f"/org/bluez/{adapter}/"):
                continue
            if "Connected" in device and device["Connected"].value:
                done = await bus.call(Message(destination="org.bluez", path=path,
                                              interface="org.bluez.Device1", member="Disconnect"))
                dropped = dropped or done.message_type == MessageType.METHOD_RETURN
        return dropped
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not check BlueZ for a leftover connection: %s", exc)
        return False
    finally:
        if bus is not None:
            bus.disconnect()


@dataclass
class _Waiter:
    command: bytes
    future: asyncio.Future = field(repr=False)


class PanelLink:
    def __init__(self, address: str, *, adapter: Optional[str] = None,
                 scan_timeout: float = 10.0, connect_timeout: float = 20.0,
                 ack_timeout: float = 5.0, max_backoff: float = 30.0,
                 clock_sync_interval: float = 3600.0,
                 on_connected: Optional[Callable[[], Awaitable[None]]] = None):
        self.address = address.upper()
        self.adapter = adapter
        self.scan_timeout = scan_timeout
        self.connect_timeout = connect_timeout
        self.ack_timeout = ack_timeout
        self.max_backoff = max_backoff
        self.clock_sync_interval = clock_sync_interval
        self.on_connected = on_connected

        self.state = "idle"
        self.device: Optional[protocol.DeviceInfo] = None
        self.stats = LinkStats()
        self.unsolicited: deque[tuple[float, str]] = deque(maxlen=20)

        self._client: Optional[BleakClient] = None
        self._char = None
        self._chunk = 20
        self._with_response = False
        self._lock = asyncio.Lock()
        self._connected = asyncio.Event()
        self._disconnected = asyncio.Event()
        self._closing = False
        self._waiter: Optional[_Waiter] = None
        self._consecutive_timeouts = 0
        self._task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()

    # ------------------------------------------------------------------ lifecycle

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def start(self) -> asyncio.Task:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="panel-link")
        return self._task

    async def close(self) -> None:
        self._closing = True
        self._wake.set()
        self._disconnected.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        await self._cleanup()
        self.state = "stopped"

    def reconnect_now(self) -> None:
        """Skip the back-off delay (used by the API's reconnect button)."""
        self._wake.set()

    async def run(self) -> None:
        backoff = 1.0
        while not self._closing:
            try:
                await self._connect()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - every failure means "try again later"
                self.stats.failed_connects += 1
                self._note_error(f"connect: {exc}")
                log.warning("Could not connect to %s: %s (next try in %.0fs)", self.address, exc, backoff)
                await self._cleanup()
                self.state = "waiting"
                await self._sleep(backoff)
                backoff = min(backoff * 2, self.max_backoff)
                continue

            backoff = 1.0
            if self.on_connected:
                try:
                    await self.on_connected()
                except Exception:  # noqa: BLE001
                    log.exception("Restoring panel state after connect failed")
            await self._hold()
            if self._closing:
                break
            self.stats.disconnects += 1
            log.warning("Lost connection to %s; reconnecting", self.address)
            await self._cleanup()
            await self._sleep(1.0)

    async def _sleep(self, seconds: float) -> None:
        self._wake.clear()
        await wait_event(self._wake, seconds)

    async def _hold(self) -> None:
        """Wait for the link to drop, nudging the panel clock now and then."""
        while not self._closing:
            if await wait_event(self._disconnected, self.clock_sync_interval):
                return
            try:
                await self.sync_clock()
            except PanelError as exc:
                log.warning("Clock sync failed: %s", exc)

    def _bluez_kwargs(self) -> dict:
        return {"bluez": {"adapter": self.adapter}} if self.adapter else {}

    async def _find(self):
        try:
            return await BleakScanner.find_device_by_address(
                self.address, timeout=self.scan_timeout, **self._bluez_kwargs())
        except TypeError:  # bleak < 1.0 takes adapter= directly
            return await BleakScanner.find_device_by_address(
                self.address, timeout=self.scan_timeout, adapter=self.adapter)

    async def _connect(self) -> None:
        self.state = "scanning"
        device = await self._find()
        if device is None and await _bluez_drop_leftover(self.address, self.adapter):
            log.warning("BlueZ was still connected to %s, though not for this program (one that "
                        "stopped without disconnecting, or another program using the panel); "
                        "disconnected it", self.address)
            await asyncio.sleep(1)
            device = await self._find()
        if device is None:
            raise PanelNotConnected(
                "panel not advertising (switched off, out of range, or still connected to the phone app?)")

        self.state = "connecting"
        self._disconnected = asyncio.Event()
        try:
            client = BleakClient(device, disconnected_callback=self._handle_disconnect,
                                 timeout=self.connect_timeout, **self._bluez_kwargs())
        except TypeError:
            client = BleakClient(device, disconnected_callback=self._handle_disconnect,
                                 timeout=self.connect_timeout, adapter=self.adapter)
        self._client = client
        await client.connect()

        char = client.services.get_characteristic(protocol.WRITE_UUID)
        if char is None:
            raise PanelError("characteristic FA02 not found; is this an iPixel Color panel?")
        self._char = char
        self._with_response = "write-without-response" not in char.properties
        self._chunk = 20
        for _ in range(12):
            if self._chunk_size() > 20:
                break
            # bleak only sees the MTU that BlueZ reported when it exported the characteristic,
            # which can be before the MTU exchange finished; asking BlueZ directly is reliable.
            mtu = await _bluez_mtu(char)
            if mtu and mtu > 23:
                self._chunk = min(mtu - 3, 512)
                break
            await asyncio.sleep(0.25)

        await client.start_notify(protocol.NOTIFY_UUID, self._handle_notify)
        async with self._lock:
            reply = await self._transact(protocol.set_time(), self.ack_timeout)
        self.device = protocol.parse_device_info(reply)

        self.stats.connects += 1
        self.stats.connected_since = time.time()
        self._consecutive_timeouts = 0
        self.state = "connected"
        self._connected.set()
        log.info("Connected to %s: %dx%d (type %d), %d-byte writes%s", self.address,
                 self.device.width, self.device.height, self.device.led_type, self._chunk,
                 " with response" if self._with_response else "")

    async def _cleanup(self) -> None:
        self._connected.clear()
        self.stats.connected_since = None
        client, self._client = self._client, None
        self._fail_waiter(PanelNotConnected("disconnected"))
        if client is None:
            return
        try:
            if client.is_connected:
                try:
                    await client.stop_notify(protocol.NOTIFY_UUID)
                except Exception:  # noqa: BLE001
                    pass
            await client.disconnect()
        except Exception as exc:  # noqa: BLE001
            log.debug("Error while disconnecting: %s", exc)

    def _handle_disconnect(self, client: BleakClient) -> None:
        if client is not self._client:
            return
        self._connected.clear()
        self._disconnected.set()
        self.state = "disconnected"
        self._fail_waiter(PanelNotConnected("disconnected"))

    def _force_reconnect(self, reason: str) -> None:
        log.warning("Forcing a reconnect: %s", reason)
        self._note_error(reason)
        self._connected.clear()
        self._disconnected.set()

    def _note_error(self, message: str) -> None:
        self.stats.last_error = message
        self.stats.last_error_at = time.time()

    # ------------------------------------------------------------------ notifications

    def _handle_notify(self, _sender, data: bytearray) -> None:
        data = bytes(data)
        waiter = self._waiter
        if waiter and not waiter.future.done() and protocol.command_id(data) == waiter.command:
            waiter.future.set_result(data)
            return
        log.debug("Unsolicited notification: %s", data.hex())
        self.unsolicited.append((time.time(), data.hex()))

    def _fail_waiter(self, exc: Exception) -> None:
        waiter = self._waiter
        if waiter and not waiter.future.done():
            waiter.future.set_exception(exc)

    # ------------------------------------------------------------------ sending

    async def wait_connected(self, timeout: float) -> None:
        if not await wait_event(self._connected, timeout):
            raise PanelNotConnected(f"panel not connected ({self.state})")

    def _chunk_size(self) -> int:
        """Bytes per write: the MTU less 3, at most 512 (the largest attribute value)."""
        if self._chunk <= 20 and self._char is not None:
            try:
                size = int(self._char.max_write_without_response_size)
            except Exception:  # noqa: BLE001
                size = 20
            if size > 20:
                self._chunk = min(size, 512)
                if self.connected:
                    log.info("MTU exchange finished: now %d-byte writes", self._chunk)
        return self._chunk

    async def _write(self, data: bytes, *, response: Optional[bool] = None) -> None:
        client = self._client
        if client is None:
            raise PanelNotConnected("not connected")
        chunk = self._chunk_size()
        with_response = self._with_response if response is None else response
        try:
            for pos in range(0, len(data), chunk):
                await client.write_gatt_char(self._char, data[pos:pos + chunk],
                                             response=with_response)
        except (BleakError, EOFError, OSError) as exc:
            self._force_reconnect(f"write failed: {exc}")
            raise PanelNotConnected(str(exc)) from exc
        self.stats.messages += 1
        self.stats.bytes_sent += len(data)

    async def _transact(self, message: bytes, timeout: float) -> Optional[bytes]:
        if not protocol.expects_reply(message):
            await self._write(message, response=True)   # see send_unacked
            return None
        future = asyncio.get_running_loop().create_future()
        self._waiter = _Waiter(protocol.command_id(message), future)
        try:
            await self._write(message)
            done, _ = await asyncio.wait({future}, timeout=timeout)
            if not done:
                self.stats.timeouts += 1
                self._consecutive_timeouts += 1
                if self._consecutive_timeouts >= 3:
                    self._force_reconnect("three acknowledgements in a row timed out")
                raise PanelTimeout(f"no reply to command {protocol.command_id(message).hex()}")
            return future.result()
        finally:
            self._waiter = None

    async def send(self, messages: Messages, *, retries: int = 3, timeout: Optional[float] = None,
                   wait: float = 0.0) -> Optional[bytes]:
        """Send one message, or the windows of one upload, and return the final reply.

        If the panel answers REJECTED (still busy with a previous upload) the whole message
        is sent again up to ``retries`` times. ``wait`` is how long to wait for a connection.
        """
        if isinstance(messages, (bytes, bytearray)):
            messages = [bytes(messages)]
        else:
            messages = [bytes(m) for m in messages]
        if wait:
            await self.wait_connected(wait)
        timeout = timeout or self.ack_timeout
        async with self._lock:
            for attempt in range(retries + 1):
                if not self._connected.is_set():
                    raise PanelNotConnected(f"panel not connected ({self.state})")
                reply = None
                rejected = False
                for message in messages:
                    reply = await self._transact(message, timeout)
                    self._consecutive_timeouts = 0
                    ack = protocol.parse_ack(reply) if reply else None
                    if ack is not None and ack.status == Status.REJECTED:
                        rejected = True
                        break
                if not rejected:
                    return reply
                self.stats.rejected += 1
                await asyncio.sleep(0.12 * (attempt + 1))
            raise PanelBusy("the panel kept rejecting the upload")

    async def send_unacked(self, messages: Iterable[bytes]) -> None:
        """Commands the panel never answers (set_pixel), one after another under the same lock.

        Each one goes as a write with response. The panel silently drops writes that reach it
        too close together (about one per connection interval gets through) and has no way of
        saying it is ready for the next, so waiting for Bluetooth's own response is what keeps
        them apart: about 33 a second, every one of them drawn.
        """
        async with self._lock:
            if not self._connected.is_set():
                raise PanelNotConnected(f"panel not connected ({self.state})")
            for message in messages:
                await self._write(message, response=True)

    async def sync_clock(self) -> None:
        reply = await self.send(protocol.set_time(), retries=0)
        if reply:
            self.device = protocol.parse_device_info(reply)

    def status(self) -> dict:
        return {
            "address": self.address,
            "state": self.state,
            "connected": self.connected,
            "device": self.device.as_dict() if self.device else None,
            "write_size": self._chunk if self._client else None,
            "stats": self.stats.as_dict(),
        }
