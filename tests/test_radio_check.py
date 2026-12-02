# SPDX-License-Identifier: Apache-2.0
"""Check my setup (radio/check.py): each step's findings on fake receivers, with synthetic
sweeps of FM broadcast; and the page's route, which stops what runs on a receiver for the
check and starts it again."""

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.radio import check, service
from wavescribe.radio import scan as scanner
from wavescribe.radio.antennas import Antenna
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.check import OK, PROBLEM, SKIPPED, Check, Subject

SERIAL = "SN0042"
STATIONS = [88.3 + 1.7 * k for k in range(10)]  # MHz: ten stations across the band
OWN = check.OWN_FLOOR_DB["R828D"]

# A world: what a sweep at a gain hears, as (floor dB, [(MHz, dB over the floor)]).
World = Callable[[float], tuple[float, list[tuple[float, float]]]]


def heard_world(snr: float = 25.0, above_own: float = 15.0) -> World:
    """A receiver that hears: ten stations, the floor ``above_own`` over its own at the
    reference gain, everything following the gain."""

    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        return OWN + above_own + (gain - 40.2), [(f, snr) for f in STATIONS]

    return world


def sweep_of(
    lo: int, hi: int, bin_hz: float, floor: float, stations: list[tuple[float, float]]
) -> scanner.Sweep:
    freqs = np.arange(lo, hi, bin_hz, dtype=float)
    rng = np.random.default_rng(7)
    db = floor + rng.normal(0, 0.3, len(freqs))
    for mhz, snr in stations:
        near = np.abs(freqs - mhz * 1e6)
        db = np.where(near <= 75_000, floor + snr - near / 75_000 * 3, db)
    return scanner.Sweep(lo, hi, bin_hz, freqs, db, 1.0)


class FakeProbe(check.Probe):
    def __init__(
        self,
        world: World | None = None,
        *,
        usb: Any = "plugged in",
        seen: int | None = 1,
        held: dict[str, Any] | None = None,
        tool: bool = True,
        tuner: tuple[bool, str | None] = (True, "R828D"),
        fail: Exception | None = None,
        listing: dict[str, str] | None = None,
        names: int = 0,
        gate: threading.Event | None = None,
    ) -> None:
        self.world = world or heard_world()
        self._usb = {SERIAL: None} if usb == "plugged in" else usb
        self._seen, self._held, self._tool, self._tuner = seen, held, tool, tuner
        self.fail, self._listing, self.names, self.gate = fail, listing, names, gate
        self.sweeps: list[float] = []
        self.serial = SERIAL

    def usb(self) -> dict[str, Any] | None:
        return self._usb

    def usb_seen(self) -> int | None:
        return self._seen

    def held(self, serial: str) -> dict[str, Any] | None:
        return self._held

    def tool(self) -> bool:
        return self._tool

    def mac_app(self) -> bool:
        return False

    def listing(self) -> dict[str, str] | None:
        return self._listing

    def tuner(self, serial: str) -> tuple[bool, str | None]:
        return self._tuner

    def sweep(self, serial, lo, hi, *, gain_db, bin_hz, ppm, cancel):  # type: ignore[override]
        assert serial == self.serial
        if self.gate is not None:
            self.gate.wait(5)
        if cancel.is_set():
            raise scanner.Cancelled("cancelled")
        if self.fail is not None:
            raise self.fail
        self.sweeps.append(gain_db)
        floor, stations = self.world(gain_db)
        return sweep_of(lo, hi, bin_hz, floor, stations)

    def name(self, serial, found, *, gain_db, ppm, cancel):  # type: ignore[override]
        for k, s in enumerate(f for f in found if f.mode == "wfm"):
            if k < self.names:
                s.rds = {"ps": f"NAME{k}", "pi": f"P{k}"}


def run(probe: FakeProbe | None = None, **subject: Any) -> dict[str, dict[str, Any]]:
    c = Check(
        Subject(**{"id": "a", "serial": SERIAL, "gain_db": 30.0, "region": "cept", **subject}),
        probe or FakeProbe(),
    )
    c.run()
    assert c.state == "done", c.error
    return {s["id"]: s for s in c.steps}


