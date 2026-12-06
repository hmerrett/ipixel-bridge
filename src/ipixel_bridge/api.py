"""HTTP API (aiohttp)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import time
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from aiohttp import web
from PIL import Image

from . import __version__, protocol
from . import content as content_mod
from .effects import REGISTRY, get_effect, list_effects
from .panel import PanelBusy, PanelError, PanelNotConnected, PanelTimeout
from .render.canvas import parse_colour
from .render.encode import to_gif

if TYPE_CHECKING:
    from .server import Bridge

log = logging.getLogger(__name__)
routes = web.RouteTableDef()
BRIDGE = web.AppKey("bridge", object)


def bridge(request: web.Request) -> "Bridge":
    return request.app[BRIDGE]  # type: ignore[return-value]


def ok(data: Any = None, **extra) -> web.Response:
    body = {"ok": True}
    if data is not None:
        body["result"] = data
    body.update(extra)
    return web.json_response(body)


async def body_json(request: web.Request) -> dict:
    if not request.can_read_body:
        return dict(request.query)
    ctype = request.content_type
    if ctype in ("application/x-www-form-urlencoded", "multipart/form-data"):
        form = await request.post()
        return {k: v for k, v in form.items() if isinstance(v, str)}
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Body must be JSON") from None
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    merged = dict(request.query)
    merged.update(data)
    return merged


def as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def hold_of(data: dict) -> Optional[float]:
    value = data.get("hold")
    return None if value in (None, "") else float(value)


# ---------------------------------------------------------------------------- middleware

@web.middleware
async def errors(request: web.Request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except PanelNotConnected as exc:
        return web.json_response({"ok": False, "error": f"Panel not connected: {exc}"}, status=503)
    except (PanelBusy, PanelTimeout) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=504)
    except PanelError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=502)
    except (ValueError, TypeError) as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except KeyError as exc:
        return web.json_response({"ok": False, "error": str(exc).strip("'\"")}, status=404)


@web.middleware
async def auth(request: web.Request, handler):
    token = bridge(request).config["http"].get("token")
    if token and request.method not in ("GET", "HEAD", "OPTIONS"):
        supplied = request.headers.get("Authorization", "")
        supplied = supplied[7:] if supplied.lower().startswith("bearer ") else request.query.get("token", "")
        if supplied != token:
            return web.json_response({"ok": False, "error": "Missing or wrong token"}, status=401)
    return await handler(request)


# ---------------------------------------------------------------------------- web page

@routes.get("/")
async def index(request: web.Request) -> web.Response:
    html = resources.files("ipixel_bridge").joinpath("web/index.html").read_text(encoding="utf-8")
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})


@routes.get("/api")
async def api_index(request: web.Request) -> web.Response:
    return ok({"version": __version__, "endpoints": sorted({f"{r.method} {r.resource.canonical}"
                                                             for r in request.app.router.routes()
                                                             if r.resource and r.method != "HEAD"})})


@routes.get("/api/status")
async def status(request: web.Request) -> web.Response:
    return ok(bridge(request).status())


@routes.get("/api/preview")
async def preview(request: web.Request) -> web.Response:
    data, ctype = bridge(request).display.preview()
    return web.Response(body=data, content_type=ctype, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------- showing things

async def _show(request: web.Request, content: content_mod.Content, data: dict) -> web.Response:
    b = bridge(request)
    b.rotation.hold_for_manual(hold_of(data))
    await b.display.show(content)
    return ok(content.describe())


@routes.post("/api/text")
async def post_text(request: web.Request) -> web.Response:
    data = await body_json(request)
    b = bridge(request)
    text = str(data.get("text", ""))
    if data.get("effect"):
        params = dict(data.get("params") or {})
        params["text"] = text
        if data.get("colour") and "text_colour" in [p.name for p in get_effect(data["effect"]).params]:
            params["text_colour"] = data["colour"]
        content = await asyncio.to_thread(content_mod.effect, data["effect"], params,
                                          b.display.width, b.display.height)
    else:
        content = content_mod.native_text(
            text, colour=data.get("colour") or data.get("color") or "#ffffff",
            background=data.get("background") or None,
            animation=data.get("animation", "scroll_left"), speed=int(data.get("speed", 80)),
            rainbow=int(data.get("rainbow", 0)), width=b.display.width, height=b.display.height)
    return await _show(request, content, data)


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@routes.post("/api/image")
async def post_image(request: web.Request) -> web.Response:
    b = bridge(request)
    data: dict = dict(request.query)
    raw: Optional[bytes] = None
    filename = "upload"
    if request.content_type == "multipart/form-data":
        reader = await request.multipart()
        async for part in reader:
            if part.name == "file":
                filename = part.filename or filename
                raw = await part.read(decode=False)
            elif part.name:
                data[part.name] = await part.text()
    else:
        raw = await request.read()
    if not raw:
        raise ValueError("No image received (send the file as the body or as a 'file' form field)")
    content = await asyncio.to_thread(
        content_mod.from_image_bytes, raw, b.display.width, b.display.height,
        fit=data.get("fit", "contain"), background=data.get("background", "#000000"),
        label=data.get("name") or filename, source={"type": "image", "name": filename})
    if as_bool(data.get("save")):
        name = _SAFE_NAME.sub("_", data.get("name") or filename).strip("._") or f"image-{int(time.time())}"
        ext = ".gif" if content.kind == "gif" else ".png"
        if not name.lower().endswith((".gif", ".png", ".jpg", ".jpeg", ".webp")):
            name += ext
        b.media_dir.mkdir(parents=True, exist_ok=True)
        (b.media_dir / name).write_bytes(raw)
        content.source = {"type": "file", "path": str(b.media_dir / name), "fit": data.get("fit", "contain")}
    return await _show(request, content, data)


@routes.get("/api/effects")
async def effects_list(request: web.Request) -> web.Response:
    return ok(list_effects())


def _effect_params(data: dict) -> dict:
    params = dict(data.get("params") or {})
    for key, value in data.items():
        if key not in ("params", "hold", "token"):
            params.setdefault(key, value)
    return params


@routes.post("/api/effects/{name}")
async def effect_show(request: web.Request) -> web.Response:
    b = bridge(request)
    name = request.match_info["name"]
    get_effect(name)
    data = await body_json(request)
    content = await asyncio.to_thread(content_mod.effect, name, _effect_params(data),
                                      b.display.width, b.display.height)
    return await _show(request, content, data)


@routes.get("/api/effects/{name}/preview.gif")
async def effect_preview(request: web.Request) -> web.Response:
    b = bridge(request)
    name = request.match_info["name"]
    get_effect(name)
    params = _effect_params(dict(request.query))
    scale = max(1, min(8, int(params.pop("scale", 1))))
    content = await asyncio.to_thread(content_mod.effect, name, params, b.display.width, b.display.height)
    data = content.preview or b""
    if scale > 1 and content.preview:
        data = await asyncio.to_thread(_scale_gif, content.preview, scale)
    return web.Response(body=data, content_type=content.preview_type,
                        headers={"Cache-Control": "max-age=300"})


def _scale_gif(data: bytes, scale: int) -> bytes:
    from .render.encode import gif_frames
    frames = gif_frames(data)
    big = [f.convert("RGB").resize((f.width * scale, f.height * scale), Image.NEAREST) for f, _ in frames]
    if len(big) == 1:
        buf = io.BytesIO()
        big[0].save(buf, "PNG")
        return buf.getvalue()
    return to_gif(big, [d for _, d in frames])


@routes.post("/api/countdown")
async def countdown(request: web.Request) -> web.Response:
    b = bridge(request)
    data = await body_json(request)
    name = "countdown_phrase" if data.pop("style", "card") == "phrase" else "countdown"
    params = _effect_params(data)
    seed = int(params.pop("seed", time.time()))
    content = await asyncio.to_thread(content_mod.effect, name, params, b.display.width, b.display.height,
                                      seed=seed)
    return await _show(request, content, data)


@routes.post("/api/clock")
async def clock(request: web.Request) -> web.Response:
    b = bridge(request)
    data = await body_json(request)
    content = content_mod.clock(int(data.get("style", 1)), as_bool(data.get("show_date"), True),
                                as_bool(data.get("format_24"), True), b.display.width, b.display.height)
    return await _show(request, content, data)


@routes.post("/api/brightness")
async def brightness(request: web.Request) -> web.Response:
    data = await body_json(request)
    level = int(data.get("level", data.get("brightness", -1)))
    if not 0 <= level <= 100:
        raise ValueError("level must be 0-100")
    await bridge(request).display.set_brightness(level)
    return ok({"brightness": level})


@routes.post("/api/power")
async def power(request: web.Request) -> web.Response:
    data = await body_json(request)
    b = bridge(request)
    on = as_bool(data.get("on"), True) if "on" in data else not b.display.state.get("power", True)
    await b.display.set_power(on)
    if on:
        b.rotation.resume()
    return ok({"power": on})


@routes.post("/api/orientation")
async def orientation(request: web.Request) -> web.Response:
    data = await body_json(request)
    value = int(data.get("value", data.get("orientation", -1)))
    if not 0 <= value <= 3:
        raise ValueError("value must be 0-3")
    await bridge(request).display.set_orientation(value)
    return ok({"orientation": value})


@routes.post("/api/notify")
async def notify(request: web.Request) -> web.Response:
    b = bridge(request)
    data = await body_json(request)
    text = str(data.get("text", "")).strip()
    duration = max(2.0, min(600.0, float(data.get("duration", 15))))
    if data.get("effect"):
        params = dict(data.get("params") or {})
        if text:
            params.setdefault("text", text)
        content = await asyncio.to_thread(content_mod.effect, data["effect"], params,
                                          b.display.width, b.display.height, use_cache=False)
    else:
        if not text:
            raise ValueError("Give some text (or an effect) to show")
        content = content_mod.native_text(text, colour=data.get("colour", "#ffd000"),
                                          background=data.get("background") or None,
                                          animation=data.get("animation", "scroll_left"),
                                          speed=int(data.get("speed", 85)),
                                          width=b.display.width, height=b.display.height)
    await b.rotation.interrupt(content, duration)
    return ok({"showing": content.label, "for": duration})


# ---------------------------------------------------------------------------- rotation

@routes.get("/api/rotation")
async def rotation_get(request: web.Request) -> web.Response:
    return ok(bridge(request).rotation.status())


@routes.put("/api/rotation")
async def rotation_put(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except json.JSONDecodeError:
        raise ValueError("Body must be JSON") from None
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("Send a list of items, or {\"items\": [...]}")
    rot = bridge(request).rotation
    rot.set_items(items)
    return ok(rot.status())


@routes.post("/api/rotation/{action}")
async def rotation_action(request: web.Request) -> web.Response:
    rot = bridge(request).rotation
    action = request.match_info["action"]
    data = await body_json(request)
    if action == "start":
        rot.start()
    elif action == "stop":
        rot.stop()
    elif action == "pause":
        rot.pause(float(data["seconds"]) if data.get("seconds") else None)
    elif action == "resume":
        rot.resume()
    elif action == "next":
        rot.next()
    elif action == "reset":
        rot.reset_items()
    else:
        raise KeyError(f"Unknown action {action} (start, stop, pause, resume, next, reset)")
    return ok(rot.status())


# ---------------------------------------------------------------------------- live frames

@routes.post("/api/frame")
async def frame(request: web.Request) -> web.Response:
    b = bridge(request)
    raw = await request.read()
    w, h = b.display.width, b.display.height
    if len(raw) == w * h * 3:
        img = Image.frombytes("RGB", (w, h), raw)
    else:
        try:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:  # noqa: BLE001
            raise ValueError(f"Send {w * h * 3} bytes of raw RGB, or an image") from None
    b.rotation.hold_for_manual(hold_of(dict(request.query)))
    b.display.push_frame(img)
    return ok(b.display.live_stats)


def _pixel_list(items: Any, w: int, h: int) -> list[tuple[int, int, tuple[int, int, int]]]:
    if not isinstance(items, list) or not items:
        raise ValueError('Send {"pixels": [[x, y, "#rrggbb"], ...]}')
    if len(items) > w * h:
        raise ValueError(f"At most {w * h} pixels at a time")
    out = []
    for item in items:
        if not (isinstance(item, (list, tuple)) and len(item) == 3):
            raise ValueError("Each pixel is [x, y, colour]")
        x, y = int(item[0]), int(item[1])
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError(f"Pixel {x},{y} is off the panel ({w}x{h})")
        colour = tuple(item[2]) if isinstance(item[2], list) else item[2]
        out.append((x, y, parse_colour(colour)))
    return out


@routes.post("/api/pixels")
async def pixels(request: web.Request) -> web.Response:
    """Set individual pixels: a few as set_pixel commands, more than that as one picture."""
    b = bridge(request)
    data = await body_json(request)
    items = _pixel_list(data.get("pixels"), b.display.width, b.display.height)
    b.rotation.hold_for_manual(hold_of(data))
    started = time.monotonic()
    sent_as = await b.display.set_pixels(items, clear=as_bool(data.get("clear")))
    return ok({"pixels": len(items), "sent_as": sent_as, "seconds": round(time.monotonic() - started, 2)})


@routes.post("/api/live/stop")
async def live_stop(request: web.Request) -> web.Response:
    b = bridge(request)
    await b.display.stop_live()
    b.rotation.resume()
    return ok()


# ---------------------------------------------------------------------------- media and admin

@routes.get("/api/media")
async def media_list(request: web.Request) -> web.Response:
    d = bridge(request).media_dir
    files = sorted(p.name for p in d.iterdir() if p.is_file()) if d.exists() else []
    return ok(files)


@routes.post("/api/media/{name}/show")
async def media_show(request: web.Request) -> web.Response:
    b = bridge(request)
    path = b.media_dir / Path(request.match_info["name"]).name
    if not path.is_file():
        raise KeyError(f"No such file: {path.name}")
    data = await body_json(request)
    source = {"type": "file", "path": str(path), "fit": data.get("fit", "contain")}
    content = await asyncio.to_thread(content_mod.from_source, source, b.display.width, b.display.height)
    return await _show(request, content, data)


@routes.delete("/api/media/{name}")
async def media_delete(request: web.Request) -> web.Response:
    path = bridge(request).media_dir / Path(request.match_info["name"]).name
    if not path.is_file():
        raise KeyError(f"No such file: {path.name}")
    path.unlink()
    return ok()


@routes.post("/api/reconnect")
async def reconnect(request: web.Request) -> web.Response:
    bridge(request).link.reconnect_now()
    return ok()


@routes.post("/api/raw")
async def raw(request: web.Request) -> web.Response:
    """Advanced: send one framed message as hex and return the reply."""
    data = await body_json(request)
    message = bytes.fromhex(str(data.get("hex", "")).replace(" ", ""))
    if len(message) < 4 or int.from_bytes(message[:2], "little") != len(message):
        raise ValueError("hex must be one complete message whose first two bytes are its length")
    reply = await bridge(request).link.send(message, retries=0, wait=5)
    return ok({"reply": reply.hex() if reply else None})


# ---------------------------------------------------------------------------- WLED JSON shim

def _wled_state(b: "Bridge") -> dict:
    d = b.display
    level = d.state.get("brightness", 60) or 0
    src = d.current.source if d.current else {}
    names = list(REGISTRY)
    fx = names.index(src["name"]) if src.get("type") == "effect" and src.get("name") in names else 0
    colour = parse_colour(src.get("colour"), (255, 160, 0)) if src.get("type") == "text" else (255, 160, 0)
    return {
        "on": bool(d.state.get("power", True)),
        "bri": round(level * 255 / 100),
        "transition": 0,
        "ps": -1,
        "pl": -1,
        "live": d.live,
        "seg": [{"id": 0, "start": 0, "stop": d.width * d.height, "len": d.width * d.height,
                 "on": bool(d.state.get("power", True)), "bri": 255, "fx": fx, "sx": 128, "ix": 128,
                 "pal": 0, "col": [list(colour), [0, 0, 0], [0, 0, 0]],
                 "n": src.get("text", "") if src.get("type") == "text" else ""}],
    }


def _wled_info(b: "Bridge") -> dict:
    d = b.display
    return {"ver": f"ipixel-bridge-{__version__}", "vid": 0, "name": "iPixel panel",
            "brand": "ipixel-bridge", "product": "iPixel Color", "arch": "linux",
            "leds": {"count": d.width * d.height, "rgbw": False, "wv": False, "cct": False,
                     "matrix": {"w": d.width, "h": d.height}, "fps": round(d.live_stats.get("fps", 0))},
            "live": d.live, "fxcount": len(REGISTRY), "palcount": 1,
            "udpport": b.config["realtime"].get("wled_udp_port", 21324)}


def _wled_individual(spec: list, w: int, h: int) -> list[tuple[int, int, tuple[int, int, int]]]:
    """WLED's per-LED "i" list: colours in order, an index then a colour, or start, stop, colour."""
    wanted: dict[int, Any] = {}
    pos, i = 0, 0
    while i < len(spec):
        item = spec[i]
        if isinstance(item, int):
            if i + 2 < len(spec) and isinstance(spec[i + 1], int):
                for n in range(item, spec[i + 1]):
                    wanted[n] = spec[i + 2]
                pos, i = spec[i + 1], i + 3
            else:
                pos, i = item, i + 1
            continue
        wanted[pos] = item
        pos, i = pos + 1, i + 1
    out = []
    for n, colour in wanted.items():
        if 0 <= n < w * h:
            colour = tuple(colour[:3]) if isinstance(colour, list) else colour
            out.append((n % w, n // w, parse_colour(colour)))
    if not out:
        raise ValueError("No LEDs on the panel in seg.i")
    return out


@routes.get("/json")
async def wled_all(request: web.Request) -> web.Response:
    b = bridge(request)
    return web.json_response({"state": _wled_state(b), "info": _wled_info(b), "effects": list(REGISTRY),
                              "palettes": ["Default"]})


@routes.get("/json/state")
async def wled_state_get(request: web.Request) -> web.Response:
    return web.json_response(_wled_state(bridge(request)))


@routes.get("/json/info")
async def wled_info(request: web.Request) -> web.Response:
    return web.json_response(_wled_info(bridge(request)))


@routes.get("/json/effects")
async def wled_effects(request: web.Request) -> web.Response:
    return web.json_response(list(REGISTRY))


@routes.get("/json/palettes")
async def wled_palettes(request: web.Request) -> web.Response:
    return web.json_response(["Default"])


@routes.post("/json")
@routes.post("/json/state")
async def wled_state_post(request: web.Request) -> web.Response:
    """Enough of WLED's JSON API for scripts that set on/off, brightness, text or an effect."""
    b = bridge(request)
    try:
        data = await request.json()
    except json.JSONDecodeError:
        raise ValueError("Body must be JSON") from None
    if "state" in data and isinstance(data["state"], dict):
        data = data["state"]
    if "on" in data:
        on = (not b.display.state.get("power", True)) if data["on"] == "t" else bool(data["on"])
        await b.display.set_power(on)
        if on:
            b.rotation.resume()
    if "bri" in data:
        await b.display.set_brightness(round(int(data["bri"]) * 100 / 255))
    segs = data.get("seg")
    seg = segs[0] if isinstance(segs, list) and segs else segs if isinstance(segs, dict) else None
    if seg:
        colour = None
        if isinstance(seg.get("col"), list) and seg["col"] and isinstance(seg["col"][0], list):
            colour = "#%02x%02x%02x" % tuple(seg["col"][0][:3])
        names = list(REGISTRY)
        if isinstance(seg.get("i"), list) and seg["i"]:
            w, h = b.display.width, b.display.height
            b.rotation.hold_for_manual(None)
            await b.display.set_pixels(_wled_individual(seg["i"], w, h))
        elif seg.get("n"):
            content = content_mod.native_text(str(seg["n"]), colour=colour or "#ffffff",
                                              animation="scroll_left",
                                              speed=int(seg.get("sx", 200) * 100 / 255) if "sx" in seg else 80,
                                              width=b.display.width, height=b.display.height)
            b.rotation.hold_for_manual(None)
            await b.display.show(content)
        elif "fx" in seg and isinstance(seg["fx"], int) and 0 <= seg["fx"] < len(names):
            params = {}
            fx = get_effect(names[seg["fx"]])
            if colour and any(p.name == "colour" for p in fx.params):
                params["colour"] = colour
            content = await asyncio.to_thread(content_mod.effect, fx.name, params,
                                              b.display.width, b.display.height)
            b.rotation.hold_for_manual(None)
            await b.display.show(content)
    if data.get("v"):
        return web.json_response(_wled_state(b))
    return web.json_response({"success": True})


def make_app(b: "Bridge") -> web.Application:
    app = web.Application(middlewares=[errors, auth], client_max_size=20 * 1024 * 1024)
    app[BRIDGE] = b
    app.add_routes(routes)
    return app
