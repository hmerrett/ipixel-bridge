import pytest
from aiohttp.test_utils import TestClient, TestServer

from ipixel_bridge import config
from ipixel_bridge.api import make_app
from ipixel_bridge.server import Bridge


@pytest.fixture
async def bridge(tmp_path):
    cfg = config.load(None)
    cfg.path = tmp_path / "config.toml"      # state and media then live in tmp_path
    cfg["rotation"]["enabled"] = False      # keep the playlist from changing things mid-test
    b = Bridge(cfg, demo=True)
    b.link.delay = 0
    await b.start()
    await b.link.wait_connected(2)
    yield b
    await b.close()


@pytest.fixture
async def client(bridge):
    c = TestClient(TestServer(make_app(bridge)))
    await c.start_server()
    yield c
    await c.close()
