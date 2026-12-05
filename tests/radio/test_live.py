# SPDX-License-Identifier: Apache-2.0
"""Listening by hand (radio/live.py): a receiver retuned in place, its waterfall, a scan that
stops on activity, and how it shares a dongle with stations."""

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tests.support.alerts import pack
from tests.support.app import ALERTS, BASE, Running, registry
from tests.support.fakes.clock import FakeClock
from tests.support.live import Heard
from tests.support.live import fake_rtl as fake_rtl  # a fixture
from tests.support.live import node as node  # a fixture
from tests.support.sdr import dominant_hz
from tests.support.wait import wait_for
from wavescribe.app import App
from wavescribe.config import SdrDevice, parse_stations
from wavescribe.dsp import channel
from wavescribe.radio import live
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.live import LiveReceiver, Scan, Tuning
from wavescribe.radio.service import RadioService
from wavescribe.settings import Settings
from wavescribe.sources import sdr
from wavescribe.store import Store

CENTER = 90_000_000


def spawned(spawns: Path) -> list[str]:
    return spawns.read_text().splitlines() if spawns.exists() else []


def test_retunes_in_place_and_draws_the_band(fake_rtl: Path) -> None:
    dev = sdr.shared_device(SdrDevice("a", "00001234", CENTER, 20.0))
    heard = Heard()
    rx = LiveReceiver(dev, Tuning(CENTER + 300_000, "wfm"), heard)
    dev.attach(rx)  # type: ignore[arg-type]
    rx.watched_until = time.monotonic() + 60
    wait_for(lambda: len(heard.last(2.0)) >= 32_000)
    assert abs(dominant_hz(heard.last(1.5)) - 1000) < 30

    rx.tuning = Tuning(CENTER - 400_000, "wfm")  # another station in the band: no restart
    n = len(heard.chunks)
    wait_for(lambda: len(heard.chunks) >= n + 10)
    assert abs(dominant_hz(heard.last(1.5)) - 1500) < 30
    assert len(spawned(fake_rtl)) == 1

    spec = rx.spectrum()
    db = np.array(spec["db"])
    freqs = np.linspace(spec["start_hz"], spec["stop_hz"], len(db), endpoint=False)
    for offset in (300_000, -400_000):
        near = np.abs(freqs - (CENTER + offset)) < 60_000
        assert db[near].max() > spec["noise_db"] + 20  # both carriers stand out
    zoom = rx.spectrum(CENTER + 250_000, CENTER + 350_000)
    assert zoom["start_hz"] >= CENTER + 249_000 and zoom["stop_hz"] <= CENTER + 351_000
    assert len(zoom["db"]) > 300  # ~293 Hz bins: fine enough for narrow channels
    rx.close()


def test_a_dongle_made_while_the_app_is_up_goes_by_its_clock_and_by_the_real_one_after(
    fake_rtl: Path, tmp_path: Path
) -> None:
    """The app hands its clock to each dongle made while it is up: its blocks are stamped by
    that clock, and what listens to it goes by it too. Once the app has closed, a dongle made
    goes by the real clock again, so one test's clock never reaches the next."""
    clock = FakeClock(now=2_000_000.0)
    root = tmp_path / "node"
    root.mkdir()
    (root / "alerts.toml").write_text(ALERTS)
    app = App(
        parse_stations(BASE, root / "stations.toml"),
        Settings(root / "ui.toml"),
        registry(root),
        store=Store(root / "w.db"),
        alerts_path=root / "alerts.toml",
        keywords_dir=pack(root),
        start=[],
        clock=clock,
    )
    # Its radio's heard catalogue in the test's folder, never the checkout's data/radio (as
    # make_app gives, which takes no clock).
    app._radio = RadioService(app, Catalog(root / "radio"))
    try:
        dev = sdr.shared_device(SdrDevice("a", "00001234", CENTER, 20.0))
        rx = LiveReceiver(dev, Tuning(CENTER + 300_000, "wfm"), Heard())
        assert dev.clock is clock and rx.clock is clock
        dev.attach(rx)  # type: ignore[arg-type]
        wait_for(lambda: rx.health.last_data_at == 2_000_000.0)
        clock.advance(30.0)
        wait_for(lambda: rx.health.last_data_at == 2_000_030.0)
        rx.close()
    finally:
        app.close()
    assert sdr.clock is sdr.REAL
    after = sdr.shared_device(SdrDevice("b", "00005678", CENTER, 20.0))
    assert after.clock is sdr.REAL


