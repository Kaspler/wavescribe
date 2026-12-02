# SPDX-License-Identifier: Apache-2.0
"""What the stations' RDS said as it changed (radio/rds_changes.py)."""

from wavescribe.radio.rds_changes import RdsChanges


def reading(**fields: object) -> dict[str, object]:
    """An RDS reading as ``RdsInfo.to_dict`` gives it, every field given confirmed."""
    base = {"pi": "2F15", "ps": "EXAMPLE", "pty": 1, "pty_name": "News", "tp": True, "ta": False}
    base.update(fields)
    return {**base, "seen": {k: 1.0 for k in base if k != "pty_name"}}


def test_only_what_changed_and_was_confirmed_is_recorded() -> None:
    log = RdsChanges(clock=lambda: 5.0)
    first = log.observe("fm", reading())
    assert first is not None and first["id"] == 1 and first["time"] == 5.0
    assert first["changed"] == {
        "pi": "2F15",
        "ps": "EXAMPLE",
        "pty": 1,
        "tp": True,
        "ta": False,
        "pty_name": "News",
    }
    assert log.observe("fm", reading()) is None  # nothing new
    assert log.observe("fm", reading(ta=True))["changed"] == {"ta": True}
    unsure = {**reading(ps="NOISE"), "seen": {"pi": 1.0}}  # a name not confirmed yet
    assert log.observe("fm", unsure) is None
    assert log.observe("fm", None) is None and log.observe("fm", {}) is None
    assert log.observe("fm", reading(ta=True, pty=3, pty_name="Information"))["changed"] == {
        "pty": 3,
        "pty_name": "Information",
    }


def test_a_decoder_starting_again_records_nothing_until_it_has_confirmed_a_field() -> None:
    log = RdsChanges()
    log.observe("fm", reading(rt="Now: the news"))
    fresh = {"pi": None, "ps": None, "tp": False, "ta": False, "rt": None, "seen": {}}
    assert log.observe("fm", fresh) is None
    assert log.observe("fm", reading(rt="Now: the news")) is None


def test_changes_are_read_after_one_by_station_and_kept_bounded() -> None:
    log = RdsChanges(kept=3)
    for n in range(4):
        log.observe("a", reading(rt=f"text {n}"))
        log.observe("b", reading(rt=f"text {n}"))
    assert log.latest == 8
    kept = log.since()
    assert [c["id"] for c in kept] == [6, 7, 8]
    assert [c["id"] for c in log.since(after=6)] == [7, 8]
    assert [c["station"] for c in log.since(stations={"a"})] == ["a"]
    assert len(log.since(limit=1)) == 1