def stopped_at(steps: dict[str, dict[str, Any]], step: str, finding: str) -> dict[str, Any]:
    """The check found ``finding`` at ``step`` and went no further."""
    order = list(steps)
    assert steps[step]["state"] == PROBLEM and steps[step]["finding"] == finding, steps[step]
    assert all(steps[s]["state"] == SKIPPED for s in order[order.index(step) + 1 :])
    return steps[step]["numbers"]


def test_a_receiver_that_hears_passes_every_step() -> None:
    steps = run()
    assert [s["state"] for s in steps.values()] == [OK] * 7
    assert [s["finding"] for s in steps.values()] == [
        "seen",
        "opened",
        "known",
        "hears",
        "not_overloaded",
        "clean",
        "alone",
    ]
    hears = steps["hears"]["numbers"]
    assert hears["stations"] == 10 and hears["gain_db"] == 29.7  # the tuner's nearest gain
    assert hears["reference"] == {
        "gain_db": 40.2,
        "floor_db": pytest.approx(OWN + 15, abs=0.5),
        "own_db": OWN,
        "above_own_db": pytest.approx(15, abs=0.5),
        "tuner": "R828D",
    }
    assert steps["tuner"]["numbers"]["ranges_mhz"] == [[24.0, 1766.0]]
    over = steps["overload"]["numbers"]
    assert over["lower_gain_db"] == 16.6 and over["snr_gain_db"] == pytest.approx(0, abs=1)
    assert steps["interference"]["numbers"]["spurs_learnt"] is None  # never learnt


# -- 1 and 2: USB, opening it ------------------------------------------------------------------


def test_not_on_usb_says_how_many_others_the_mac_sees() -> None:
    numbers = stopped_at(run(FakeProbe(usb={"OTHER": None}, seen=2)), "usb", "not_seen")
    assert numbers == {"usb_seen": 2}


def test_an_unreadable_usb_list_goes_on_to_open_it() -> None:
    steps = run(FakeProbe(usb=None))  # not macOS, or ioreg failing
    assert steps["usb"]["state"] == SKIPPED and steps["usb"]["finding"] == "unknown"
    assert steps["open"]["finding"] == "opened"


def test_another_program_holding_it_is_named() -> None:
    probe = FakeProbe(held={"program": "SDRApp", "pid": 4321})
    numbers = stopped_at(run(probe), "open", "held_elsewhere")
    assert numbers["program"] == "SDRApp" and numbers["pid"] == 4321 and not numbers["serve"]
    assert probe.sweeps == []  # nothing opened


def test_busy_when_opened_reads_the_holder_again() -> None:
    numbers = stopped_at(run(FakeProbe(fail=scanner.Busy())), "open", "held_elsewhere")
    assert numbers["program"] is None


def test_the_tool_missing() -> None:
    numbers = stopped_at(run(FakeProbe(tool=False)), "open", "tool_missing")
    assert numbers == {"tool": "rtl_power", "mac_app": False}


def test_a_crashing_tool_carries_the_listing_sentence() -> None:
    crash = {"error": "the radio tool stopped unexpectedly", "detail": "SIGSEGV (signal 11)"}
    probe = FakeProbe(
        fail=scanner.ScanError("rtl_power found nothing to report: no output"), listing=crash
    )
    numbers = stopped_at(run(probe), "open", "tool_failed")
    assert numbers["listing"] == crash and "no output" in numbers["detail"]
    summary, fix = check.say({"state": PROBLEM, "finding": "tool_failed", "numbers": numbers})
    assert summary == "the radio tool couldn't open it: the radio tool stopped unexpectedly"
    assert fix.startswith("unplug it")


def test_not_found_when_the_tool_finds_no_such_dongle() -> None:
    gone = scanner.ScanError("rtl_power found nothing to report: No matching devices found")
    stopped_at(run(FakeProbe(fail=gone)), "open", "not_found")