def test_a_scan_stops_on_the_active_channel(fake_rtl: Path) -> None:
    dev = sdr.shared_device(SdrDevice("a", "00001234", CENTER, 20.0))
    rx = LiveReceiver(dev, Tuning(CENTER + 100_000, "nfm"), Heard())
    channels = [CENTER + k for k in (100_000, 200_000, 300_000, 500_000)]
    rx.scan = Scan(channels, "nfm", 25_000)
    dev.attach(rx)  # type: ignore[arg-type]
    wait_for(lambda: rx.scan.holding is not None)
    assert rx.scan.holding == CENTER + 300_000 and rx.tuning.freq_hz == CENTER + 300_000
    assert rx.scan.levels[CENTER + 300_000] > 20 > rx.scan.levels[CENTER + 200_000]

    rx.scan.locked_out.add(CENTER + 300_000)  # a spur, say: skipped from now on
    rx.scan.holding = None
    time.sleep(0.6)
    assert rx.scan.holding is None
    rx.close()


def test_listening_from_the_page(node: Running, fake_rtl: Path) -> None:
    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.00625})
    assert status == 409 and err["code"] == "acknowledge" and err["privacy"] == "private"
    assert "Confirm" in err["error"]
    assert err["confirm"].startswith("POST /api/v1/radio/confirmations/private/listen")
    node.may_listen("private")  # its own call, as the page asks it
    status, st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.00625})
    assert status == 200 and st["open"] and st["mode"] == "nfm" and st["band"]["id"] == "pmr446"
    assert st["audio"] == "live.x" and st["channel_khz"] == 12.5

    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["spectrum"] is not None)
    st = node.call("GET", "/api/v1/radio/hand/x?lo=445.9&hi=446.2")[1]
    assert st["spectrum"]["start_hz"] >= 445_899_000 and st["connected"]
    # Another channel of the same class needs no second confirmation.
    st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.09375})[1]
    assert st["mhz"] == 446.09375

    # Its audio plays like a station's, and nothing is stored.
    import http.client

    conn = http.client.HTTPConnection(*node.server.server_address, timeout=10)
    conn.request("GET", "/audio/live.x.pcm")
    resp = conn.getresponse()
    assert resp.status == 200 and len(resp.read(3200)) == 3200
    conn.close()
    assert node.app.store.recent("live.x") == []

    # Far away: the dongle moves (it is idle), and a station can't take it meanwhile.
    st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})[1]
    assert st["mode"] == "wfm" and st["center_mhz"] == pytest.approx(99.2)
    wait_for(lambda: len(spawned(fake_rtl)) == 2)  # one restart, at the new centre
    assert "-f 99200000" in spawned(fake_rtl)[-1]
    assert node.app.config.devices[0].center_hz == 445_850_000  # the setting isn't touched
    assert node.app.live.holds("x")

    node.call("DELETE", "/api/v1/radio/hand/x")
    assert not node.app.live.is_open("x") and sdr.find_device("SN0042") is None


