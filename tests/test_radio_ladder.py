# SPDX-License-Identifier: Apache-2.0
"""The recognition ladder's rungs (radio/ladder.py), each on what it is allowed to see: the band
plan, the spectrum of the made-up sky (tests/fake_world.py), what the audio gave, a name."""

from __future__ import annotations

import numpy as np
import pytest

from tests.fake_world import World
from wavescribe.dsp.rds import RdsInfo
from wavescribe.dsp.wfm import iq_from_u8
from wavescribe.radio import ladder
from wavescribe.radio.ladder import Place, Sound, may_probe, name, place, power_frames, shape

RATE = 2_400_000
CENTRE = 446_000_000
FFT = 4096
BIN_HZ = RATE / FFT
FRAME_S = 29 * FFT / RATE


@pytest.mark.parametrize(
    ("freq", "expected"),
    [
        (446_031_250, Place("pmr446", "PMR446 walkie-talkies, channel 3", "private")),
        (92_400_000, Place("fm", "FM broadcast", "broadcast")),
        (120_500_000, Place("airband", "Airband (civil aviation voice)", "utility")),
        (25_000_000, Place(None, None, "private")),  # no plan lists it: kept as private
    ],
)
def test_rung_one_names_the_place_not_the_signal(freq: int, expected: Place) -> None:
    assert place(freq, "cept") == expected


def frames(transmitters: list[dict], seconds: float) -> np.ndarray:
    tuned = World({"transmitters": transmitters}).tune(CENTRE, RATE)
    iq = np.concatenate([iq_from_u8(tuned.u8()) for _ in range(round(seconds / 0.256))])
    return power_frames(iq, FFT)


FLOOR = np.median(frames([], 1.0), axis=0)


def looks(transmitters: list[dict], offset_hz: float, half_hz: float, seconds: float = 3.0):
    """Rung 2 over the slice ``offset_hz ± half_hz`` of the window."""
    lo = round(FFT / 2 + (offset_hz - half_hz) / BIN_HZ)
    hi = round(FFT / 2 + (offset_hz + half_hz) / BIN_HZ)
    f = frames(transmitters, seconds)
    return shape(f[:, lo:hi], FLOOR[lo:hi], BIN_HZ, FRAME_S)


def tx(kind: str, offset_hz: float, **kw: object) -> dict:
    return {"kind": kind, "mhz": (CENTRE + offset_hz) / 1e6, **kw}


def test_rung_two_broadcast_fm_is_wide_and_steady() -> None:
    s = looks([tx("wfm", 400_000, tone_hz=1000)], 400_000, 150_000)
    assert (s.kind, s.steady, s.bursts) == ("wide_fm", True, 1)
    assert 80_000 < s.width_hz < 200_000 and s.flat_db is not None and s.flat_db > ladder.FLAT_DB


def test_rung_two_a_digital_block_is_flat_topped() -> None:
    s = looks([tx("block", 0, width_khz=1536, level=0.05)], 0, 1_000_000)
    assert s.kind == "flat_block" and s.steady
    assert s.width_hz == pytest.approx(1_536_000, rel=0.05)


@pytest.mark.parametrize(
    ("transmitter", "kind"),
    [
        (tx("nfm", 300_000, tone_hz=1000, level=0.05), "narrow_fm"),
        (tx("am", 300_000, tone_hz=2500, level=0.05), "am"),
        (tx("line", 300_000, level=0.02), "carrier"),
    ],
)
def test_rung_two_narrow_signals(transmitter: dict, kind: str) -> None:
    s = looks([transmitter], 300_000, 15_000)
    assert s.kind == kind and s.steady
    assert s.width_hz < ladder.WIDE_HZ


def test_rung_two_short_bursts_again_and_again_look_like_data() -> None:
    burst = tx("nfm", 300_000, period_s=1.0, on_s=0.2, level=0.05)
    s = looks([burst], 300_000, 15_000, seconds=6.0)
    assert s.kind == "data_bursts" and not s.steady and s.bursts >= 5


def test_rung_two_a_walkie_talkie_now_and_then_is_narrow_fm_and_not_steady() -> None:
    talk = tx("nfm", 300_000, period_s=4.0, on_s=2.0, level=0.05)
    s = looks([talk], 300_000, 15_000, seconds=8.0)
    assert s.kind == "narrow_fm" and not s.steady and s.bursts == 2
    assert s.on_share == pytest.approx(0.5, abs=0.1)


def test_rung_two_with_nothing_there() -> None:
    assert looks([], 300_000, 15_000).kind == "nothing"


