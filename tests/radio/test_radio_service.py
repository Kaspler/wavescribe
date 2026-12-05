# SPDX-License-Identifier: Apache-2.0
"""Radio through /api/v1/radio: scan an idle receiver, tune what it found."""

import threading
from pathlib import Path

import numpy as np
import pytest

from tests.support.app import Running, make_app
from tests.support.wait import wait_for
from wavescribe.radio import confirmations, service
from wavescribe.radio.scan import Signal, Sweep


@pytest.fixture
def radio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    r.app.settings.update(lambda d: d.setdefault("radio", {}).update(region="cept"))
    dongle = {"id": "x", "serial": "SN0042", "center_mhz": 445.85, "gain_db": 30}
    assert r.call("POST", "/api/v1/receivers", dongle)[0] == 200

    def fake_scan(serial, start, stop, region, **kw):
        assert serial == "SN0042" and region == "cept"
        sw = Sweep(int(start), int(stop), 2500, np.linspace(start, stop, 100), np.zeros(100), 1.0)
        found = [
            Signal(
                446_006_250,
                -30.0,
                18.0,
                9e3,
                band="pmr446",
                mode="nfm",
                label="PMR446 walkie-talkies, channel 1",
                privacy="private",
            )
        ]
        kw["on_progress"](service.scanner.Progress("sweep", 1, 1))
        return sw, found

    monkeypatch.setattr(service.scanner, "scan", fake_scan)
    yield r
    r.close()


def test_scan_then_tune_a_channel_it_found(radio: Running) -> None:
    status, view = radio.call("GET", "/api/v1/radio")
    assert status == 200 and view["region"] == "cept" and view["region_source"] == "page"
    assert any(b["id"] == "pmr446" for b in view["bands"])
    assert [r["id"] for r in view["receivers"]] == ["x"] and view["receivers"][0]["busy"] == []
    assert view["tools"]["mac_app"] is False  # the page says to install the tools, not reinstall

    status, out = radio.call("POST", "/api/v1/radio/scan", {"device": "x", "band": "pmr446"})
    assert status == 200 and out["scan"]["what"] == "PMR446 walkie-talkies"
    wait_for(lambda: radio.call("GET", "/api/v1/radio/scan")[1]["scan"]["phase"] == "done")
    view = radio.call("GET", "/api/v1/radio")[1]
    assert [e["mhz"] for e in view["heard"]] == [446.00625]
    assert view["last_scan"]["signals"][0]["label"] == "PMR446 walkie-talkies, channel 1"
    assert view["last_scan"]["device"] == "x" and view["last_scan"]["serial"] == "SN0042"
    assert view["last_scan"]["what"] == "PMR446 walkie-talkies"

    body = {"device": "x", "mhz": 446.00625, "language": "es-ES"}
    status, err = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 409 and err["code"] == "acknowledge"
    radio.may_listen("private")
    status, st = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 200 and st["privacy"] == "private" and st["band"] == "pmr446"
    assert st["name"] == "PMR446 walkie-talkies, channel 1"
    station = radio.app.config.get(st["id"])
    assert station.sdr.mode == "nfm" and station.privacy == "private"
    assert radio.app.radio.confirmations()["kinds"]["private"]["acts"]["listen"]["by"] == "page"
    assert radio.call("GET", "/api/v1/radio")[1]["heard"][0]["station"] == st["id"]
    # The test's audio ends at once; hold the station as running, as a live channel would be.
    real = radio.app.running
    radio.app.running = lambda: real() | {st["id"]}  # type: ignore[method-assign]

    # The receiver is busy now: no scan, and moving it far away needs a yes.
    status, err = radio.call("POST", "/api/v1/radio/scan", {"device": "x", "band": "pmr446"})
    assert status == 409 and err["code"] == "busy" and err["holders"] == [st["name"]]
    assert err["error"] == (
        f"Receiver X is running {st['name']}. Pause it for the scan, or scan with another receiver."
    )
    far = {"device": "x", "mhz": 145.5, "language": "en"}
    status, err = radio.call("POST", "/api/v1/radio/tune", far)
    assert status == 409 and err["code"] == "retune" and err["holders"] == [st["name"]]
    status, ham = radio.call("POST", "/api/v1/radio/tune", {**far, "retune": True})
    assert status == 200 and ham["privacy"] == "amateur"
    assert radio.app.config.devices[0].center_hz == 145_250_000
    # The walkie-talkie channel is out of reach now: listed, unavailable, with the reason.
    assert radio.app.unavailable[st["id"]].startswith("Receiver X doesn't hear PMR446")
    assert radio.app.config_errors == {}