# -- 3: the tuner ------------------------------------------------------------------------------


def test_a_tuner_not_listed_is_taken_as_an_r820t() -> None:
    steps = run(FakeProbe(tuner=(False, None)))
    assert steps["tuner"]["state"] == OK and steps["tuner"]["finding"] == "unlisted"
    assert steps["tuner"]["numbers"]["assumed"] == "R820T"
    # No reference floor for an unknown tuner: the noise isn't measured against one.
    assert steps["hears"]["numbers"]["reference"]["above_own_db"] is None


# -- 4: does it hear FM broadcast? -------------------------------------------------------------


def deaf(floor_above_own: float, stations: int = 0, at_ref: int | None = None) -> World:
    """A receiver that hears ``stations`` (``at_ref`` at the reference gain), its floor
    ``floor_above_own`` over its own at the reference gain."""

    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        n = at_ref if at_ref is not None and 40 <= gain <= 41 else stations
        return OWN + floor_above_own + (gain - 40.2), [(f, 20.0) for f in STATIONS[:n]]

    return world


def test_only_its_own_noise_is_not_connected() -> None:
    numbers = stopped_at(run(FakeProbe(deaf(0.5))), "hears", "not_connected")
    assert numbers["basis"] == "floor" and numbers["stations"] == 0
    assert numbers["reference"]["above_own_db"] == pytest.approx(0.5, abs=0.5)


def test_hearing_at_the_reference_gain_says_the_gain_is_too_low() -> None:
    numbers = stopped_at(
        run(FakeProbe(deaf(10, 0, at_ref=10)), gain_db=3.7), "hears", "gain_too_low"
    )
    assert numbers["hears_at_ref_gain"] is True and numbers["basis"] == "measured"


def test_hearing_at_the_reference_gain_but_not_higher_is_an_overload() -> None:
    numbers = stopped_at(
        run(FakeProbe(deaf(10, 0, at_ref=10)), gain_db=49.6), "hears", "gain_too_high"
    )
    assert numbers["basis"] == "measured" and numbers["gain_db"] == 49.6


def test_strong_noise_drowns_the_stations() -> None:
    numbers = stopped_at(run(FakeProbe(deaf(33, 1))), "hears", "drowned_by_noise")
    assert numbers["stations"] == 1


def test_an_antenna_not_made_for_fm() -> None:
    adsb = Antenna("x", "glass-adsb", place="window")
    numbers = stopped_at(run(FakeProbe(deaf(12, 1)), antenna=adsb), "hears", "wrong_antenna")
    assert numbers["antenna"] == {"kind": "glass-adsb", "place": "window", "fm_fit": "none"}


def test_an_fm_antenna_indoors_then_outdoors() -> None:
    inside = Antenna("x", "fm", place="indoors")
    stopped_at(run(FakeProbe(deaf(12, 1)), antenna=inside), "hears", "indoors")
    outside = Antenna("x", "fm", place="outdoors")
    stopped_at(run(FakeProbe(deaf(12, 1)), antenna=outside), "hears", "weak_antenna")


def test_another_receiver_hearing_through_the_same_antenna_points_at_the_cable() -> None:
    numbers = stopped_at(
        run(
            FakeProbe(deaf(0.5)),
            antenna=Antenna("x", "fm"),
            sharing=("b",),
            others=("b",),
            heard_by={"b": True},
        ),
        "hears",
        "cable_or_splitter",
    )
    assert numbers["same_antenna_heard"] == ["b"]


def test_two_names_read_are_enough_where_stations_are_few() -> None:
    steps = run(FakeProbe(deaf(10, 2), names=2))
    assert steps["hears"]["state"] == OK and steps["hears"]["numbers"]["named"] == 2


