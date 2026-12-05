import pytest

from ipixel_bridge import content
from ipixel_bridge.effects import REGISTRY, get_effect


@pytest.mark.parametrize("name", list(REGISTRY))
def test_every_effect_renders_at_96x16(name):
    frames, ms = get_effect(name).render(96, 16, {})
    assert frames
    assert all(f.size == (96, 16) and f.mode == "RGB" for f in frames)
    assert 20 <= ms <= 1000


@pytest.mark.parametrize("size", [(64, 16), (32, 32), (64, 64)])
@pytest.mark.parametrize("name", ["snowfall", "fairy_lights", "countdown", "merry_christmas", "sleigh", "testcard"])
def test_other_panel_sizes(name, size):
    frames, _ = get_effect(name).render(*size, {})
    assert all(f.size == size for f in frames)


@pytest.mark.parametrize("name", list(REGISTRY))
def test_gifs_fit_the_upload_limit(name):
    c = content.effect(name, {}, 96, 16, use_cache=False)
    assert c.size <= content.MAX_GIF_BYTES + 16 * 4      # plus the window headers
    assert c.preview and c.kind in ("png", "gif")


def test_unknown_parameters_are_refused():
    with pytest.raises(ValueError, match="Unknown parameter"):
        get_effect("snowfall").coerce({"flaeks": 3})


def test_parameters_are_coerced_and_clamped():
    args = get_effect("snowfall").coerce({"flakes": "500", "ground": "no", "colour": "red", "speed": None})
    assert args["flakes"] == get_effect("snowfall").params[1].max
    assert args["ground"] is False
    assert args["colour"] == (255, 0, 0)
    assert args["speed"] == 1.0


def test_bad_choice():
    with pytest.raises(ValueError):
        get_effect("fairy_lights").coerce({"mode": "disco"})


def test_unknown_effect():
    with pytest.raises(KeyError):
        get_effect("nope")