def test_the_log_says_where_the_hand_tuner_listens_only_where_that_radio_is_kept(
    node: Running, fake_rtl: Path, caplog: pytest.LogCaptureFixture
) -> None:
    node.may_listen("private")
    caplog.set_level("INFO", logger="wavescribe")
    walkies = {"mhz": 446.00625}
    assert node.call("POST", "/api/v1/radio/hand/x", walkies)[0] == 200
    assert node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})[0] == 200  # moves: opened again
    node.call("DELETE", "/api/v1/radio/hand/x")
    opened = [r.fields for r in caplog.records if r.getMessage() == "live_open"]
    # Private radio keeps nothing, so the log doesn't say where it was listened to.
    said = [(f["privacy"], f.get("mhz")) for f in opened]
    assert said == [("private", None), ("broadcast", 99.5)]


def test_listening_far_away_pauses_stations_only_when_asked(node: Running) -> None:
    node.may_listen("private")
    body = {"device": "x", "mhz": 446.00625, "language": "es-ES"}
    st = node.call("POST", "/api/v1/radio/tune", body)[1]
    held = {st["id"]}
    real = node.app.running
    node.app.running = lambda: real() | held  # type: ignore[method-assign]
    removed, added = [], []
    node.app.pipeline.remove_station = lambda sid, wait=0: (removed.append(sid), held.discard(sid))
    node.app.pipeline.add_station = lambda s, asr=None, wait_s=None: (
        added.append(s.id),
        held.add(s.id),
    )

    # In the band its station uses: they share the dongle.
    status, near = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1})
    assert status == 200 and near["holders"] == [st["name"]] and removed == []

    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 145.5})
    assert status == 409 and err["code"] == "busy" and err["holders"] == [st["name"]]
    assert err["error"] == (
        f"Receiver X is running {st['name']}. That frequency or gain needs the receiver to "
        "itself: pause it while you listen, or use another receiver."
    )
    status, far = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 145.5, "pause": True})
    assert status == 200 and removed == [st["id"]]
    assert far["paused"] == [st["name"]] != [st["id"]]  # as the page names them

    node.call("DELETE", "/api/v1/radio/hand/x")
    assert added == [st["id"]]  # it starts again when listening ends


def test_keep_what_is_tuned_as_a_listen_only_station(node: Running) -> None:
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})
    status, st = node.call(
        "POST",
        "/api/v1/radio/hand/x/station",
        {"does": "listen", "language": "fr-FR", "retune": True},
    )
    assert status == 200 and st["transcribe"] is False and st["fm_mhz"] == [99.5]
    assert not node.app.live.is_open("x")


def test_a_bad_channel_width_is_refused_and_cant_silence_the_dongle(node: Running) -> None:
    node.may_listen("private")
    body = {"mhz": 446.1}
    for bad in (60, 0.5):
        status, err = node.call("POST", "/api/v1/radio/hand/x", {**body, "channel_khz": bad})
        assert status == 409 and "kHz wide" in err["error"]
    status, err = node.call("POST", "/api/v1/radio/hand/x", {**body, "channel_khz": "wide"})
    assert (status, err["code"]) == (400, "bad_request")  # not a number: the route's own check
    assert not node.app.live.is_open("x")
    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 0.9})
    assert status == 409 and "reaches shortwave" in err["error"]  # below the tuner: refused
    assert not node.app.live.is_open("x")

    # Even if one got through, only that channel would stop: the dongle goes on for the rest.
    st = node.call("POST", "/api/v1/radio/hand/x", body)[1]
    rx = node.app.live._rx["x"]
    other = Heard()
    second = LiveReceiver(rx.device, Tuning(446_100_000, "nfm"), other)
    second._build = lambda t: (_ for _ in ()).throw(ValueError("broken"))  # type: ignore[method-assign]
    rx.device.attach(second)  # type: ignore[arg-type]
    wait_for(lambda: second.closed)
    n = node.call("GET", "/api/v1/radio/hand/x?lo=446&hi=446.2")[1]
    assert n["connected"] and st["open"]
    wait_for(lambda: rx.health.last_data_at and time.time() - rx.health.last_data_at < 1)


