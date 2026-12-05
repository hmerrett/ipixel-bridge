"""Configuration, read from a TOML file. Every setting has a default."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Optional

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

DEFAULTS: dict[str, Any] = {
    "panel": {
        "address": "",
        "adapter": "",
        "width": 0,           # 0 = use the size the panel reports
        "height": 0,
        "orientation": -1,    # -1 = leave alone, 0-3 = set on every connect
        "brightness": 60,     # used until something else is chosen
        "ack_timeout": 5.0,
    },
    "http": {
        "host": "0.0.0.0",
        "port": 9616,
        "token": "",          # if set, changes need "Authorization: Bearer <token>"
    },
    "general": {
        "timezone": "Europe/London",
        "state_file": "state.json",
        "media_dir": "media",
        "manual_hold": 300,   # seconds the rotation pauses after something is pushed by hand
        "max_gif_kb": 200,
    },
    "rotation": {
        "enabled": True,
        "items": [],          # empty = the built-in festive rotation
    },
    "night": {
        "enabled": False,
        "start": "23:30",
        "end": "07:00",
        "mode": "off",        # off or dim
        "brightness": 5,
    },
    "realtime": {
        "enabled": False,
        "ddp_port": 4048,
        "wled_udp_port": 21324,
        "timeout": 5.0,       # seconds without packets before normal service resumes
        "serpentine": False,  # the sender treats the panel as one zigzag strip
    },
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Config(dict):
    path: Optional[Path] = None

    @property
    def base_dir(self) -> Path:
        return self.path.parent if self.path else Path.cwd()

    def resolve(self, value: str) -> Path:
        p = Path(os.path.expanduser(value))
        return p if p.is_absolute() else self.base_dir / p


def load(path: Optional[str] = None) -> Config:
    data: dict[str, Any] = {}
    cfg_path = Path(path).expanduser().resolve() if path else None
    if cfg_path:
        with open(cfg_path, "rb") as fh:
            data = tomllib.load(fh)
    cfg = Config(_merge(DEFAULTS, data))
    cfg.path = cfg_path
    env = os.environ
    if env.get("IPIXEL_ADDRESS"):
        cfg["panel"]["address"] = env["IPIXEL_ADDRESS"]
    if env.get("IPIXEL_PORT"):
        cfg["http"]["port"] = int(env["IPIXEL_PORT"])
    if env.get("IPIXEL_TOKEN"):
        cfg["http"]["token"] = env["IPIXEL_TOKEN"]
    return cfg
