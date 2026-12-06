import asyncio
import io

from PIL import Image

from ipixel_bridge import protocol


def cmds(bridge):
    return bridge.link.commands()


async def test_status(client, bridge):
    r = await client.get("/api/status")
    body = await r.json()
    assert r.status == 200 and body["ok"]
    s = body["result"]
    assert s["link"]["connected"] and s["display"]["width"] == 96 and s["display"]["height"] == 16
    assert s["countdown"]["occasion"] in ("christmas", "christmas_day", "new_year", "happy_new_year")


async def test_web_page_and_index(client):
    r = await client.get("/")
    assert r.status == 200 and "iPixel bridge" in await r.text()
    r = await client.get("/api")
    assert "POST /api/text" in (await r.json())["result"]["endpoints"]


async def test_native_text(client, bridge):
    r = await client.post("/api/text", json={"text": "Hello", "colour": "#00ff00"})
    assert r.status == 200
    assert protocol.CMD_TEXT.hex() in cmds(bridge)
    assert bridge.display.current.kind == "text"
    assert bridge.state.get("last_source")["text"] == "Hello"


async def test_text_needs_text(client):
    r = await client.post("/api/text", json={"text": ""})
    assert r.status == 400


async def test_effect_and_manual_hold(client, bridge):
    bridge.rotation.start()
    r = await client.post("/api/effects/marquee", json={"hold": 60})
    assert r.status == 200
    assert cmds(bridge)[-1] == protocol.CMD_GIF.hex()
    assert bridge.rotation.mode == "paused" and bridge.rotation.hold_until is not None


async def test_effect_errors(client):
    assert (await client.post("/api/effects/nope")).status == 404
    assert (await client.post("/api/effects/snowfall", json={"params": {"bogus": 1}})).status == 400


async def test_effect_preview(client):
    r = await client.get("/api/effects/marquee/preview.gif?scale=2")
    data = await r.read()
    assert r.headers["Content-Type"] == "image/gif"
    img = Image.open(io.BytesIO(data))
    small = Image.open(io.BytesIO(await (await client.get("/api/effects/marquee/preview.gif")).read()))
    assert img.size == (192, 32) and small.size == (96, 16)
    assert img.n_frames == small.n_frames > 1


async def test_brightness_power_orientation(client, bridge):
    assert (await client.post("/api/brightness", json={"level": 150})).status == 400
    assert (await client.post("/api/brightness", json={"level": 30})).status == 200
    assert bridge.state.get("brightness") == 30
    r = await client.post("/api/power", json={"on": False})
    assert (await r.json())["result"]["power"] is False and bridge.state.get("power") is False
    r = await client.post("/api/power")        # no "on": toggles
    assert (await r.json())["result"]["power"] is True
    assert (await client.post("/api/orientation", json={"value": 2})).status == 200
    assert bridge.link.sent[-1] == protocol.set_orientation(2)


async def test_image_upload_and_media(client, bridge):
    buf = io.BytesIO()
    Image.new("RGB", (200, 50), (255, 0, 0)).save(buf, "PNG")
    r = await client.post("/api/image?save=1&name=red&fit=cover", data=buf.getvalue())
    assert r.status == 200
    assert (bridge.media_dir / "red.png").exists()
    files = (await (await client.get("/api/media")).json())["result"]
    assert files == ["red.png"]
    assert (await client.post("/api/media/red.png/show")).status == 200
    assert (await client.delete("/api/media/red.png")).status == 200
    assert (await client.post("/api/media/red.png/show")).status == 404


async def test_animated_gif_upload(client, bridge):
    frames = [Image.new("RGB", (32, 8), (n * 40, 0, 0)) for n in range(5)]
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=120, loop=0)
    r = await client.post("/api/image", data=buf.getvalue())
    result = (await r.json())["result"]
    assert result["kind"] == "gif" and result["frames"] == 5


async def test_rubbish_image(client):
    assert (await client.post("/api/image", data=b"not an image")).status == 400


async def test_pixels_use_fun_mode_and_leave_it_afterwards(client, bridge):
    r = await client.post("/api/pixels", json={"pixels": [[0, 0, "#ffff00"], [95, 15, [0, 0, 255]]]})
    assert r.status == 200
    sent = cmds(bridge)
    assert protocol.CMD_FUN_MODE.hex() in sent and sent.count(protocol.CMD_PIXEL.hex()) == 2
    assert bridge.link.sent[sent.index(protocol.CMD_FUN_MODE.hex())] == protocol.set_fun_mode(True)
    assert (await client.post("/api/pixels", json={"pixels": [[96, 0, "red"]]})).status == 400
    await client.post("/api/effects/marquee")
    assert protocol.set_fun_mode(False) in bridge.link.sent