def test_a_narrow_mode_inside_a_broadcast_band_gets_a_narrow_channel(node: Running) -> None:
    # The FM band's raster is 100 kHz: no width for an NFM or AM channel.
    for mode, khz in (("nfm", 12.5), ("am", 8.33)):
        status, st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5, "mode": mode})
        assert status == 200 and st["mode"] == mode and st["channel_khz"] == khz
    rx = node.app.live._rx["x"]
    wait_for(lambda: rx._applied is not None and rx._applied.mode == "am")
    assert not rx.closed and node.call("GET", "/api/v1/radio/hand/x")[1]["connected"]

    # The same from Radio: the station runs on the mode's own width.
    body = {"device": "x", "mhz": 99.6, "mode": "nfm", "language": "pt-PT", "retune": True}
    node.call("DELETE", "/api/v1/radio/hand/x")
    status, st = node.call("POST", "/api/v1/radio/tune", body)
    assert status == 200, st
    tuned = node.app.config.get(st["id"]).sdr
    assert tuned.mode == "nfm" and tuned.channel_hz is None


def test_a_receiver_that_fails_says_so_until_tuned_again(node: Running, monkeypatch) -> None:
    class Broken(live.NarrowbandDemodulator):
        def __call__(self, iq: np.ndarray) -> np.ndarray:
            raise RuntimeError("the demodulator broke")

    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})
    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["spectrum"] is not None)
    monkeypatch.setattr(channel, "NarrowbandDemodulator", Broken)  # what make_demod makes
    status, st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5, "mode": "nfm"})
    assert status == 200

    # The page is told, instead of being shown the last spectrum and signal level forever.
    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["spectrum"] is None)
    st = node.call("GET", "/api/v1/radio/hand/x")[1]
    assert st["open"] and not st["connected"] and st["signal_db"] is None
    assert "the demodulator broke" in st["error"]

    # Back to FM, where the dongle already is: listening goes on.
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5, "mode": "wfm"})
    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["spectrum"] is not None)
    st = node.call("GET", "/api/v1/radio/hand/x")[1]
    assert st["connected"] and st["error"] is None
    import http.client

    conn = http.client.HTTPConnection(*node.server.server_address, timeout=10)
    conn.request("GET", "/audio/live.x.pcm")
    assert len(conn.getresponse().read(3200)) == 3200
    conn.close()


def test_a_receiver_overloaded_while_listening_by_hand_says_what_to_do(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})
    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["connected"])
    assert node.call("GET", "/api/v1/radio/hand/x")[1]["overload"] is None  # the stand-in is clean

    # A walkie-talkie keyed next to the antenna: the converter clips, and Listen says so.
    monkeypatch.setattr(live, "CLIPPING", 0.0)
    wait_for(lambda: node.call("GET", "/api/v1/radio/hand/x")[1]["overload"] is not None)
    over = node.call("GET", "/api/v1/radio/hand/x")[1]["overload"]
    assert over["freq_hz"] is None and abs(over["t"] - time.time()) < 10
    assert over["message"] == (
        "A very strong signal nearby overloaded Receiver X. Move the radio further away, or "
        "lower the gain in Radio → My setup, under the receiver's Details."
    )
    # It stays a while after the clipping ends, then goes.
    monkeypatch.setattr(live, "CLIPPING", 2.0)
    rx = node.app.live._rx["x"]
    rx.overloaded_at = time.time() - live.OVERLOAD_SHOWN_S + 60
    assert node.call("GET", "/api/v1/radio/hand/x")[1]["overload"] is not None
    rx.overloaded_at = time.time() - live.OVERLOAD_SHOWN_S - 1
    assert node.call("GET", "/api/v1/radio/hand/x")[1]["overload"] is None


def test_what_cant_be_demodulated_is_refused_when_tuning(node: Running, monkeypatch) -> None:
    node.may_listen("private")

    def refuse(*args: object) -> None:
        raise ValueError("no such channel")

    monkeypatch.setattr(channel, "NarrowbandDemodulator", refuse)  # what make_demod makes
    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1})
    assert status == 409 and "no such channel" in err["error"]
    assert not node.app.live.is_open("x")