def test_a_receiver_another_program_holds_says_so(radio: Running, monkeypatch) -> None:
    from wavescribe.sources import sdr

    held = {
        "SN0042": {
            "pid": 4321,
            "program": "sdrpp",
            "other_wavescribe": False,
            "reason": "sdrpp (pid 4321) is using it; stop it to use this receiver here",
        },
        "SN0043": {
            "pid": 5432,
            "program": "rtl_sdr",
            "other_wavescribe": True,
            "reason": "another Wavescribe is using it (rtl_sdr, pid 5432)",
        },
    }
    readings = []
    monkeypatch.setattr(service.holders, "held_elsewhere", lambda: readings.append(1) or held)
    radio.app.radio._held = None  # adding the receiver read the holders a moment ago: read again
    monkeypatch.setattr(
        sdr,
        "list_dongles",
        lambda: [
            {"index": "0", "vendor": "V", "product": "P", "serial": "SN0042"},
            {"index": "1", "vendor": "V", "product": "P", "serial": "SN0043"},
        ],
    )
    view = radio.call("GET", "/api/v1/radio?dongles=true")[1]
    [rx] = view["receivers"]
    assert rx["busy"] == [] and rx["held_elsewhere"] == held["SN0042"]  # not ours: its own field
    assert view["dongles"][0]["held_elsewhere"]["other_wavescribe"] is True
    radio.call("GET", "/api/v1/radio")
    assert len(readings) == 1  # the page polls: read again only every few seconds

    radio.app.radio._held = None
    held.clear()
    assert radio.call("GET", "/api/v1/radio")[1]["receivers"][0]["held_elsewhere"] is None


def test_the_scan_job_names_the_receiver_and_only_the_end_of_its_serial(radio: Running) -> None:
    import json
    import time

    status, out = radio.call("POST", "/api/v1/radio/scan", {"device": "x", "band": "pmr446"})
    assert status == 200 and out["scan"]["device"] == "x" and out["scan"]["serial"] == "…042"
    assert abs(out["scan"]["started"] - time.time()) < 60  # seconds since 1970
    wait_for(lambda: radio.call("GET", "/api/v1/radio/scan")[1]["scan"]["phase"] == "done")
    view = radio.call("GET", "/api/v1/radio")[1]
    assert "SN0042" not in json.dumps(view["scan"])
    assert view["receivers"][0]["serial"] == "SN0042"  # in full: Settings matches a stick
    assert view["last_scan"]["serial"] == "SN0042"  # the saved scan, as it was


class Adding(dict):
    """What a scan's job says as its thread leaves it: a key is added to it while it is read."""

    def items(self):  # type: ignore[override]
        for i, kv in enumerate(super().items()):
            yield kv
            if i == 0:
                self["_later"] = True


def test_the_scan_job_is_read_whole_while_its_thread_adds_to_it(radio: Running) -> None:
    """``GET /radio/scan`` polled as a scan ends: the job is copied at once, so a key the
    scan's thread adds meanwhile never breaks the answer."""
    radio.app.radio._job = service.ScanJob("x", Adding({"seconds": 3}), phase="sweep")
    assert radio.app.radio.scan_status() == {"device": "x", "phase": "sweep", "seconds": 3}


def test_a_scan_saved_before_scans_named_their_receiver_is_named_by_its_serial(
    radio: Running, tmp_path: Path
) -> None:
    import json

    scans = tmp_path / "node" / "radio" / "scans"
    scans.mkdir(parents=True)
    old = {"t": 1000.0, "serial": "SN0042", "seconds": 3.0, "spectrum": [], "signals": []}
    (scans / "20260101-120000-SN0042.json").write_text(json.dumps(old), "utf-8")
    last = radio.call("GET", "/api/v1/radio")[1]["last_scan"]
    assert (last["device"], last["what"], last["t"]) == ("x", None, 1000.0)
    old["serial"] = "SN9999"  # a receiver no longer configured
    (scans / "20260101-130000-SN9999.json").write_text(json.dumps(old), "utf-8")
    last = radio.call("GET", "/api/v1/radio")[1]["last_scan"]
    assert last["device"] is None and last["serial"] == "SN9999"


