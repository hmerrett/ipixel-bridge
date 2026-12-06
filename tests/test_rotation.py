from datetime import datetime

import pytest

from ipixel_bridge.display import Display
from ipixel_bridge.rotation import DEFAULT_ITEMS, Rotation, item_active, item_title, normalise_item
from ipixel_bridge.state import State


def at(text):
    return datetime.fromisoformat(text)


def test_date_windows_wrap_round_new_year():
    item = normalise_item({"type": "effect", "name": "fireworks", "between": ["12-27", "01-02"]})
    assert item_active(item, at("2026-12-31T12:00"))
    assert item_active(item, at("2027-01-02T23:59"))
    assert not item_active(item, at("2027-01-03T00:00"))
    assert not item_active(item, at("2026-06-01T12:00"))


def test_hours_wrap_round_midnight():
    item = normalise_item({"type": "clock", "hours": ["22:00", "02:00"]})
    assert item_active(item, at("2026-12-05T23:30"))
    assert item_active(item, at("2026-12-06T01:59"))
    assert not item_active(item, at("2026-12-06T12:00"))


def test_disabled_items_are_skipped():
    assert not item_active(normalise_item({"type": "clock", "enabled": False}), at("2026-12-05T12:00"))


def test_defaults_are_valid_and_include_the_countdown():
    items = [normalise_item(i) for i in DEFAULT_ITEMS]
    assert any(i.get("name") == "countdown" for i in items)
    assert all(i["duration"] >= 3 for i in items)


CARDS = {"Countdown", "Countdown phrase", "Advent countdown"}


def test_the_default_rotation_puts_two_countdown_cards_before_every_scene():
    titles = [item_title(normalise_item(i)) for i in DEFAULT_ITEMS]
    scenes = [(n, t) for n, t in enumerate(titles) if t not in CARDS]
    assert [t for _, t in scenes] == ["snowfall", "christmas_trees", "fairy_lights", "sleigh", "robin",
                                      "fireplace", "starry_night", "marquee", "merry_christmas", "fireworks"]
    for n, title in scenes:
        if title != "fireworks":          # shares its slot with merry_christmas: never on the same day
            assert titles[n - 1] in CARDS and titles[n - 2] in CARDS, title
    assert titles[-2:] == ["merry_christmas", "fireworks"]
    assert sum(t in CARDS for t in titles) == 18
    assert all(a != b for a, b in zip(titles, titles[1:]))     # the cards take turns
    assert all(i["type"] == "effect" for i in DEFAULT_ITEMS)    # no clock


def rotation(saved=None, items=None):
    state = State(None)
    if saved is not None:
        state.update(rotation_items=saved)
    return Rotation(Display(None, state), items=items)


def test_saved_items_that_no_longer_work_are_skipped(caplog):
    rot = rotation(saved=[{"type": "effect", "name": "plasma", "duration": 20},
                          {"type": "effect", "name": "snowfall", "duration": 20}])
    assert [i["name"] for i in rot.items] == ["snowfall"]
    assert "No such effect: plasma" in caplog.text


def test_if_no_saved_items_work_the_default_rotation_runs():
    rot = rotation(saved=[{"type": "effect", "name": "testcard", "duration": 5}])
    assert len(rot.items) == len(DEFAULT_ITEMS)
    assert rotation(saved=[]).items == []           # an empty rotation saved on purpose stays empty


def test_reset_goes_back_to_the_configured_items():
    configured = [{"type": "clock", "duration": 10}]
    rot = rotation(saved=[{"type": "effect", "name": "snowfall", "duration": 20}], items=configured)
    assert rot.items[0]["name"] == "snowfall"
    rot.reset_items()
    assert [i["type"] for i in rot.items] == ["clock"]
    assert rot.display.state.get("rotation_items") is None


@pytest.mark.parametrize("item, message", [
    ({"type": "video"}, "Unknown item type"),
    ({"type": "effect", "name": "nope"}, "No such effect"),
    ({"type": "effect", "name": "snowfall", "params": {"bogus": 1}}, "Unknown parameter"),
    ({"type": "text", "text": "  "}, "needs some text"),
    ({"type": "file"}, "needs a path"),
    ({"type": "clock", "between": ["12-01"]}, "must be a pair"),
])
def test_bad_items(item, message):
    with pytest.raises((ValueError, KeyError), match=message):
        normalise_item(item)


def test_aliases():
    assert normalise_item({"type": "countdown"})["name"] == "countdown"
    assert normalise_item({"type": "image", "path": "x.png"})["type"] == "file"
