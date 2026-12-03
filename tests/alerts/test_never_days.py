# SPDX-License-Identifier: Apache-2.0
"""A kind of radio's text days are a number of days more than 0, "keep" or "never" wherever a
person or a program writes or reads them, so 0 means one thing only: no limit, in the general
retention. An earlier version's 0 in a kind's policy keeps meaning "never": the page's settings
are written "never" when serve starts, a stations file is read as it is (never rewritten), and a
0 given through the CLI or the API is refused, never taken as anything else."""

from __future__ import annotations

import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from wavescribe.app import App
from wavescribe.config import StationsConfig, parse_stations
from wavescribe.radio import bandplan, confirmations
from wavescribe.radio.bandplan import (
    DEFAULT_POLICIES,
    ZERO_DAYS,
    apply_policies,
    check_policies,
    days_out,
    spell_never,
)
from wavescribe.radio.policies import Policies
from wavescribe.settings import Settings, apply_radio_policies


@pytest.fixture(autouse=True)
def default_policies():
    confirmations.load({}, {})
    apply_policies()
    yield
    confirmations.load({}, {})
    apply_policies()  # each test starts from the defaults, and leaves them so


def test_never_and_keep_are_how_a_kinds_days_are_written_and_0_is_refused() -> None:
    ok = {
        "amateur": {"text_days": "never"},
        "utility": {"text_days": "keep"},
        "private": {"text_days": 2.5},
    }
    assert check_policies(ok, "x") == ok
    for given in (0, 0.0):
        with pytest.raises(ValueError) as e:
            check_policies({"amateur": {"text_days": given}}, "radio rules")
        assert str(e.value) == ZERO_DAYS
    assert ZERO_DAYS[0].isupper() and '"never"' in ZERO_DAYS
    for bad in (-1, "forever", "0", True):
        with pytest.raises(ValueError, match='"keep" or "never"'):
            check_policies({"amateur": {"text_days": bad}}, "x")
    # Where an earlier version, or a person, wrote 0 for never, it still reads.
    old = {"amateur": {"text_days": 0}}
    assert check_policies(old, "x", zero_is_never=True) == old


def test_never_and_keep_put_into_effect_what_0_and_none_did_and_round_trip() -> None:
    apply_policies({"amateur": {"text_days": "never"}, "private": {"text_days": "keep"}})
    never, keep = bandplan.POLICIES["amateur"].text_days, bandplan.POLICIES["private"].text_days
    apply_policies({"amateur": {"text_days": 0}, "private": {"text_days": "keep"}})
    assert (never, keep) == (
        bandplan.POLICIES["amateur"].text_days,
        bandplan.POLICIES["private"].text_days,
    )
    assert (never, keep) == (0, None)
    assert bandplan.words_days("amateur") == 0 and "private" in bandplan.caught_classes()
    # As the page and the API show them: written as they are written in.
    assert (days_out(never), days_out(keep), days_out(3)) == ("never", "keep", 3)
    view = bandplan.policy_view(bandplan.POLICIES["amateur"])
    assert view["text_days"] == "never" and view["audio"] is False


def test_never_compares_as_the_shortest_and_keep_as_the_longest_for_confirmations() -> None:
    """Nothing is asked again, or dropped, for the new spelling: "never" is never longer than a
    default, "keep" always is (where the default is a number of days)."""
    assert confirmations.wanted("private", {"text_days": "never"}) == []
    assert confirmations.wanted("utility", {"text_days": "never"}) == []
    assert confirmations.wanted("utility", {"text_days": "keep"}) == ["keep_more"]
    assert confirmations.wanted("private", {"text_days": 1}) == ["keep_more"]
    assert confirmations.wanted("amateur", {"text_days": "keep"}) == []  # its words never ask
    # A choice held by the migration: "never" is never held, "keep" is, as None was.
    for policy, held in (("never", None), (0, None), ("keep", "keep")):
        d = {"radio": {"policy": {"utility": {"text_days": policy}}}}
        confirmations.migrate(d, [])
        assert (d["radio"].get("held") or {}).get("utility") == held


def test_the_pages_0_is_written_never_when_serve_starts_and_keeps_its_meaning(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ui.toml"
    path.write_text(
        "[radio.policy.amateur]\ntext_days = 0\naudio = false\n\n"
        '[radio.policy.private]\ntext_days = "keep"\n\n'
        "[retention]\ntext_days = 0\n"
    )
    settings = Settings(path)
    base = StationsConfig(stations=(), path=tmp_path / "stations.toml")
    # read before serve: 0 still means never
    apply_radio_policies(base, settings.snapshot(), Policies())
    before = dict(bandplan.POLICIES)
    assert before["amateur"].text_days == 0
    App._spell_never(SimpleNamespace(settings=settings))  # type: ignore[arg-type]
    saved = tomllib.loads(path.read_text())
    assert saved["radio"]["policy"] == {
        "amateur": {"text_days": "never", "audio": False},
        "private": {"text_days": "keep"},
    }
    # the general retention's own: its earlier 0 is written "keep" apart (test_retention_words)
    assert saved["retention"] == {"text_days": 0}
    apply_radio_policies(base, settings.snapshot(), Policies())
    assert dict(bandplan.POLICIES) == before  # the same behaviour before and after
    mtime = path.stat().st_mtime_ns
    App._spell_never(SimpleNamespace(settings=Settings(path)))  # type: ignore[arg-type]
    assert path.stat().st_mtime_ns == mtime  # once: nothing more to write
    assert not spell_never({"radio": {"policy": {"utility": {"text_days": 3}}}})


def test_a_stations_files_0_is_read_as_never_and_left_as_written() -> None:
    raw = {
        "defaults": {"language": "es-ES"},
        "radio": {"policy": {"utility": {"text_days": 0}, "private": {"text_days": "never"}}},
        "station": [{"id": "s", "stream": "http://radio.test/s"}],
    }
    cfg = parse_stations(raw, Path("stations.toml"))
    assert cfg.radio_policies["utility"] == {"text_days": 0}  # as the person wrote it
    assert bandplan.old_never(cfg.radio_policies) == ["utility"]
    apply_policies(dict(cfg.radio_policies))
    assert bandplan.POLICIES["utility"].text_days == 0 == bandplan.POLICIES["private"].text_days
    assert bandplan.POLICIES["amateur"] == DEFAULT_POLICIES["amateur"]


def test_a_held_choice_and_the_line_back_say_never_not_0() -> None:
    confirmations.load({}, {"held": {"private": 5}})
    apply_policies({"private": {"text_days": 5}})
    confirmations.clamp()
    assert confirmations.held_view("private") == {"text_days_held": 5}
    [line] = [w for w in confirmations.lines() if w["kind"] == "private"]
    assert line["back_to_days"] == "never" and "0" not in line["line"]
    assert line["line"].endswith("or none of it is kept again.")
