"""Byte-level messages for the iPixel Color BLE protocol.

Everything here was learnt from pypixelcolor (MIT, github.com/lucagoc/pypixelcolor) and
confirmed against a 96x16 panel with btmon.

Framing
-------
Every message written to characteristic FA02 starts with a 2-byte little-endian length
(which counts the length bytes themselves), followed by a 2-byte command id and a body.
The panel reassembles a message that spans several ATT writes, but it only reads one
message per write, so commands cannot be packed together.

The panel answers most commands on FA03 with a 5-byte notification::

    05 00 <id lo> <id hi> <status>

where the id echoes the command and the status is one of :class:`Status`. ``set_time``
(command 0x8001) is answered with the device information block instead.

Uploads (PNG, GIF, text) are split into 12 KiB windows. Each window repeats a header
carrying the total size and the CRC32 of the whole payload, and the panel acknowledges each
window: ``OK`` means "send the next one", ``DONE`` means the upload finished and is on
screen, ``REJECTED`` means the panel was still busy with the previous upload.
"""

from __future__ import annotations

import binascii
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Optional

WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WINDOW_SIZE = 12 * 1024


class Status(IntEnum):
    REJECTED = 0
    OK = 1
    DONE = 3


# Command ids as they appear in bytes 2-3 of a message.
CMD_TEXT = b"\x00\x01"
CMD_PNG = b"\x02\x00"
CMD_GIF = b"\x03\x00"
CMD_SET_TIME = b"\x01\x80"
CMD_BRIGHTNESS = b"\x04\x80"
CMD_ORIENTATION = b"\x06\x80"
CMD_FUN_MODE = b"\x04\x01"
CMD_PIXEL = b"\x05\x01"
CMD_POWER = b"\x07\x01"
CMD_CLOCK = b"\x06\x01"
CMD_SHOW_SLOT = b"\x08\x80"
CMD_DELETE_SLOT = b"\x02\x01"

_UPLOAD_KINDS = {
    # kind: (command id, header tail byte)
    "text": (CMD_TEXT, 0x00),
    "png": (CMD_PNG, 0x00),
    "gif": (CMD_GIF, 0x02),
}


def frame(body: bytes) -> bytes:
    """Prefix a command id + body with the 2-byte little-endian length."""
    return (len(body) + 2).to_bytes(2, "little") + body


def command_id(message: bytes) -> bytes:
    return bytes(message[2:4])


def expects_reply(message: bytes) -> bool:
    """set_pixel is the only command the panel does not acknowledge."""
    return command_id(message) != CMD_PIXEL


@dataclass(frozen=True)
class Ack:
    command: bytes
    status: int

    @property
    def ok(self) -> bool:
        return self.status in (Status.OK, Status.DONE)


def parse_ack(data: bytes) -> Optional[Ack]:
    if len(data) == 5 and data[0] == 0x05 and data[1] == 0x00:
        return Ack(command=bytes(data[2:4]), status=data[4])
    return None


# ---------------------------------------------------------------------------
# Simple commands
# ---------------------------------------------------------------------------

def _byte(value: int, name: str, lo: int = 0, hi: int = 255) -> int:
    value = int(value)
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return value


def set_time(now: Optional[datetime] = None) -> bytes:
    """Set the panel clock. The panel replies with its device information."""
    now = now or datetime.now()
    return frame(CMD_SET_TIME + bytes([now.hour, now.minute, now.second, 0]))


def set_brightness(level: int) -> bytes:
    return frame(CMD_BRIGHTNESS + bytes([_byte(level, "Brightness", 0, 100)]))


def set_power(on: bool) -> bytes:
    return frame(CMD_POWER + bytes([1 if on else 0]))


def set_orientation(value: int) -> bytes:
    return frame(CMD_ORIENTATION + bytes([_byte(value, "Orientation", 0, 3)]))


def set_fun_mode(enable: bool) -> bytes:
    """DIY ("fun") mode, which set_pixel draws into."""
    return frame(CMD_FUN_MODE + bytes([1 if enable else 0]))


