"""Wire everything together and run the service."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from typing import Optional

from aiohttp import web

from . import __version__
from . import content as content_mod
from .api import make_app
from .config import Config
from .display import Display
from .effects import countdown as countdown_fx
from .panel import PanelLink
from .realtime import Realtime
from .rotation import Rotation
from .state import State

log = logging.getLogger(__name__)


class Bridge:
    def __init__(self, config: Config, *, demo: bool = False):
        self.config = config
        self.demo = demo
        panel = config["panel"]
        general = config["general"]
        if not panel["address"] and not demo:
            raise SystemExit("No panel address configured (panel.address or IPIXEL_ADDRESS); "
                             "run 'ipixel-bridge scan' to find it")
        countdown_fx.TIMEZONE = general["timezone"]
        if hasattr(time, "tzset"):
            # The panel clock is set from the local time, so make "local" mean the configured zone.
            os.environ["TZ"] = general["timezone"]
            time.tzset()
        content_mod.MAX_GIF_BYTES = int(general["max_gif_kb"]) * 1024
        self.started = time.time()
        self.state = State(config.resolve(general["state_file"]))
        if self.state.get("brightness") is None:
            self.state.update(brightness=int(panel["brightness"]))
        self.media_dir = config.resolve(general["media_dir"])
        if demo:
            from .fake import FakeLink
            self.link = FakeLink(panel["address"], ack_timeout=float(panel["ack_timeout"]),
                                 on_connected=self._on_connected, delay=0.02)
        else:
            self.link = PanelLink(panel["address"], adapter=panel["adapter"] or None,
                                  ack_timeout=float(panel["ack_timeout"]), on_connected=self._on_connected)
        orientation = int(panel["orientation"])
        self.display = Display(self.link, self.state, width=int(panel["width"]), height=int(panel["height"]),
                               orientation=orientation if orientation >= 0 else None)
        rot = config["rotation"]
        self.rotation = Rotation(self.display, items=rot.get("items") or None, enabled=bool(rot.get("enabled", True)),
                                 timezone=general["timezone"], media_dir=self.media_dir, night=config["night"],
                                 manual_hold=float(general["manual_hold"]))
        rt = config["realtime"]
        self.realtime: Optional[Realtime] = Realtime(
            self, ddp_port=int(rt["ddp_port"]), wled_port=int(rt["wled_udp_port"]),
            timeout=float(rt["timeout"]), serpentine=bool(rt["serpentine"])) if rt["enabled"] else None

    async def _on_connected(self) -> None:
        d = self.display
        if d.current is None and self.rotation.mode != "running":
            # After a restart with the rotation stopped, put back whatever was showing last.
            source = self.state.get("last_source")
            if source and source.get("type") in ("effect", "text", "clock", "file"):
                try:
                    d.current = await asyncio.to_thread(content_mod.from_source, source, d.width, d.height)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Could not rebuild the last content shown: %s", exc)
        await d.restore()

    def status(self) -> dict:
        day = countdown_fx.today()
        kind, days = countdown_fx.occasion(day)
        return {
            "version": __version__,
            "uptime": round(time.time() - self.started),
            "countdown": {"today": day.isoformat(), "occasion": kind, "days": days,
                          "days_until_christmas": countdown_fx.days_until_christmas(day)},
            "link": self.link.status(),
            "display": self.display.status(),
            "rotation": {k: v for k, v in self.rotation.status().items() if k != "items"},
            "realtime": self.realtime.status() if self.realtime else {"enabled": False},
        }

    async def start(self) -> None:
        self.link.start()
        self.rotation.start_task()
        if self.realtime:
            await self.realtime.start()

    async def close(self) -> None:
        if self.realtime:
            await self.realtime.close()
        await self.rotation.close()
        await self.display.stop_live()
        await self.link.close()


async def serve(config: Config, *, demo: bool = False) -> None:
    b = Bridge(config, demo=demo)
    app = make_app(b)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    host, port = config["http"]["host"], int(config["http"]["port"])
    site = web.TCPSite(runner, host, port)
    await b.start()
    await site.start()
    log.info("ipixel-bridge %s listening on http://%s:%d for %s", __version__, host, port,
             "a simulated panel" if demo else f"panel {b.link.address}")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()
    log.info("Shutting down")
    await runner.cleanup()
    await b.close()