def test_a_channel_on_the_dongles_centre_moves_the_dongle(node: Running, fake_rtl: Path) -> None:
    node.may_listen("private")
    listen = {"mhz": 445.85, "mode": "nfm"}  # where the receiver is set
    status, st = node.call("POST", "/api/v1/radio/hand/x", listen)
    assert status == 200 and st["mhz"] == 445.85 and st["center_mhz"] == pytest.approx(445.6)
    wait_for(lambda: spawned(fake_rtl))
    assert "-f 445600000" in spawned(fake_rtl)[-1]
    # A scan doesn't stop on the centre either: the channel there is left out.
    st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 445.8, "mode": "nfm"})[1]
    assert st["center_mhz"] == pytest.approx(445.6)
    scan = {"freqs_mhz": [445.6, 445.7, 445.8], "mode": "nfm"}
    st = node.call("POST", "/api/v1/radio/hand/x/scan", scan)[1]
    assert [round(f, 3) for f in st["scan"]["freqs_mhz"]] == [445.7, 445.8]


def test_a_gain_of_zero_is_refused_rtl_sdr_would_take_it_as_automatic_gain(node: Running) -> None:
    node.may_listen("private")
    for bad in (0, -5, 300):
        status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1, "gain_db": bad})
        assert status == 409 and "The gain is a number" in err["error"]
    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1, "gain_db": "loud"})
    assert (status, err["code"]) == (400, "bad_request")
    assert not node.app.live.is_open("x")
    status, _ = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1, "gain_db": 0.9})
    assert status == 200


def test_a_frequency_in_the_wrong_unit_is_refused_with_the_right_one(node: Running) -> None:
    node.may_listen("private")
    status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446_006_250})
    assert status == 409 and "looks like Hz; frequencies are in MHz: 446.00625" in err["error"]
    for mhz in ("nan", -99.5):  # not a frequency at all: the route's own check
        status, err = node.call("POST", "/api/v1/radio/hand/x", {"mhz": mhz})
        assert (status, err["code"]) == (400, "bad_request"), err
    assert not node.app.live.is_open("x")
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1})
    status, err = node.call("POST", "/api/v1/radio/hand/x/scan", {"freqs_mhz": [446.1, "inf"]})
    assert (status, err["code"]) == (400, "bad_request")


def test_moving_the_dongle_doesnt_wait_for_itself(node: Running) -> None:
    node.may_listen("private")
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1})
    t = time.time()
    st = node.call("POST", "/api/v1/radio/hand/x", {"mhz": 99.5})[1]
    assert st["center_mhz"] == pytest.approx(99.2) and time.time() - t < 3


def test_an_idle_receiver_closes(node: Running, monkeypatch) -> None:
    node.may_listen("private")
    monkeypatch.setattr(live, "IDLE_CLOSE_S", 0.0)
    monkeypatch.setattr(live, "REAP_EVERY_S", 0.1)
    node.call("POST", "/api/v1/radio/hand/x", {"mhz": 446.1})
    wait_for(lambda: not node.app.live.is_open("x"))


def test_a_scan_reads_no_level_for_a_channel_its_receiver_no_longer_hears() -> None:
    """After the receiver moves, a channel above or below its window has no level (no empty
    slice averaged into NaN, no warning) and is never held."""
    import warnings
    from types import SimpleNamespace

    rx = object.__new__(LiveReceiver)
    cfg = SimpleNamespace(center_hz=446_000_000, sample_rate=2_400_000)
    rx.device = SimpleNamespace(config=cfg)
    rx._demod = None
    rx.tuning = Tuning(446_006_250, "nfm")
    inside, above, below = 446_006_250, 449_000_000, 443_000_000
    rx.scan = Scan([inside, above, below], "nfm", None, threshold_db=6.0)
    power = np.ones(live.LIVE_FFT)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        rx._scan_step(power, time.monotonic())
    assert set(rx.scan.levels) == {inside}
    assert rx.scan.holding is None