@pytest.mark.parametrize(
    ("privacy", "confirmed", "allowed"),
    [
        # "voice": whether someone speaks or music plays. No probe recognises words, on any kind.
        ("broadcast", False, "voice"),
        ("amateur", False, "voice"),
        ("utility", False, None),
        ("utility", True, "voice"),
        ("private", False, None),  # the default: not before the person confirms listening
        ("private", True, "voice"),  # then as utility radio
        ("digital", True, None),  # a fact: an analogue demodulator gives it nothing but noise
    ],
)
def test_what_a_probe_may_take_by_class(privacy: str, confirmed: bool, allowed: str | None) -> None:
    assert may_probe(privacy, confirmed) == allowed


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((2.0, 0.0, 0, 0, None), Sound("listening")),
        ((12.0, 0.1, 0, 10, None), Sound("nothing")),
        ((6.0, 0.2, 5, 6, None), Sound("music")),
        ((6.0, 3.0, 5, 6, None), Sound("speech")),  # a voice over music is speech
        ((6.0, 3.0, 0, 6, {"pt": 0.9, "es": 0.08}), Sound("speech", "pt")),
        ((6.0, 3.0, 0, 6, {"pt": 0.45, "es": 0.4}), Sound("speech")),  # not sure enough
        ((6.0, 3.0, 0, 6, {"pt": 0.7, "gl": 0.25}), Sound("speech")),  # close languages: unsure
    ],
)
def test_rung_three_from_what_the_audio_gave(args: tuple, expected: Sound) -> None:
    assert ladder.sound(*args) == expected


def test_rung_four_a_name_read_twice() -> None:
    info = RdsInfo(names={"VALLEY": 1})
    assert name(info) is None and name(None) is None
    info.names["VALLEY"] = 2
    assert name(info) == "VALLEY"


# The ladder in words (``ladder.view``): made-up places and stations.

FM = Place("fm", "FM broadcast", "broadcast")
BIZ = Place("pmr-biz", "Business radio, channel 4", "utility")
WALKIE = Place("pmr446", "PMR446, channel 3", "private")
DAB = Place("dab", "DAB, block 12C", "digital")
NOWHERE = Place(None, None, "private")


def said(v: dict) -> list[str | None]:
    return [r["says"] for r in v["rungs"]]


def waits(v: dict) -> list[str | None]:
    return [r["waits"]["reason"] if r["waits"] else None for r in v["rungs"]]


def test_a_station_that_sends_its_name_is_confirmed() -> None:
    v = ladder.view(place=FM, band_name="FM broadcast", looks_like="wide_fm", steady=True,
                    talk_or_music="music", station_name="Lighthouse FM")  # fmt: skip
    assert v["status"] == {"id": "confirmed", "words": "Confirmed", "try": None}
    assert said(v)[:2] == ["FM broadcast", "Wide and steady, like a broadcast station"]
    assert said(v)[2] == "Music."
    assert said(v)[3] == "Lighthouse FM. It sends its own name, so this is certain"
    assert (v["rung"], v["name_from"], v["swept"], v["ignored"]) == (4, "station", False, False)
    assert v["short"] == "Lighthouse FM"


def test_your_own_name_never_confirms() -> None:
    v = ladder.view(place=FM, band_name="FM broadcast", looks_like="wide_fm", steady=True,
                    your_name="Kitchen radio")  # fmt: skip
    assert v["status"]["id"] == "looks_like" and v["name_from"] == "you"
    assert said(v)[3] == "Kitchen radio, as you named it" and v["short"] == "Kitchen radio"


def test_talk_in_a_set_language_with_its_last_line_looks_like_a_talk_station() -> None:
    heard = ladder.Heard(speech=True, language="fr-FR", line="la météo de la côte",
                         translated="the weather for the coast", into="en")  # fmt: skip
    v = ladder.view(place=FM, band_name="FM broadcast", looks_like="wide_fm", steady=True,
                    heard=heard, listening=True, talk_or_music="talk", pty_name="News")  # fmt: skip
    assert said(v)[2] == ("Speech, in French (France); its programme type: News. Last heard: "
                          "“la météo de la côte” In English: "
                          "“the weather for the coast”")  # fmt: skip
    assert v["status"]["id"] == "looks_like" and v["short"] == "speech, French"
    assert said(v)[3] == "A talk station in French (France). It sends no name, so it stays unnamed"


def test_a_programme_type_alone_says_talk_and_a_find_is_heard_but_not_yet_known() -> None:
    v = ladder.view(place=FM, band_name="FM broadcast", looks_like=None, swept_kind="wide",
                    talk_or_music="talk", pty_name="News")  # fmt: skip
    assert said(v)[1] == "Wide, as one pass saw it" and v["swept"]
    assert said(v)[2] == "Talk; its programme type: News." and v["short"] == "talk"
    assert v["status"]["id"] == "looks_like"  # a broadcast talk station that sends no name