def test_with_no_reference_the_setup_says_the_cause() -> None:
    cause = check.deaf_cause
    common = {
        "above_own_db": None,
        "hears_at_ref": False,
        "gain_db": 30,
        "ref_gain_db": 40.2,
        "same_antenna_heard": (),
    }
    assert cause(**common, antenna=None, fit=None) == ("not_connected", "setup")
    assert cause(**common, antenna=Antenna("x", "glass-adsb"), fit="none") == (
        "wrong_antenna",
        "setup",
    )
    assert cause(**common, antenna=Antenna("x", "fm", place="indoors"), fit="suits") == (
        "indoors",
        "setup",
    )
    assert cause(**common, antenna=Antenna("x", "fm"), fit="suits") == ("not_connected", "usual")


# -- 5: overload -------------------------------------------------------------------------------


def test_stations_clearer_with_less_gain_is_an_overload() -> None:
    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        # The floor at full gain is the strong signal's products: they fall three times faster.
        snr = 12.0 if gain >= 29 else 20.0
        return OWN + 20 + (gain - 40.2), [(f, snr) for f in STATIONS]

    numbers = stopped_at(run(FakeProbe(world)), "overload", "overloaded")
    assert numbers["snr_gain_db"] == pytest.approx(8, abs=1)
    assert numbers["suggest_gain_db"] == 16.6 and numbers["stations_at_lower"] == 10
    summary, fix = check.say({"state": PROBLEM, "finding": "overloaded", "numbers": numbers})
    assert "13.1 dB less gain" in summary and fix.startswith("lower its gain to about 16.6 dB")
    assert "filter" in fix


def test_more_stations_with_less_gain_is_an_overload() -> None:
    def world(gain: float) -> tuple[float, list[tuple[float, float]]]:
        # At full gain the products bury the weaker stations; the strongest stand as clear.
        weak = 4.0 if gain >= 29 else 12.0
        return OWN + 20 + (gain - 40.2), [
            (f, 12.0 if k < 6 else weak) for k, f in enumerate(STATIONS)
        ]

    numbers = stopped_at(run(FakeProbe(world)), "overload", "overloaded")
    assert numbers["snr_gain_db"] == pytest.approx(0, abs=1)
    assert numbers["stations_at_gain"] == 6 and numbers["stations_at_lower"] == 10
    summary, _ = check.say({"state": PROBLEM, "finding": "overloaded", "numbers": numbers})
    assert "it hears 10 stations instead of 6" in summary


def test_an_overload_its_detector_saw_counts_too() -> None:
    stopped_at(run(running_overload=True), "overload", "overloaded")


def test_a_low_gain_can_not_be_lowered_to_test() -> None:
    steps = run(FakeProbe(heard_world(snr=25)), gain_db=3.7)
    assert steps["overload"]["state"] == SKIPPED
    assert steps["overload"]["finding"] == "gain_already_low"
    assert steps["interference"]["state"] == OK  # a test not made is no problem


# -- 6: its own interference, the place's noise ------------------------------------------------


def test_a_learnt_line_on_a_kept_station() -> None:
    # A problem to act on that stops nothing: the check goes on to its last step.
    steps = run(
        kept=(("Talk station", 95_000_000, "broadcast"), ("Airport", 120_500_000, "utility")),
        spurs=(95_010_000, 300_000_000),
        spurs_learnt=2,
    )
    step = steps["interference"]
    assert (step["state"], step["finding"]) == (PROBLEM, "spur_on_station")
    numbers = step["numbers"]
    assert numbers["stations"] == ["Talk station"] and numbers["spurs_mhz"] == [95.01]
    assert steps["shared"]["state"] == OK


