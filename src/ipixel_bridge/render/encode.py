"""Turn frames into the PNG and GIF bytes the panel accepts."""

from __future__ import annotations

import io
from typing import Sequence, Union

from PIL import Image


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _shared_palette(frames: Sequence[Image.Image], colours: int) -> Image.Image:
    """Quantise every frame together so they share one palette (no per-frame flicker)."""
    width, height = frames[0].size
    # Sample at most ~120 frames to keep this quick on a Pi.
    step = max(1, len(frames) // 120)
    sample = frames[::step]
    sheet = Image.new("RGB", (width, height * len(sample)))
    for i, frame in enumerate(sample):
        sheet.paste(frame.convert("RGB"), (0, i * height))
    return sheet.quantize(colors=colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)


def to_gif(frames: Sequence[Image.Image], durations: Union[int, Sequence[int]] = 100,
           colours: int = 255, loop: int = 0) -> bytes:
    """Encode full-colour frames as a looping GIF with one shared palette and no dithering."""
    if not frames:
        raise ValueError("No frames")
    if isinstance(durations, int):
        durations = [durations] * len(frames)
    durations = [max(20, int(d)) for d in durations]
    palette = _shared_palette(frames, colours)
    indexed = [f.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    buf = io.BytesIO()
    if len(indexed) == 1:
        indexed[0].save(buf, "GIF", duration=durations[0], loop=loop)
    else:
        # Passing the palette explicitly stops Pillow writing a 768-byte local colour table
        # into every frame, which roughly quarters the file size. disposal=1 lets each frame
        # carry only the rectangle that changed.
        indexed[0].save(buf, "GIF", save_all=True, append_images=indexed[1:], duration=durations,
                        loop=loop, disposal=1, optimize=False, palette=palette.getpalette())
    return buf.getvalue()


def gif_frames(data: bytes) -> list[tuple[Image.Image, int]]:
    """Decode a GIF (or any animated image) to full RGB frames and durations."""
    img = Image.open(io.BytesIO(data))
    out = []
    for index in range(getattr(img, "n_frames", 1)):
        img.seek(index)
        out.append((img.convert("RGBA"), int(img.info.get("duration", 100) or 100)))
    return out