def test_a_channel_on_the_receivers_centre_moves_the_receiver(radio: Running) -> None:
    radio.may_listen("private")
    body = {"device": "x", "mhz": 445.85, "mode": "nfm", "language": "es-ES"}
    status, st = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 200
    assert radio.app.config.devices[0].center_hz == 445_600_000  # was 445.85, the channel itself
    assert radio.app.config.get(st["id"]).sdr.freq_hz == 445_850_000


def test_a_station_found_on_the_air_can_be_in_any_language(radio: Running) -> None:
    """Who talks on a channel isn't always known: language "auto" tells each line's."""
    body = {
        "device": "x",
        "mhz": 445.85,
        "mode": "nfm",
        "language": "auto",
        "languages": ["es", "en"],
    }
    radio.may_listen("private")
    status, st = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 200, st
    station = radio.app.config.get(st["id"])
    assert station.language == "auto" and station.languages == ("es", "en")
    [shown] = [s for s in radio.call("GET", "/api/state")[1]["stations"] if s["id"] == st["id"]]
    assert shown["languages"] == ["es", "en"] and shown["watch"] is None


def test_scanning_a_busy_receiver_pauses_its_stations(radio: Running, monkeypatch) -> None:
    radio.may_listen("private")
    body = {"device": "x", "mhz": 446.00625, "language": "es-ES"}
    st = radio.call("POST", "/api/v1/radio/tune", body)[1]
    held, calls = {st["id"]}, []
    real = radio.app.running
    radio.app.running = lambda: real() | held  # type: ignore[method-assign]
    monkeypatch.setattr(
        radio.app.pipeline,
        "remove_station",
        lambda sid, wait=0: (calls.append(("stop", sid)), held.discard(sid)),
    )
    monkeypatch.setattr(
        radio.app.pipeline,
        "add_station",
        lambda s, asr=None, wait_s=None: (calls.append(("start", s.id)), held.add(s.id)),
    )

    status, out = radio.call(
        "POST", "/api/v1/radio/scan", {"device": "x", "band": "pmr446", "pause": True}
    )
    assert status == 200 and out["scan"]["paused"] == [st["name"]]
    wait_for(lambda: radio.call("GET", "/api/v1/radio/scan")[1]["scan"]["phase"] == "done")
    # "done" is when the scan lets the receiver go; what it paused starts again just after,
    # as nothing starts on a receiver a scan still holds.
    wait_for(lambda: len(calls) == 2)
    assert calls == [("stop", st["id"]), ("start", st["id"])]  # and back on after the scan

    # While a scan is on the receiver, tuning it is refused.
    real_scan, go = service.scanner.scan, threading.Event()
    monkeypatch.setattr(
        service.scanner, "scan", lambda *a, **k: (go.wait(10), real_scan(*a, **k))[1]
    )
    scan = {"device": "x", "band": "pmr446", "pause": True}
    assert radio.call("POST", "/api/v1/radio/scan", scan)[0] == 200
    try:
        status, err = radio.call("POST", "/api/v1/radio/tune", {**body, "mhz": 446.01875})
        assert status == 409 and err["code"] == "scanning"
    finally:
        go.set()
    wait_for(lambda: radio.call("GET", "/api/v1/radio/scan")[1]["scan"]["phase"] == "done")