def pixel_writes(bridge):
    return [m for m in bridge.link.sent if protocol.command_id(m) == protocol.CMD_PIXEL]


async def test_pixels_only_send_what_changed(bridge):
    d = bridge.display
    assert await d.set_pixels([(0, 0, (255, 0, 0)), (1, 0, (0, 255, 0))]) == "set_pixel"
    bridge.link.sent.clear()
    assert await d.set_pixels([(1, 0, (0, 255, 0)), (2, 0, (0, 0, 255))]) == "set_pixel"
    assert bridge.link.sent == [protocol.set_pixel(2, 0, (0, 0, 255))]   # no fun mode again
    img = Image.open(io.BytesIO(d.preview()[0])).convert("RGB")
    assert [img.getpixel((x, 0)) for x in range(4)] == [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)]


async def test_pixels_clear_restarts_fun_mode_when_that_is_quicker(bridge):
    d = bridge.display
    await d.set_pixels([(x, 3, (255, 255, 255)) for x in range(6)])
    bridge.link.sent.clear()
    await d.set_pixels([(50, 8, (255, 0, 0))], clear=True)
    # one write to blank the screen beats six writes turning pixels off
    assert bridge.link.sent == [protocol.set_fun_mode(False), protocol.set_fun_mode(True),
                                protocol.set_pixel(50, 8, (255, 0, 0))]
    bridge.link.sent.clear()
    await d.set_pixels([(51, 8, (255, 0, 0))], clear=True)
    assert bridge.link.sent == [protocol.set_pixel(50, 8, (0, 0, 0)), protocol.set_pixel(51, 8, (255, 0, 0))]


async def test_many_pixels_go_as_one_picture(client, bridge):
    row = [[x, 5, "#ff8000"] for x in range(40)]
    body = await (await client.post("/api/pixels", json={"pixels": row})).json()
    assert body["result"]["sent_as"] == "picture"
    assert not pixel_writes(bridge) and protocol.CMD_PNG.hex() in cmds(bridge)
    assert not bridge.display.fun_mode
    bridge.link.sent.clear()
    # one more pixel: going back to fun mode would mean redrawing all 41, so a picture again
    await client.post("/api/pixels", json={"pixels": [[40, 5, "#ff8000"]]})
    assert not pixel_writes(bridge) and protocol.CMD_PNG.hex() in cmds(bridge)
    img = Image.open(io.BytesIO(bridge.display.preview()[0])).convert("RGB")
    assert img.getpixel((40, 5)) == (255, 128, 0) and img.getpixel((41, 5)) == (0, 0, 0)


async def test_a_new_drawing_starts_on_black(bridge):
    d = bridge.display
    await d.set_pixels([(0, 0, (255, 0, 0))])
    await d.show(__import__("ipixel_bridge.content", fromlist=["x"]).effect("marquee", {}, 96, 16))
    bridge.link.sent.clear()
    await d.set_pixels([(5, 5, (0, 255, 0))])
    assert bridge.link.sent == [protocol.set_fun_mode(True), protocol.set_pixel(5, 5, (0, 255, 0))]
    img = Image.open(io.BytesIO(d.preview()[0])).convert("RGB")
    assert img.getpixel((0, 0)) == (0, 0, 0)


async def test_reconnect_puts_a_drawing_back_as_a_picture(bridge):
    d = bridge.display
    await d.set_pixels([(7, 7, (255, 255, 0))])
    assert d.fun_mode
    bridge.link.drop()
    bridge.link.sent.clear()
    await bridge.link.connect()
    sent = bridge.link.sent
    assert sent[0] == protocol.set_fun_mode(False) and protocol.command_id(sent[-1]) == protocol.CMD_PNG
    assert not d.fun_mode
    bridge.link.sent.clear()
    await d.set_pixels([(8, 7, (255, 255, 0))])   # back into fun mode, redrawing both
    assert bridge.link.sent == [protocol.set_fun_mode(True), protocol.set_pixel(7, 7, (255, 255, 0)),
                                protocol.set_pixel(8, 7, (255, 255, 0))]


async def test_rotation_api(client, bridge):
    r = await client.put("/api/rotation", json={"items": [{"type": "clock", "duration": 5},
                                                          {"type": "countdown", "duration": 10}]})
    assert r.status == 200 and len((await r.json())["result"]["items"]) == 2
    assert bridge.state.get("rotation_items")[1]["name"] == "countdown"
    assert (await client.put("/api/rotation", json={"items": [{"type": "nope"}]})).status == 400
    assert (await client.post("/api/rotation/start")).status == 200 and bridge.rotation.mode == "running"
    assert (await client.post("/api/rotation/pause", json={"seconds": 30})).status == 200
    assert bridge.rotation.mode == "paused"
    assert (await client.post("/api/rotation/stop")).status == 200 and bridge.rotation.mode == "stopped"
    assert (await client.post("/api/rotation/reset")).status == 200
    assert bridge.state.get("rotation_items") is None
    assert (await client.post("/api/rotation/dance")).status == 404