def test_a_fixed_squelch_is_kept_and_opens_only_above_its_level(node: Running) -> None:
    """``squelch_db`` over the API: a level far below what the receiver hears lets it through,
    one above it keeps the channel shut, and a word isn't a level."""
    hand = "/api/v1/radio/hand/x"
    for level, opened in ((-150.0, True), (0.0, False)):
        status, st = node.call("POST", hand, {"mhz": 99.5, "mode": "nfm", "squelch_db": level})
        assert status == 200 and st["squelch_db"] == level, st

        def shown(opened: bool = opened, level: float = level) -> bool:
            st = node.call("GET", hand)[1]
            return st["squelch_db"] == level and st["squelch_open"] is opened

        wait_for(shown, what=f"at {level} dB the squelch isn't {'open' if opened else 'shut'}")
    status, out = node.call("POST", hand, {"mhz": 99.5, "mode": "nfm", "squelch_db": "loud"})
    assert (status, out["code"]) == (400, "bad_request") and "squelch_db" in out["error"], out


def test_a_channel_skipped_as_its_scan_empties_waits_and_finds_none() -> None:
    """Skipping a channel while its kind is taken back waits for the scan to leave it out,
    then finds none left to skip, without failing."""
    scan = Scan(freqs=[156_800_000], mode="nfm", channel_hz=None)
    got: list[int | None] = []
    skipping = threading.Thread(target=lambda: got.append(scan.lock_out(156.8e6)))
    with scan.lock:
        skipping.start()
        skipping.join(0.2)
        assert skipping.is_alive()  # it waits while the scan's channels change
        scan.freqs = []
    skipping.join(5)
    assert got == [None] and scan.locked_out == set()


def test_taking_back_a_kind_leaves_its_channels_out_of_a_scan(node: Running) -> None:
    """A scan by hand over marine (utility) and private channels, the receiver resting on a
    marine one: taking back listening to private radio leaves its channels out at once, and
    the scan goes on with the marine one. Taking back the last kind a scan holds stops it, and
    the receiver stays where it is, on a kind still listened to."""
    node.may_listen("utility")
    node.may_listen("private")
    assert node.call("POST", "/api/v1/radio/hand/x", {"mhz": 157.3})[1]["privacy"] == "utility"
    asked = {"freqs_mhz": [156.8, 157.6, 157.8], "mode": "nfm"}
    st = node.call("POST", "/api/v1/radio/hand/x/scan", asked)[1]
    assert st["scan"]["freqs_mhz"] == [156.8, 157.6, 157.8]
    status, got = node.call("DELETE", "/api/v1/radio/confirmations/private/listen")
    assert status == 200 and got["stopped"]["tuned"] == []
    assert (got["stopped"]["scans"], got["stopped"]["scans_stopped"]) == (["x"], [])
    st = node.call("GET", "/api/v1/radio/hand/x")[1]
    assert st["open"] and st["scan"]["freqs_mhz"] == [156.8]

    node.may_listen("private")
    assert node.call("POST", "/api/v1/radio/hand/x", {"mhz": 157.6})[1]["privacy"] == "private"
    asked = {"freqs_mhz": [156.8], "mode": "nfm"}
    assert node.call("POST", "/api/v1/radio/hand/x/scan", asked)[1]["scan"] is not None
    status, got = node.call("DELETE", "/api/v1/radio/confirmations/utility/listen")
    assert (got["stopped"]["scans"], got["stopped"]["scans_stopped"]) == ([], ["x"])
    st = node.call("GET", "/api/v1/radio/hand/x")[1]
    assert st["open"] and st["scan"] is None and st["mhz"] == 157.6