def test_what_is_kept_is_the_users_to_change(radio: Running) -> None:
    from wavescribe.radio import bandplan
    from wavescribe.radio.bandplan import apply_policies

    try:
        store = radio.app.store
        if store is not None:
            store._next_text_prune = float("inf")
        url = "/api/v1/radio/policy/private"
        status, err = radio.call("POST", url, {"text_days": 1, "audio": True})
        assert status == 409 and (err["code"], err["act"]) == ("unconfirmed", "keep_more")
        assert "policy" not in (radio.app.settings.get("radio") or {})  # nothing until confirmed
        assert radio.call("POST", "/api/v1/radio/confirmations/private/keep_more")[0] == 200
        status, view = radio.call("POST", url, {"text_days": 1, "audio": True})
        assert status == 200 and view["policies"]["private"]["text_days"] == 1
        # A shorter time applies soon: pruned already, or due at once (never, before).
        assert store is None or store._next_text_prune != float("inf")
        assert view["policies"]["private"]["changed"] == ["audio", "text_days"]
        assert view["policies"]["private"]["default"]["text_days"] == "never"
        assert bandplan.POLICIES["private"].audio and bandplan.POLICIES["private"].needs_ack
        assert radio.app.settings.get("radio")["policy"]["private"] == {  # chosen and confirmed
            "text_days": 1,
            "audio": True,
        }
        status, err = radio.call("POST", "/api/v1/radio/policy/broadcast", {"audio": False})
        assert (status, err["code"]) == (400, "bad_request")  # never a rule of its own
        status, err = radio.call("POST", "/api/v1/radio/policy/private", {"needs_ack": False})
        assert (status, err.get("code")) == (400, "bad_request"), err  # no such key
        status, view = radio.call("DELETE", "/api/v1/radio/policy")  # as the page asks it
        assert view["policies"]["private"]["text_days"] == "never"
        assert not bandplan.POLICIES["private"].audio
    finally:
        apply_policies()


def test_dongles_on_usb_and_fm_names_from_rds(radio: Running, monkeypatch) -> None:
    from wavescribe.sources import sdr

    monkeypatch.setattr(
        sdr,
        "list_dongles",
        lambda: [
            {"index": "0", "vendor": "V", "product": "P", "serial": "SN0042"},
            {"index": "1", "vendor": "V", "product": "P", "serial": "SN0043"},
        ],
    )
    view = radio.call("GET", "/api/v1/radio?dongles=true")[1]
    assert [d["serial"] for d in view["dongles"]] == ["SN0043"]  # SN0042 is receiver x already

    radio.call(
        "POST",
        "/api/v1/receivers",
        {"id": "y", "serial": "SN0043", "center_mhz": 98.3, "gain_db": 30},
    )
    st = radio.app.add_station(
        {"name": "98.6 MHz", "language": "es-ES", "device": "y", "fm_mhz": [98.6]}
    )
    status = {"stations": {st["id"]: {"rds": {"ps": "RADIO X ", "rt": None}}}}
    monkeypatch.setattr(radio.app.pipeline, "status", lambda: status)
    assert radio.app.radio.adopt_rds_names() == [st["id"]]
    assert radio.app.config.get(st["id"]).name == "RADIO X"
    assert radio.app.radio.adopt_rds_names() == []  # a name of its own now: left alone


def test_digital_services_ask_nothing_and_unknown_receivers_are_refused(radio: Running) -> None:
    digital = {"device": "x", "mhz": 390.2, "language": "en"}
    status, st = radio.call("POST", "/api/v1/radio/tune", digital)  # noise: nothing decoded
    assert status == 200 and st["privacy"] == "digital"
    assert radio.call("POST", "/api/v1/radio/scan", {"device": "nope", "band": "fm"})[0] == 409
    assert radio.call("POST", "/api/v1/radio/region", {"region": "mars"})[0] == 409
    status, chosen = radio.call("POST", "/api/v1/radio/region", {"region": "2"})
    assert status == 200 and chosen == {
        "region": "2",
        "region_source": "page",
        "finds_not_kept": 0,
        "says": None,
    }
    view = radio.call("GET", "/api/v1/radio")[1]
    assert view["region"] == "2" and any(b["id"] == "frs" for b in view["bands"])


@pytest.mark.parametrize(
    ("mhz", "message"),
    [
        (446_006_250, "446006250 looks like Hz; frequencies are in MHz: 446.00625"),
        (446_006.25, "looks like kHz"),
        ("inf", "give a frequency in MHz"),
        (-446.00625, "give a frequency in MHz"),
        (None, "give a frequency in MHz"),
        (0.9, "tunes 24 to 1766 MHz"),
        (5000, "5000 looks like kHz"),
    ],
)
def test_what_cant_be_a_frequency_is_refused_with_the_likely_mistake(
    radio: Running, mhz: object, message: str
) -> None:
    body = {"device": "x", "mhz": mhz, "language": "es-ES"}
    scan = {"device": "x", "start_mhz": mhz, "stop_mhz": 447}
    status, err = radio.call("POST", "/api/v1/radio/tune", body)
    if message == "give a frequency in MHz":  # no number of MHz: refused by the body's own type
        assert (status, err["code"]) == (400, "bad_request"), err
        assert radio.call("POST", "/api/v1/radio/scan", scan)[1]["code"] == "bad_request"
    else:
        assert status == 409 and message.lower() in err["error"].lower()  # a sentence of its own
        status, err = radio.call("POST", "/api/v1/radio/scan", scan)
        assert status == 409 and err["error"].startswith("What to scan: ")
    assert radio.app.settings.get("station") is None  # no station was made of it