async def test_rotation_shows_items(bridge):
    bridge.rotation.set_items([{"type": "effect", "name": "marquee", "duration": 3}])
    bridge.rotation.start()
    bridge.rotation.start_task()
    for _ in range(50):
        if bridge.display.current is not None:
            break
        await asyncio.sleep(0.05)
    assert bridge.display.current.label == "Marquee"
    assert bridge.rotation.current["title"] == "marquee"


async def test_notification_puts_things_back(client, bridge):
    await client.post("/api/effects/marquee", json={"hold": 0})
    r = await client.post("/api/notify", json={"text": "Ding dong", "duration": 2})
    assert r.status == 200 and bridge.display.current.kind == "text"
    await asyncio.sleep(2.3)
    assert bridge.display.current.label == "Marquee"


async def test_panel_errors_map_to_http_codes(client, bridge):
    bridge.link.reject_next = 50
    r = await client.post("/api/effects/marquee")
    assert r.status == 504
    bridge.link.reject_next = 0
    bridge.link.drop()
    r = await client.post("/api/text", json={"text": "anyone there?"})
    assert r.status == 503


async def test_token(client, bridge):
    bridge.config["http"]["token"] = "s3cret"
    assert (await client.post("/api/brightness", json={"level": 10})).status == 401
    assert (await client.get("/api/status")).status == 200
    r = await client.post("/api/brightness", json={"level": 10}, headers={"Authorization": "Bearer s3cret"})
    assert r.status == 200
    assert (await client.post("/api/brightness?token=s3cret", json={"level": 11})).status == 200


async def test_wled_json(client, bridge):
    r = await client.post("/json/state", json={"on": False, "bri": 128, "v": True})
    state = await r.json()
    assert state["on"] is False and state["bri"] == 128
    assert bridge.state.get("brightness") == 50
    r = await client.post("/json/state", json={"on": "t"})
    assert bridge.state.get("power") is True
    await client.post("/json/state", json={"seg": [{"n": "Hello WLED", "col": [[255, 0, 0]]}]})
    assert bridge.display.current.kind == "text"
    await client.post("/json/state", json={"seg": {"fx": list(__import__("ipixel_bridge.effects", fromlist=["REGISTRY"]).REGISTRY).index("marquee")}})
    assert bridge.display.current.label == "Marquee"
    r = await client.post("/json/state", json={"seg": {"i": [0, "FF0000", 2, 5, [0, 255, 0]]}})
    assert r.status == 200
    assert cmds(bridge).count(protocol.CMD_PIXEL.hex()) == 4
    info = await (await client.get("/json/info")).json()
    assert info["leds"]["matrix"] == {"w": 96, "h": 16}
    assert "snowfall" in await (await client.get("/json/effects")).json()


async def test_live_frames(client, bridge):
    raw = bytes([255, 0, 0]) * (96 * 16)
    r = await client.post("/api/frame", data=raw)
    assert r.status == 200
    for _ in range(40):
        if bridge.display.live_stats["frames_sent"]:
            break
        await asyncio.sleep(0.05)
    assert bridge.display.live and bridge.display.live_stats["frames_sent"] == 1
    assert (await client.post("/api/live/stop")).status == 200
    assert not bridge.display.live


async def test_reconnect_restores_settings(bridge):
    await bridge.display.set_brightness(42)
    await bridge.display.show(__import__("ipixel_bridge.content", fromlist=["x"]).effect("marquee", {}, 96, 16))
    bridge.link.drop()
    bridge.link.sent.clear()
    await bridge.link.connect()
    sent = bridge.link.sent
    assert protocol.set_brightness(42) in sent
    assert protocol.command_id(sent[-1]) == protocol.CMD_GIF


async def test_rotation_idles_while_the_panel_is_off(client, bridge):
    bridge.rotation.set_items([{"type": "effect", "name": "marquee", "duration": 3}])
    await client.post("/api/power", json={"on": False})
    bridge.rotation.start()
    bridge.rotation.start_task()
    await asyncio.sleep(0.3)
    assert bridge.display.current is None
    await client.post("/api/power", json={"on": True})
    for _ in range(50):
        if bridge.display.current is not None:
            break
        await asyncio.sleep(0.05)
    assert bridge.display.current.label == "Marquee"
