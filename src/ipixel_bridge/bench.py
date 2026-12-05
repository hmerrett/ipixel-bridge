"""Measure what a panel can actually do over Bluetooth.

Stop the service first: the panel only takes one connection at a time.
"""

from __future__ import annotations

import random
import statistics
import time
from typing import Optional

from PIL import Image

from . import protocol
from .effects import get_effect
from .panel import PanelLink
from .render.canvas import hsv
from .render.encode import to_gif, to_png


def _bar_frame(w: int, h: int, n: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    x = (n * 3) % w
    img.paste((255, 40, 0), (x, 0, min(w, x + 4), h))
    return img


def _noise_frame(w: int, h: int, n: int) -> Image.Image:
    rng = random.Random(n)
    img = Image.new("RGB", (w, h))
    img.putdata([hsv(rng.random(), 1, rng.choice((0.3, 0.6, 1.0))) for _ in range(w * h)])
    return img


def _ms(values: list[float]) -> dict:
    return {"median": round(statistics.median(values) * 1000), "min": round(min(values) * 1000),
            "max": round(max(values) * 1000)}


async def run_bench(address: str, *, quick: bool = False, adapter: Optional[str] = None) -> dict:
    link = PanelLink(address, adapter=adapter, max_backoff=5, ack_timeout=10)
    started = time.monotonic()
    link.start()
    try:
        await link.wait_connected(90)
        dev = link.device
        w, h = dev.width, dev.height
        result: dict = {"connect_seconds": round(time.monotonic() - started, 2),
                        "device": dev.as_dict(), "write_size": link._chunk}

        # 1. Round trip for a small command and its acknowledgement.
        times = []
        for _ in range(5 if quick else 20):
            t = time.monotonic()
            await link.send(protocol.set_brightness(60))
            times.append(time.monotonic() - t)
        result["command_ack_ms"] = _ms(times)

        # 2. Whole frames as PNG, back to back (the live mode's best case).
        frames = 10 if quick else 30
        for name, maker in (("simple", _bar_frame), ("busy", _noise_frame)):
            pngs = [to_png(maker(w, h, n)) for n in range(frames)]
            rejected = link.stats.rejected
            t = time.monotonic()
            for png in pngs:
                await link.send(protocol.upload("png", png), retries=20)
            took = time.monotonic() - t
            result[f"png_frames_{name}"] = {"frames": frames, "avg_bytes": round(sum(map(len, pngs)) / frames),
                                            "fps": round(frames / took, 2),
                                            "busy_retries": link.stats.rejected - rejected}

        # 3. set_pixel, fired without acknowledgements. A set_time afterwards only gets its
        #    reply once the panel has worked through everything queued before it.
        await link.send(protocol.set_fun_mode(True))
        count = min(w * h, 192 if quick else 768)
        pixels = [protocol.set_pixel(i % w, (i // w) % h, hsv(i / count, 1, 0.5)) for i in range(count)]
        t = time.monotonic()
        await link.send_unacked(pixels)
        await link.send(protocol.set_time(), timeout=120)
        took = time.monotonic() - t
        rate = count / took
        result["set_pixel"] = {"pixels": count, "pixels_per_second": round(rate),
                               "seconds_per_full_screen": round(w * h / rate, 1)}
        await link.send(protocol.set_fun_mode(False))

        # 4. A GIF upload: the panel then plays it by itself.
        fx_frames, frame_ms = get_effect("snowfall").render(w, h, {})
        gif = to_gif(fx_frames, frame_ms)
        t = time.monotonic()
        await link.send(protocol.upload("gif", gif), timeout=15, retries=5)
        took = time.monotonic() - t
        result["gif_upload"] = {"bytes": len(gif), "frames": len(fx_frames), "seconds": round(took, 2),
                                "kib_per_second": round(len(gif) / 1024 / took, 1)}
        result["link_stats"] = link.stats.as_dict()
        return result
    finally:
        await link.close()
