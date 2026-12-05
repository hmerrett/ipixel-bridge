import binascii

import pytest

from ipixel_bridge import protocol


def test_simple_commands_carry_their_length():
    assert protocol.set_brightness(50) == bytes([5, 0, 0x04, 0x80, 50])
    assert protocol.set_power(False) == bytes([5, 0, 0x07, 0x01, 0])
    assert protocol.set_fun_mode(True) == bytes([5, 0, 0x04, 0x01, 1])


def test_upload_is_split_into_windows_with_size_and_crc():
    payload = bytes(range(256)) * 100            # 25,600 bytes: three 12 KiB windows
    messages = protocol.upload("gif", payload)
    assert len(messages) == 3
    crc = (binascii.crc32(payload) & 0xFFFFFFFF).to_bytes(4, "little")
    for n, m in enumerate(messages):
        assert int.from_bytes(m[:2], "little") == len(m)
        assert m[2:4] == protocol.CMD_GIF
        assert m[4] == (0 if n == 0 else 2)
        assert m[5:9] == len(payload).to_bytes(4, "little")
        assert m[9:13] == crc
        assert m[13:15] == bytes([2, 0])           # GIF tail byte, slot 0
    assert b"".join(m[15:] for m in messages) == payload


def test_png_upload_header():
    m = protocol.upload("png", b"\x89PNG....", slot=3)[0]
    assert m[2:4] == protocol.CMD_PNG and m[13:15] == bytes([0, 3])


def test_upload_rejects_nonsense():
    with pytest.raises(ValueError):
        protocol.upload("bmp", b"x")
    with pytest.raises(ValueError):
        protocol.upload("png", b"")


def test_acks():
    ack = protocol.parse_ack(bytes([5, 0, 2, 0, 3]))
    assert ack.command == protocol.CMD_PNG and ack.status == protocol.Status.DONE and ack.ok
    assert not protocol.parse_ack(bytes([5, 0, 2, 0, 0])).ok
    assert protocol.parse_ack(bytes([5, 0, 2, 0])) is None


def test_set_pixel_is_not_acknowledged():
    m = protocol.set_pixel(95, 15, (1, 2, 3))
    assert m == bytes([10, 0, 0x05, 0x01, 0, 1, 2, 3, 95, 15])
    assert not protocol.expects_reply(m)
    assert protocol.expects_reply(protocol.set_brightness(1))


def test_device_info_for_a_96x16_panel():
    info = protocol.parse_device_info(bytes([0x0B, 0, 0x01, 0x80, 0x84, 0, 0, 0, 0, 0, 0]))
    assert (info.width, info.height, info.led_type) == (96, 16, 1)
    with pytest.raises(ValueError):
        protocol.parse_device_info(bytes([5, 0, 2, 0, 1]))


def test_ranges_are_checked():
    with pytest.raises(ValueError):
        protocol.set_brightness(101)
    with pytest.raises(ValueError):
        protocol.clock_mode(9)
    with pytest.raises(ValueError):
        protocol.set_orientation(4)


def test_native_text_upload():
    messages = protocol.text_upload("Hi there", colour="ff0000")
    assert messages and all(int.from_bytes(m[:2], "little") == len(m) for m in messages)
    assert protocol.command_id(messages[0]) == protocol.CMD_TEXT
