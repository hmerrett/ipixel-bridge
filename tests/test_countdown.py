import random
from datetime import date

import pytest

from ipixel_bridge.effects import countdown as cd
from ipixel_bridge.effects import get_effect


@pytest.mark.parametrize("day, expected", [
    (date(2026, 12, 5), 20), (date(2026, 12, 24), 1), (date(2026, 12, 25), 0),
    (date(2026, 12, 26), 364), (date(2027, 1, 1), 358), (date(2028, 2, 29), 300),
])
def test_days_until_christmas(day, expected):
    assert cd.days_until_christmas(day) == expected


@pytest.mark.parametrize("day, target, expected", [
    (date(2026, 12, 5), "auto", ("christmas", 20)),
    (date(2026, 12, 25), "auto", ("christmas_day", 0)),
    (date(2026, 12, 27), "auto", ("new_year", 5)),
    (date(2027, 1, 1), "auto", ("happy_new_year", 0)),
    (date(2027, 1, 2), "auto", ("christmas", 357)),
    (date(2026, 12, 5), "new_year", ("new_year", 27)),
    (date(2027, 1, 5), "new_year", ("new_year", 361)),
    (date(2026, 12, 27), "christmas", ("christmas", 363)),
])
def test_occasion(day, target, expected):
    assert cd.occasion(day, target) == expected


def test_one_sleep_is_singular():
    rng = random.Random(1)
    for _ in range(200):
        text = cd.phrase_for(1, rng)
        assert "1 sleeps" not in text and "1 days" not in text and "1 nights" not in text
    assert cd.phrase_for(1, rng, phrases=["{N} sleeps to go"]) == "1 sleep to go"
    assert cd.phrase_for(10, rng, phrases=["{N} sleeps to go"]) == "10 sleeps to go"


@pytest.mark.parametrize("day", ["2026-12-05", "2026-12-24", "2026-12-25", "2026-12-28", "2027-01-01", "2027-06-01"])
@pytest.mark.parametrize("name", ["countdown", "countdown_phrase"])
def test_countdown_effects_render_on_any_day(name, day):
    frames, ms = get_effect(name).render(96, 16, {"date": day})
    assert frames and all(f.size == (96, 16) for f in frames)


def test_phrases_fill_in_the_number():
    for phrase in cd.PHRASES + cd.NEW_YEAR_PHRASES:
        assert phrase.count("{N}") == 1
    assert all("Christmas" in p or "Santa" in p for p in cd.PHRASES)
    assert all("New Year" in p for p in cd.NEW_YEAR_PHRASES)
