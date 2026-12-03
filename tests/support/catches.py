# SPDX-License-Identifier: Apache-2.0
"""Catches for the tests: words a watch wrote down on a frequency, a transmission caught and kept
with them, a catch and its words as a watch makes them, and what listening leaves behind once a
receiver has sent something."""

from __future__ import annotations

import argparse
import itertools
import time
from dataclasses import replace

import numpy as np

from tests.support.pipeline import result
from wavescribe.pipeline import Result
from wavescribe.radio.watch import Catch
from wavescribe.segment import Utterance
from wavescribe.store import Store

# Made-up channels in bands the plan has (CEPT, in ITU region 1).
TWO_M = 145_337_500  # amateur 2 m

PMR = 446_031_250  # PMR446 walkie-talkies, channel 3

SEQ = itertools.count(1)  # each utterance its own, as a source numbers them


def said(
    sid: str, freq: int, t: float, text: str, *, privacy: str, lang: str, **translations: str
) -> Result:
    """Words a watch (or anything that catches) wrote down on ``freq`` at ``t``."""
    r = result(sid, text, t, lang, **translations)
    r.station = replace(r.station, privacy=privacy)
    r.utterance = Utterance(sid, next(SEQ), r.utterance.samples, t, t + 1, t + 1.5, freq_hz=freq)
    return r


def caught(
    store: Store,
    sid: str,
    freq: int,
    t: float,
    text: str,
    *,
    privacy: str,
    lang: str = "de",
    band: str = "2m",
    **translations: str,
) -> int | None:
    """A transmission caught and kept as its class allows, with its words; the words' id."""
    r = said(sid, freq, t + 0.5, text, privacy=privacy, lang=lang, **translations)
    segment = store.add_transcript(r)
    store.add_translations(r)
    store.add_catch(
        Catch(
            freq,
            "nfm",
            t,
            t + 3.0,
            t - 0.3,
            np.zeros(16_000, np.float32),
            snr_db=18.0,
            peak_db=-35.0,
            station_id=sid,
            privacy=privacy,
            band=band,
            label="",
            voice=True,
        )
    )
    return segment


def catch(freq: int, t: float, *, privacy: str = "amateur", station: str = "walkies") -> Catch:
    return Catch(
        freq,
        "nfm",
        t,
        t + 3.0,
        t - 0.3,
        np.zeros(16_000, np.float32),
        snr_db=21.5,
        peak_db=-30.0,
        station_id=station,
        privacy=privacy,
        band="2m",
        label="Amateur 2 m",
        voice=True,
    )


def words(station_id: str, freq: int, t: float, text: str, privacy: str = "amateur"):
    """An utterance a watch transcribed on ``freq`` at ``t``."""
    r = result(station_id, text, t)
    r.station = replace(r.station, privacy=privacy)
    r.utterance = Utterance(station_id, 1, r.utterance.samples, t, t + 1, t + 1.5, freq_hz=freq)
    return r


def heard(args: argparse.Namespace) -> int:
    """What `listen` leaves behind once the receiver has sent something."""
    from wavescribe.sources.sdr import find_device

    find_device(args.tuned_stations[0].sdr.device.serial).heard_at = time.time()
    return 0