def test_a_line_on_a_station_of_a_kind_not_given_is_told_only_as_far_as_given() -> None:
    """For a caller given only some kinds of radio, a line on a station of another kind is no
    name and no line; with only such stations, the step reads as clear of its stations."""
    c = Check(
        Subject(
            id="a",
            serial=SERIAL,
            gain_db=30.0,
            region="cept",
            # Hum's kind isn't said: private, though the band plan says broadcast there.
            kept=(("Talk station", 95_000_000, "broadcast"), ("Hum", 96_000_000, "")),
            spurs=(95_010_000, 96_005_000),
            spurs_learnt=2,
        ),
        FakeProbe(),
    )
    c.run()

    def step(kinds: frozenset[str] | None) -> dict[str, Any]:
        return next(s for s in c.view(kinds=kinds)["steps"] if s["id"] == "interference")

    every = step(None)["numbers"]
    assert (every["stations"], every["spurs_mhz"]) == (["Talk station", "Hum"], [95.01, 96.005])
    some = step(frozenset({"broadcast"}))
    assert some["finding"] == "spur_on_station"
    assert (some["numbers"]["stations"], some["numbers"]["spurs_mhz"]) == (
        ["Talk station"],
        [95.01],
    )
    none = step(frozenset({"amateur"}))
    assert (none["state"], none["finding"]) == (OK, "clean")
    assert "stations" not in none["numbers"] and "spurs_mhz" not in none["numbers"]
    assert none["numbers"]["spurs_learnt"] == 2
    assert step(None)["finding"] == "spur_on_station"  # the run itself is as it was
    # What it paused, as its route gives it: "a station", once, for those not given.
    kept = {"talk": ("Talk station", "broadcast"), "hum": ("Hum", "private")}

    def stations_of(ids: Sequence[str]) -> list[Any]:  # "buzz" is gone: of no kind known
        return [
            SimpleNamespace(id=i, name=kept.get(i, (i, None))[0], privacy=kept.get(i, (i, None))[1])
            for i in ids
        ]

    named = ["Talk station", "the spectrum monitor", "Hum", "Buzz"]
    run = service.ReceiverCheck(
        c,
        named,
        stopped={"stations": ["talk", "hum", "buzz"], "monitor": True, "live": False},
        stations_of=stations_of,
    )
    assert run.view(kinds=frozenset({"broadcast"}))["paused"] == [
        "Talk station",
        "a station",
        "the spectrum monitor",
    ]
    assert run.view()["paused"] == named
    # Without a way to find its stations, none is named to a caller given only some kinds.
    alone = service.ReceiverCheck(
        c, named, stopped={"stations": ["talk"], "monitor": False, "live": True}
    )
    assert alone.view(kinds=frozenset({"broadcast"}))["paused"] == [
        "a station",
        "the live receiver",
    ]


def test_a_high_floor_on_a_receiver_that_hears_is_no_problem() -> None:
    # With an antenna the floor is mostly weak stations: a receiver that hears isn't told its
    # place is noisy from it, and the number is still given.
    steps = run(FakeProbe(heard_world(above_own=31)))
    assert steps["interference"]["finding"] == "clean"
    assert steps["interference"]["numbers"]["above_own_db"] == pytest.approx(31, abs=0.5)


# -- 7: antennas shared among receivers --------------------------------------------------------


def test_what_one_antenna_means_for_the_others() -> None:
    fm = Antenna("roof", "fm", place="roof")
    shared = run(antenna=fm, sharing=("b", "c"), others=("b", "c"))["shared"]
    assert shared["finding"] == "shared" and shared["numbers"]["split_loss_db"] == 5.8
    only = run(antenna=fm, others=("b", "c"), others_without_antenna=("b", "c"))["shared"]
    assert only["finding"] == "only_one" and only["numbers"]["split_loss_db"] == 5.8
    assert run(antenna=fm, others=("b",))["shared"]["finding"] == "own_each"
    assert run(others=("b",))["shared"]["finding"] == "unsaid"
    numbers = stopped_at(
        run(antenna=fm, sharing=("b",), others=("b",), heard_by={"b": False}),
        "shared",
        "others_deaf_on_shared",
    )
    assert numbers["others_deaf"] == ["b"]


def test_every_finding_has_words() -> None:
    codes = [
        "seen",
        "unknown",
        "index",
        "not_seen",
        "tool_missing",
        "held_elsewhere",
        "not_found",
        "tool_failed",
        "known",
        "unlisted",
        "no_fm",
        "hears",
        "gain_too_low",
        "gain_too_high",
        "cable_or_splitter",
        "not_connected",
        "drowned_by_noise",
        "wrong_antenna",
        "indoors",
        "weak_antenna",
        "gain_already_low",
        "not_overloaded",
        "overloaded",
        "clean",
        "spur_on_station",
        "alone",
        "unsaid",
        "own_each",
        "shared",
        "only_one",
        "others_deaf_on_shared",
    ]
    numbers = {"gain_db": 30.0, "lower_gain_db": 16.6, "ranges_mhz": [[24, 1766]]}
    for code in codes:
        summary, _ = check.say({"state": OK, "finding": code, "numbers": numbers})
        assert summary and summary != code, code


