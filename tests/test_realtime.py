import asyncio

from ipixel_bridge.realtime import FrameBuffer, Realtime


def ddp_packet(offset, payload, push=True):
    return bytes([0x40 | (1 if push else 0), 0, 1, 1]) + offset.to_bytes(4, "big") + len(payload).to_bytes(2, "big") + payload


async def wait_for_frames(bridge, n):
    for _ in range(60):
        if bridge.display.live_stats["frames_sent"] >= n:
            return
        await asyncio.sleep(0.05)


async def test_ddp_frames_go_live_and_pause_the_rotation(bridge):
    rt = Realtime(bridge, ddp_port=0, wled_port=0, timeout=1)
    bridge.rotation.start()
    frame = bytes([0, 0, 255]) * (96 * 16)
    rt._ddp(ddp_packet(0, frame[:1440], push=False), ("10.0.0.2", 4048))
    assert bridge.display.live_stats["frames_in"] == 0      # nothing until the push flag
    rt._ddp(ddp_packet(1440, frame[1440:]), ("10.0.0.2", 4048))
    await wait_for_frames(bridge, 1)
    assert rt.active and bridge.rotation.mode == "paused"
    img = bridge.display.current
    assert img.kind == "live"


async def test_rotation_comes_back_after_the_timeout(bridge):
    rt = Realtime(bridge, ddp_port=0, wled_port=0, timeout=1)
    await rt.start()
    bridge.rotation.start()
    rt._wled(bytes([2, 1]) + bytes([255, 0, 0]) * 10, ("10.0.0.3", 21324))
    assert rt.active
    await asyncio.sleep(2.5)
    assert not rt.active and bridge.rotation.mode == "running" and not bridge.display.live
    await rt.close()


def test_framebuffer_protocols():
    buf = FrameBuffer(4, 2)
    buf.write(3, bytes([1, 2, 3]))
    buf.set_led(7, bytes([9, 9, 9]))
    img = buf.image()
    assert img.getpixel((1, 0)) == (1, 2, 3) and img.getpixel((3, 1)) == (9, 9, 9)


def test_serpentine_rows():
    buf = FrameBuffer(3, 2, serpentine=True)
    buf.write(0, bytes([1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6]))
    img = buf.image()
    assert [img.getpixel((x, 1))[0] for x in range(3)] == [6, 5, 4]


async def test_wled_protocols(bridge):
    rt = Realtime(bridge, ddp_port=0, wled_port=0)
    rt._wled(bytes([1, 2, 5, 255, 0, 0]), ("h", 1))           # WARLS: LED 5 red
    assert rt._buf().image().getpixel((5, 0)) == (255, 0, 0)
    rt._wled(bytes([4, 2, 0, 96]) + bytes([0, 255, 0]), ("h", 1))   # DNRGB from LED 96: row 1
    assert rt._buf().image().getpixel((0, 1)) == (0, 255, 0)
    rt._wled(bytes([0, 2, 1, 2, 3]), ("h", 1))                # WLED notifier packets are ignored