def set_pixel(x: int, y: int, rgb: tuple[int, int, int]) -> bytes:
    r, g, b = rgb
    return frame(CMD_PIXEL + bytes([0, r & 0xFF, g & 0xFF, b & 0xFF, _byte(x, "x"), _byte(y, "y")]))


def clock_mode(style: int = 1, show_date: bool = True, format_24: bool = True,
               now: Optional[datetime] = None) -> bytes:
    """Switch to the panel's built-in clock (styles 0-8). The time comes from set_time."""
    now = now or datetime.now()
    return frame(CMD_CLOCK + bytes([
        _byte(style, "Clock style", 0, 8),
        1 if format_24 else 0,
        1 if show_date else 0,
        now.year % 100, now.month, now.day, now.weekday() + 1,
    ]))


def show_slot(number: int) -> bytes:
    return frame(CMD_SHOW_SLOT + bytes([1, 0, _byte(number, "Slot")]))


def delete_slot(number: int) -> bytes:
    return frame(CMD_DELETE_SLOT + bytes([1, 0, _byte(number, "Slot")]))


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------

def upload(kind: str, payload: bytes, slot: int = 0, window: int = WINDOW_SIZE) -> list[bytes]:
    """Split a PNG, GIF or encoded text payload into acknowledged windows.

    ``slot`` 0 shows the content without storing it; 1-255 stores it in that slot as well.
    """
    try:
        cmd, tail = _UPLOAD_KINDS[kind]
    except KeyError:
        raise ValueError(f"Unknown upload kind {kind!r}") from None
    if not payload:
        raise ValueError("Empty payload")
    size = len(payload).to_bytes(4, "little")
    crc = (binascii.crc32(payload) & 0xFFFFFFFF).to_bytes(4, "little")
    messages = []
    for index, pos in enumerate(range(0, len(payload), window)):
        option = 0x00 if index == 0 else 0x02
        header = cmd + bytes([option]) + size + crc + bytes([tail, _byte(slot, "Slot")])
        messages.append(frame(header + payload[pos:pos + window]))
    return messages


def text_upload(text: str, *, colour: str = "ffffff", background: Optional[str] = None,
                animation: str | int = "scroll_left", speed: int = 80, rainbow: int = 0,
                width: int = 96, height: int = 16, slot: int = 0) -> list[bytes]:
    """Use the panel's own text renderer, encoded by pypixelcolor (Unifont glyphs, emoji)."""
    from pypixelcolor.commands.send_text import send_text
    from pypixelcolor.lib.device_info import DeviceInfo

    info = DeviceInfo(device_type=0, mcu_version="", wifi_version="", width=width,
                      height=height, has_wifi=False, password_flag=255)
    plan = send_text(text, rainbow_mode=rainbow, animation=animation, save_slot=slot,
                     speed=speed, color=colour.lstrip("#"),
                     bg_color=background.lstrip("#") if background else None,
                     device_info=info)
    return [window.data for window in plan.windows]


# ---------------------------------------------------------------------------
# Device information
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DeviceInfo:
    device_type: int
    led_type: int
    width: int
    height: int
    raw: bytes

    def as_dict(self) -> dict:
        return {
            "device_type": self.device_type,
            "led_type": self.led_type,
            "width": self.width,
            "height": self.height,
            "raw": self.raw.hex(),
        }


def parse_device_info(data: bytes) -> DeviceInfo:
    if len(data) < 5 or bytes(data[2:4]) != CMD_SET_TIME:
        raise ValueError(f"Not a device information reply: {bytes(data).hex()}")
    from pypixelcolor.lib.device_info import DEVICE_TYPE_MAP, LED_SIZE_MAP

    device_type = data[4]
    led_type = DEVICE_TYPE_MAP.get(device_type, 0)
    width, height = LED_SIZE_MAP.get(led_type, (64, 64))
    return DeviceInfo(device_type=device_type, led_type=led_type, width=width,
                      height=height, raw=bytes(data))