def test_cancelled_midway() -> None:
    gate = threading.Event()
    c = Check(Subject("a", SERIAL, 30.0, region="cept"), FakeProbe(gate=gate))
    t = threading.Thread(target=c.run)
    t.start()
    c.cancel.set()
    gate.set()
    t.join(5)
    assert c.state == "cancelled"
    assert {s["id"]: s["state"] for s in c.steps}["open"] == SKIPPED


# -- the page's route --------------------------------------------------------------------------


@pytest.fixture
def radio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app._radio = service.RadioService(r.app, Catalog(tmp_path / "radio"))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": SERIAL, "center_mhz": 98.0, "gain_db": 30}
    assert r.call("POST", "/api/manage/receivers", dongle)[0] == 200
    yield r
    r.close()


def test_the_route_holds_the_receiver_while_it_checks_and_gives_it_back(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    probe = FakeProbe(gate=gate)
    monkeypatch.setattr(check, "Probe", lambda: probe)
    resumed: list[Any] = []
    real_resume = radio.app.radio._resume
    monkeypatch.setattr(radio.app.radio, "_resume", lambda p: (resumed.append(p), real_resume(p)))

    status, before = radio.call("GET", "/api/manage/radio/receivers/x/check")
    assert status == 200 and before["check"] is None
    assert before["before"]["pauses"] == [] and before["before"]["refusal"] is None
    assert 5 <= before["before"]["seconds"] <= 60

    status, out = radio.call("POST", "/api/manage/radio/receivers/x/check")
    assert status == 200 and out["check"]["state"] == "running"
    # While it runs: the keeper sees it held, the receivers list says so, a second POST gives
    # the same run, and a scan is refused.
    assert radio.app.keeper.held_by("x") == service.CHECK_BY
    rx = radio.call("GET", "/api/manage/radio")[1]["receivers"][0]
    assert rx["busy_code"] == "check" and rx["checking"] is True
    assert (
        radio.call("POST", "/api/manage/radio/receivers/x/check")[1]["check"]["started"]
        == (out["check"]["started"])
    )
    status, err = radio.call("POST", "/api/manage/radio/scan", {"device": "x", "band": "fm"})
    assert status == 400 and err["code"] == "checking"

    gate.set()
    wait_for(
        lambda: radio.call("GET", "/api/manage/radio/receivers/x/check")[1]["check"]["restored"]
    )
    done = radio.call("GET", "/api/manage/radio/receivers/x/check")[1]["check"]
    assert done["state"] == "done" and [s["state"] for s in done["steps"]] == [OK] * 7
    assert resumed == [None] and radio.app.keeper.held_by("x") is None


def test_the_route_refuses_while_the_person_uses_the_receiver(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(radio.app.radio, "_look_holds", lambda rid: rid == "x")
    status, err = radio.call("POST", "/api/manage/radio/receivers/x/check")
    assert status == 400 and err["code"] == "looking"
    assert (
        radio.call("GET", "/api/manage/radio/receivers/x/check")[1]["before"]["refusal"]["code"]
        == "looking"
    )
    assert radio.call("POST", "/api/manage/radio/receivers/nope/check")[0] == 400


def test_the_clients_read_of_a_check_carries_the_header_the_server_asks_for(
    radio: Running,
) -> None:
    from wavescribe.agent.client import Client, Refused

    client = Client(radio.url)
    assert client.manage("/api/manage/radio/receivers/x/check")["check"] is None
    with pytest.raises(Refused, match="missing X-Wavescribe header"):
        client.get("/api/manage/radio/receivers/x/check")  # what doctor did first