def test_listing_dongles_opens_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from wavescribe.sources import sdr

    seen: list[list[str]] = []
    out = "Found 1 device(s):\n  0:  RTLSDRBlog, Blog V4, SN: WS000001\n\nNo matching devices.\n"

    def run(args: list[str], **kw: object) -> subprocess.CompletedProcess:
        seen.append(args)
        return subprocess.CompletedProcess(args, 1, "", out)

    monkeypatch.setattr(sdr.shutil, "which", lambda c: f"/usr/bin/{c}")
    monkeypatch.setattr(subprocess, "run", run)
    assert [d["serial"] for d in sdr.list_dongles()] == ["WS000001"]
    assert seen[0][1:] == ["-d", "no-such-dongle"]  # matches no serial, so nothing is opened


def test_one_rtl_test_at_a_time_and_one_listing_for_those_asking_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    import time

    from wavescribe.sources import sdr

    out = "Found 1 device(s):\n  0:  RTLSDRBlog, Blog V4, SN: WS000001\n\nNo matching devices.\n"
    running, most, runs = [0], [0], []

    def run(args: list[str], **kw: object) -> subprocess.CompletedProcess:
        running[0] += 1
        most[0] = max(most[0], running[0])
        runs.append(args)
        time.sleep(0.05)
        running[0] -= 1
        return subprocess.CompletedProcess(args, 1, "", out)

    monkeypatch.setattr(sdr.shutil, "which", lambda c: f"/usr/bin/{c}")
    monkeypatch.setattr(subprocess, "run", run)

    def together(call: object, n: int = 6) -> list[object]:
        start, got = threading.Barrier(n), []

        def one() -> None:
            start.wait()
            got.append(call())  # type: ignore[operator]

        threads = [threading.Thread(target=one) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return got

    # The page's screens asking at once: one rtl_test, the same listing for all.
    got = together(sdr.recent_dongles)
    assert len(runs) == 1 and got[0][0]["serial"] == "WS000001"  # type: ignore[index]
    assert all(g == got[0] for g in got)
    # Asked straight (the CLI, a serial that reads as an index): never two at once.
    together(sdr.list_dongles, 4)
    assert len(runs) == 5 and most[0] == 1


def test_a_change_of_region_alone_never_loosens_a_stations_class(radio: Running) -> None:
    radio.may_listen("private")
    body = {"device": "x", "mhz": 446.00625, "language": "es-ES"}
    status, st = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 200 and st["privacy"] == "private"
    # In region 2, 446 MHz is amateur radio (text kept a week, quoted in alerts): the station
    # keeps the class it was confirmed under until the user confirms the new one.
    assert radio.call("POST", "/api/v1/radio/region", {"region": "2"})[0] == 200
    station = radio.app.config.get(st["id"])
    assert (station.privacy, station.privacy_region) == ("private", "amateur")
    view = next(v for v in radio.app.stations_view() if v["id"] == st["id"])
    assert view["privacy_region"] == "amateur"
    assert radio.app.hub.exports().stations.isdisjoint({st["id"]})  # still kept here

    # Confirming it where it is, as the page's note does, follows the region: the floor goes.
    at = f"/api/v1/stations/{st['id']}/confirm"
    status, view = radio.call("POST", at, {})  # confirming alone keeps the class it has
    assert status == 200 and view["privacy"] == "private" and view["privacy_region"] == "amateur"
    status, err = radio.call("POST", at, {"follow_region": "utility"})  # not the one shown
    assert status == 409 and err["code"] == "region_changed", err
    assert "radio amateurs in this region now, not aircraft and ship radio" in err["error"]
    assert (err["privacy"], err["privacy_region"]) == ("private", "amateur")
    assert radio.app.config.get(st["id"]).privacy == "private"  # nothing changed
    status, view = radio.call("POST", at, {"follow_region": "amateur"})
    assert status == 200 and view["privacy"] == "amateur" and view["privacy_region"] is None
    assert radio.app.config.get(st["id"]).privacy == "amateur"
    assert all("privacy_floor" not in e for e in radio.app.settings.get("station") or [])

    # Stricter the other way round needs no floor: back in Europe it is private again.
    assert radio.call("POST", "/api/v1/radio/region", {"region": "cept"})[0] == 200
    assert radio.app.config.get(st["id"]).privacy == "private"

    # A tick for the note the page showed before the region changed back confirms nothing:
    # never the kind it is now in that one's place.
    assert radio.call("DELETE", "/api/v1/radio/confirmations/private/listen")[0] == 200
    status, err = radio.call("POST", at, {"follow_region": "amateur"})
    assert status == 409 and err["code"] == "region_changed", err
    assert (err["privacy"], err["privacy_region"]) == ("private", None)
    assert not confirmations.confirmed("private", "listen")


def test_a_tick_sent_with_a_stations_change_on_the_page_route_confirms_nothing(
    radio: Running,
) -> None:
    """``acknowledge`` named no kind: sent with a change, a tick for one kind could confirm
    another. The page route takes it as /api/v1 does: no field of a change."""
    radio.may_listen("private")
    body = {"device": "x", "mhz": 446.00625, "language": "es-ES"}
    status, st = radio.call("POST", "/api/v1/radio/tune", body)
    assert status == 200 and st["privacy"] == "private"
    at = f"/api/v1/stations/{st['id']}"
    # Kept stricter after a change of region: a tick sent with a change follows nothing.
    assert radio.call("POST", "/api/v1/radio/region", {"region": "2"})[0] == 200
    status, view = radio.call("POST", at, {"acknowledge": True})
    assert status == 200 and (view["privacy"], view["privacy_region"]) == ("private", "amateur")
    # The region changed back: the tick the note asked for confirms no other kind instead.
    assert radio.call("POST", "/api/v1/radio/region", {"region": "cept"})[0] == 200
    assert radio.call("DELETE", "/api/v1/radio/confirmations/private/listen")[0] == 200
    status, err = radio.call("POST", at, {"acknowledge": True})
    assert status == 409 and err["code"] == "acknowledge", err  # it asks for the kind's own call
    assert not confirmations.confirmed("private", "listen")


def test_listening_is_refused_by_its_code_in_the_words_the_page_shows() -> None:
    """One check for the tuner, the ear and the hand tuner: what decides is the refusal's code,
    never its words, and the page says how to confirm in its own."""
    with pytest.raises(service.RadioError) as asked:
        service.require_listen(446_006_250, "nfm", "cept", False, 12_500)
    e = asked.value
    assert (e.code, e.extra["kind"], e.extra["privacy"]) == ("acknowledge", "private", "private")
    assert str(e).startswith("446.00625 MHz is PMR446")  # no "where" before it
    assert str(e).endswith("Confirm you may listen to it where you are (docs/RADIO.md).")
    with pytest.raises(service.RadioError) as wrong:
        service.require_listen(98_000_000, "fm", "cept", True)
    assert wrong.value.code == "bad_mode" and wrong.value.extra["privacy"] == "broadcast"
    assert service.require_listen(446_006_250, "nfm", "cept", True, 12_500)[0] == "private"


def test_a_scan_holds_its_receiver_while_it_runs_and_is_waited_for_by_its_thread() -> None:
    job = service.ScanJob("a", {"what": "FM", "_paused": {"stations": ["x"]}})
    assert job.holds("a") and not job.holds("b")
    # What the routes give: its receiver and phase, and nothing kept from them.
    assert job.view() == {"device": "a", "phase": "starting", "what": "FM"}
    go = threading.Event()

    def run() -> None:
        go.wait(5)
        job.phase = "done"

    job.start_thread(run, name="radio-scan")
    job.wait(0.01)
    assert job.thread is not None and job.thread.is_alive() and job.holds("a")
    go.set()
    job.wait(5)  # until its thread ends, the receiver let go by then
    assert not job.thread.is_alive() and not job.running and not job.holds("a")
