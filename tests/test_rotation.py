from datetime import datetime

import pytest

from ipixel_bridge.rotation import DEFAULT_ITEMS, item_active, normalise_item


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