def test_seen_and_not_heard_waits_for_a_receiver_and_says_not_yet_after() -> None:
    v = ladder.view(place=BIZ, band_name="Business radio", looks_like=None)
    assert v["status"] == {"id": "seen", "words": "Seen; not heard yet", "try": None}
    assert waits(v) == [None, "needs_receiver", "needs_receiver", "not_yet"]
    assert v["rungs"][3]["waits"]["words"] == "Not identified yet" and v["rung"] == 1
    assert v["short"] is None  # nothing listens: nothing to say
    covered = ladder.view(place=BIZ, band_name="Business radio", looks_like=None, covered=True)
    assert covered["rungs"][1]["waits"] == {"reason": "listening", "words": "Listening…"}
    # Staying shows the shape only: hearing it takes keeping it; a kind that asks, the tick first.
    assert covered["rungs"][2]["waits"]["reason"] == "needs_keeping"
    for reason in (ladder.PROBING, ladder.NEXT, ladder.QUIET):  # a free receiver listens
        got = ladder.view(place=FM, band_name="FM broadcast", looks_like="wide_fm",
                          covered=True, probe=reason)  # fmt: skip
        assert got["rungs"][2]["waits"] == {"reason": reason, "words": ladder.WAITS[reason]}
        assert got["short"] == ("listening…" if reason == ladder.PROBING else None)
    assert covered["rungs"][2]["waits"]["words"] == (
        "The receiver here can't listen to it now: add it as a station to hear it, or free a "
        "receiver")  # fmt: skip
    said_why = ladder.view(place=BIZ, band_name="Business radio", looks_like=None, covered=True,
                           keep_words="Receiver A is tuned by hand…")  # fmt: skip
    assert said_why["rungs"][2]["waits"] == {"reason": "needs_keeping",
                                             "words": "Receiver A is tuned by hand…"}  # fmt: skip
    fm = ladder.view(place=FM, band_name="FM broadcast", looks_like="wide_fm", steady=True,
                     covered=True)  # fmt: skip
    assert waits(fm) == [None, None, "needs_keeping", "not_yet"] and fm["short"] is None
    ticked = ladder.view(place=BIZ, band_name="Business radio", looks_like=None, covered=True,
                         listen_confirmed=False)  # fmt: skip
    assert ticked["rungs"][2]["waits"]["reason"] == "asks_first"


def test_a_kind_that_asks_first_waits_for_your_tick() -> None:
    v = ladder.view(place=BIZ, band_name="Business radio", looks_like="narrow_fm", bursts=3,
                    listen_confirmed=False)  # fmt: skip
    assert said(v)[1] == "Narrow, in short bursts"
    assert v["rungs"][2]["waits"] == {
        "reason": "asks_first",
        "words": "Waits for your tick: listening to aircraft and ship radio asks first",
    }
    assert v["status"]["id"] == "seen" and v["short"] is None  # never listening before the tick


def test_private_radio_once_confirmed_says_what_it_heard_as_utility_radio_does() -> None:
    unconfirmed = ladder.view(place=WALKIE, band_name="PMR446", looks_like="narrow_fm",
                              covered=True, listen_confirmed=False)  # fmt: skip
    assert unconfirmed["rungs"][2]["waits"]["reason"] == "asks_first"
    assert unconfirmed["short"] is None  # quiet by default: nothing listened to before the tick
    quiet = ladder.view(place=WALKIE, band_name="PMR446", looks_like="narrow_fm",
                        listening=True, heard=ladder.Heard())  # fmt: skip
    assert quiet["rungs"][2]["waits"]["reason"] == "listening" and quiet["status"]["id"] == "seen"
    assert quiet["short"] == "listening…"
    # Your own walkie-talkie, added as a station: its words are shown live, in its language.
    v = ladder.view(
        place=WALKIE,
        band_name="PMR446",
        looks_like="narrow_fm",
        listening=True,
        heard=ladder.Heard(speech=True, language="nl-NL", line="kom je eten?"),
    )
    assert said(v)[2] == "Speech, in Dutch (Netherlands). Last heard: \u201ckom je eten?\u201d"
    assert v["short"] == "speech, Dutch"
    assert said(v)[3] == "PMR446, by where it is and how it sounds"


def test_digital_says_there_is_no_sound_and_nothing_of_what_protects_it() -> None:
    v = ladder.view(place=DAB, band_name="DAB", looks_like="flat_block", steady=True)
    assert said(v)[1:] == ["Wide and flat on top, like a digital block",
                           "Digital: Wavescribe gives no sound from it",
                           "DAB: a digital service, by where it is"]  # fmt: skip
    assert v["short"] == "digital"
    assert not any(w in str(v).lower() for w in ("encrypt", "protect", "scrambl", "secur"))


def test_short_bursts_are_too_short_for_a_voice() -> None:
    v = ladder.view(
        place=Place("srd433", "433 MHz short-range devices", "private"),
        band_name="433 MHz short-range devices",
        looks_like="data_bursts",
    )
    assert said(v)[1:] == ["Very short bursts, again and again", "Bursts too short for a voice",
                           "433 MHz short-range devices: a device sending data, by its short "
                           "bursts"]  # fmt: skip
    assert v["short"] == "short bursts"


@pytest.mark.parametrize(("place", "looks_like", "tip"), [
    (NOWHERE, "narrow_fm", ladder.TRY_UNLISTED),
    (BIZ, "carrier", ladder.TRY_CARRIER),
])  # fmt: skip
def test_unknown_so_far_says_what_to_try(place: Place, looks_like: str, tip: str) -> None:
    heard = ladder.Heard(speech=True)
    v = ladder.view(place=place, band_name=None, looks_like=looks_like, heard=heard,
                    listening=True)  # fmt: skip
    assert v["status"] == {"id": "unknown", "words": "Unknown, so far", "try": tip}
    assert said(v)[3] == "Unknown, so far"
