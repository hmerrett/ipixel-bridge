"""Command line: serve, scan, bench, render and list effects."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path

from . import __version__


def _setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("bleak").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def cmd_serve(args) -> None:
    from .config import load
    from .server import serve

    cfg = load(args.config or os.environ.get("IPIXEL_CONFIG"))
    if args.address:
        cfg["panel"]["address"] = args.address
    if args.port:
        cfg["http"]["port"] = args.port
    asyncio.run(serve(cfg, demo=args.demo))


def cmd_scan(args) -> None:
    from bleak import BleakScanner

    async def run():
        found = await BleakScanner.discover(timeout=args.timeout, return_adv=True)
        rows = [(d.address, d.name, adv.rssi) for d, adv in found.values() if d.name and d.name.startswith("LED")]
        if not rows:
            print("No iPixel panels found. Is the phone app closed and the panel powered?")
        for address, name, rssi in sorted(rows, key=lambda r: -r[2]):
            print(f"{address}  {name}  RSSI {rssi} dBm")

    asyncio.run(run())


def cmd_effects(args) -> None:
    from .effects import list_effects

    for fx in list_effects():
        params = ", ".join(f"{p['name']}={p['default']!r}" for p in fx["params"])
        print(f"{fx['name']:18s} {fx['title']} [{', '.join(fx['tags'])}]\n{'':18s} {fx['description']}\n"
              f"{'':18s} params: {params}\n")


def cmd_render(args) -> None:
    from .effects import get_effect
    from .render.encode import to_gif, to_png

    params = {}
    for item in args.param or []:
        key, _, value = item.partition("=")
        params[key] = value
    frames, ms = get_effect(args.effect).render(args.width, args.height, params, seed=args.seed)
    if args.scale > 1:
        frames = [f.resize((f.width * args.scale, f.height * args.scale), 0) for f in frames]
    out = Path(args.output or f"{args.effect}.gif")
    out.write_bytes(to_gif(frames, ms) if len(frames) > 1 else to_png(frames[0]))
    print(f"Wrote {out} ({len(frames)} frames, {ms} ms each, {out.stat().st_size / 1024:.1f} KB)")


def cmd_bench(args) -> None:
    from .bench import run_bench

    result = asyncio.run(run_bench(args.address, quick=args.quick))
    print(json.dumps(result, indent=2))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="ipixel-bridge", description="Drive an iPixel Color LED panel over HTTP.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--log-level", default="INFO")
    sub = ap.add_subparsers(dest="command")

    p = sub.add_parser("serve", help="run the service (the default)")
    p.add_argument("-c", "--config", help="TOML config file")
    p.add_argument("-a", "--address", help="panel Bluetooth address (overrides the config)")
    p.add_argument("-p", "--port", type=int, help="HTTP port (overrides the config)")
    p.add_argument("--demo", action="store_true", help="use a simulated panel instead of Bluetooth")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("scan", help="look for panels nearby")
    p.add_argument("-t", "--timeout", type=float, default=8.0)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("effects", help="list the effects and their parameters")
    p.set_defaults(func=cmd_effects)

    p = sub.add_parser("render", help="render an effect to a GIF file without a panel")
    p.add_argument("effect")
    p.add_argument("-p", "--param", action="append", help="key=value, may be repeated")
    p.add_argument("-o", "--output")
    p.add_argument("--width", type=int, default=96)
    p.add_argument("--height", type=int, default=16)
    p.add_argument("--scale", type=int, default=1)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("bench", help="measure what the panel can do (stop the service first)")
    p.add_argument("-a", "--address", required=True)
    p.add_argument("--quick", action="store_true")
    p.set_defaults(func=cmd_bench)

    args = ap.parse_args(argv)
    _setup_logging(args.log_level)
    if not args.command:   # plain "ipixel-bridge" means serve, with the config from IPIXEL_CONFIG if set
        args.func, args.config, args.address, args.port, args.demo = cmd_serve, None, None, None, False
    args.func(args)


if __name__ == "__main__":
    main()
