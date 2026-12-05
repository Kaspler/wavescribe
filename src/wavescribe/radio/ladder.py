# SPDX-License-Identifier: Apache-2.0
"""What a signal is, rung by rung, each saying only what its evidence allows.

1. **The place** (at once): what the band plan lists there. It describes the place, never the
   signal: "walkie-talkies, channel 3" is a channel, not a walkie-talkie heard.
2. **The shape** (after a second or two of the spectrum): how wide, steady or now and then, and
   what it looks like: wide FM, narrow FM, AM, a flat block, data bursts, a bare carrier. Never
   what it is: a narrow FM signal may be a walkie-talkie or a radio microphone.
3. **The sound** (after seconds of audio, only where it may be demodulated): speech, music or
   nothing; a language only as "sounds like", and only from a model that tells languages
   apart with some confidence.
4. **A name** (where the signal carries one): an RDS name read twice. Until then everything is
   "looks like".

Nothing here demodulates or opens anything: each rung is a function over what the detector,
the demodulators and the models already measured.

``view`` puts the rungs in words for the page, which words nothing itself: a status ("Seen; not
heard yet", "Heard; still learning what it is", then Confirmed, Looks like or Unknown, so far)
and the four rungs, each saying what its evidence allows or why it waits. Only a name the
station sends confirms; the person's own name never does.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from wavescribe.languages import language_name, primary_subtag
from wavescribe.radio import bandplan, kinds, offers

# Rung 2. Widths are measured 10 dB under the signal's peak.
WIDE_HZ = 40_000  # wider than this is a wide signal (as the open-range detector notes them)
BLOCK_MIN_HZ = 100_000  # a flat block is at least this wide
FLAT_DB = 1.5  # the top of a flat block varies this little (spread of its middle, in dB)
SIDEBANDS_HZ = 4_000  # AM: the carrier's sidebands reach this wide 30 dB under the peak
ON_DB = 10.0  # a frame in which the signal stands this far over the floor has it on
STEADY = 0.8  # on in this share of the frames: steady
BURST_S = 0.5  # data comes in bursts shorter than this
BURSTS = 3  # and at least this many of them

# Rung 3.
# A language-telling model's likeliest language at least this likely: "sounds like" it. High,
# as a probe's few seconds of radio are noisy and its model splits them among close languages
# (Portuguese, Spanish, Galician): below it, plain "speech" says no more than is known.
SOUNDS_P = 0.8
SPEECH_S = 1.0  # this much speech found by the voice detector: speech
NOTHING_S = 10.0  # heard this long with no speech and no music: nothing heard
MUSIC_SHARE = 0.6  # this share of the music detector's windows calling it music: music


# Rung 1.


@dataclass(frozen=True)
class Place:
    band: str | None  # the band's id, None where no plan of the region lists one
    name: str | None  # its name, with the channel where it is on one ("…, channel 3")
    privacy: str  # the class the band plan gives (private where no plan lists it)


def place(freq_hz: float, region: str, width_hz: float | None = None) -> Place:
    """What the band plan lists at ``freq_hz``: rung 1. Cannot say what is transmitting."""
    band = bandplan.lookup(freq_hz, region, width_hz)
    privacy = bandplan.privacy_of(freq_hz, region, width_hz)
    if band is None:
        return Place(None, None, privacy)
    return Place(band.id, band.label(freq_hz), privacy)


# Rung 2.


@dataclass(frozen=True)
class Shape:
    """What the spectrum shows of one signal. ``kind`` is how it looks: "wide_fm",
    "narrow_fm", "am", "flat_block", "data_bursts", "carrier", or "nothing" (never on). It
    cannot say what the signal is or who sends it: a flat block is digital, and nothing in its
    shape says more."""

    kind: str
    width_hz: float
    steady: bool  # on in ``STEADY`` of the frames or more
    on_share: float
    bursts: int  # times it came on
    flat_db: float | None  # spread of a wide signal's top, dB (None when too narrow to say)


def power_frames(iq: np.ndarray, fft: int = 4096, per_frame: int = 29) -> np.ndarray:
    """IQ as frames of power (dB, linear average of ``per_frame`` Hann-windowed FFTs, centre
    in the middle): what the detector looks at, about 50 ms a frame at 2.4 MS/s."""
    n = len(iq) // (fft * per_frame) * fft * per_frame
    blocks = iq[:n].reshape(-1, per_frame, fft) * np.hanning(fft)
    power = (np.abs(np.fft.fft(blocks, axis=2)) ** 2).mean(axis=1)
    return 10 * np.log10(np.fft.fftshift(power, axes=1) + 1e-20)


def shape(frames_db: np.ndarray, floor_db: np.ndarray, bin_hz: float, frame_s: float) -> Shape:
    """Rung 2 from frames of power (a row per frame, a column per bin, dB) over a slice of
    spectrum holding one signal, and the noise floor of each bin."""
    over = frames_db - floor_db
    on = over.max(axis=1) >= ON_DB
    share = float(on.mean()) if len(on) else 0.0
    starts = int(np.count_nonzero(np.diff(np.concatenate([[0], on.astype(int)])) == 1))
    if not on.any():
        return Shape("nothing", 0.0, False, 0.0, 0, None)
    avg = 10 * np.log10(np.mean(10 ** (frames_db[on] / 10), axis=0))
    top = float(avg.max())
    above_floor = avg - floor_db
    # From the lowest bin to the highest within 10 dB (30 dB) of the peak: a spectrum of lines
    # (a tone on FM, the carrier and sidebands of AM) has gaps between them.
    peak = int(np.argmax(avg))
    lo, hi = _extent((avg >= top - 10) & (above_floor >= 6), peak)
    width10 = (hi - lo + 1) * bin_hz
    lo30, hi30 = _extent((avg >= top - 30) & (above_floor >= 3), peak)
    width30 = (hi30 - lo30 + 1) * bin_hz
    steady = share >= STEADY
    lengths = _runs(on) * frame_s
    flat = None
    kind: str
    if width10 >= WIDE_HZ:
        middle = avg[lo + (hi - lo) // 10 : hi - (hi - lo) // 10 + 1]
        flat = float(np.percentile(middle, 90) - np.percentile(middle, 10))
        kind = "flat_block" if width10 >= BLOCK_MIN_HZ and flat <= FLAT_DB else "wide_fm"
    elif width10 <= 3 * bin_hz:
        kind = "am" if width30 >= SIDEBANDS_HZ else "carrier"
    else:
        kind = "narrow_fm"
    if (
        kind in ("narrow_fm", "am", "carrier")
        and starts >= BURSTS
        and (np.median(lengths) < BURST_S)
    ):
        kind = "data_bursts"
    return Shape(kind, float(width10), steady, share, starts, flat)


def _extent(mask: np.ndarray, peak: int) -> tuple[int, int]:
    """The first and last bin of ``mask``, or the peak's alone if it has none."""
    where = np.flatnonzero(mask)
    return (int(where[0]), int(where[-1])) if len(where) else (peak, peak)


def _runs(on: np.ndarray) -> np.ndarray:
    """Lengths, in frames, of each stretch it was on."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    return edges[1::2] - edges[0::2]


# Rung 3.


def may_probe(privacy: str, confirmed: bool | None = None) -> str | None:
    """What a probe may take from a signal of class ``privacy`` that nobody kept: "voice"
    (whether someone speaks or music plays, and on broadcast FM the name it sends), or None
    (not demodulated at all). No probe recognises words; where a speech model that tells
    languages apart is already running, one that heard speech may guess the language it sounds
    like (radio/probe.py). Broadcast and amateur radio give it always; a kind that asks first
    gives it once the person has confirmed they may listen to it; digital radio nothing, since
    an analogue demodulator gives it nothing but noise. ``confirmed``: None reads the kind's
    ``listen`` (radio/confirmations.py)."""
    from wavescribe.radio import confirmations

    if privacy == "digital":
        return None
    if confirmed is None:
        confirmed = confirmations.confirmed(privacy, "listen")
    if confirmations.asks(privacy, "listen") and not confirmed:
        return None
    return "voice"


@dataclass(frozen=True)
class Sound:
    """What was heard: "speech", "music", "nothing" (long enough, and neither) or "listening"
    (not long enough to say). ``language``, with speech, is a language only a model that tells
    languages apart gave as likely; the words for it are "sounds like", never "is"."""

    kind: str
    language: str | None = None


def sound(
    heard_s: float,
    speech_s: float,
    music_windows: int,
    windows: int,
    languages: dict[str, float] | None = None,
) -> Sound:
    """Rung 3 from what the demodulated audio gave: seconds heard, seconds the voice detector
    called speech, how many of the music detector's windows called it music, and a
    language-telling model's probabilities (None where none ran; a speech recogniser's own
    guess is no such model and must not be passed)."""
    if windows and music_windows / windows >= MUSIC_SHARE and speech_s < SPEECH_S:
        return Sound("music")
    if speech_s >= SPEECH_S:
        return Sound("speech", sounds_like(languages))
    if heard_s >= NOTHING_S:
        return Sound("nothing")
    return Sound("listening")


def sounds_like(languages: dict[str, float] | None) -> str | None:
    """The language a language-telling model's probabilities make likely enough to say it
    "sounds like" (``SOUNDS_P``), or None: unsure, or no such model ran."""
    if not languages:
        return None
    best = max(languages, key=languages.__getitem__)
    return best if languages[best] >= SOUNDS_P else None


# Rung 4.


def name(rds: object | None) -> str | None:
    """The name a station sends (``dsp.rds.RdsInfo.name``: read at least twice, or voted
    segment by segment), or None. Only this rung ends "looks like"."""
    return getattr(rds, "name", None) if rds is not None else None


# The ladder in words (``view``).

RUNGS = ("Where", "Shape", "Sound", "What it is")
STATUS = {
    "seen": "Seen; not heard yet",
    "heard": "Heard; still learning what it is",
    "confirmed": "Confirmed",
    "looks_like": "Looks like",
    "unknown": "Unknown, so far",
}
# Why a rung waits.
LISTENING, NEEDS_RECEIVER, ASKS_FIRST, NOT_YET = (
    "listening",
    "needs_receiver",
    "asks_first",
    "not_yet",
)
# A receiver covers it but can't or may not listen to it for a moment (radio/probe.py): it is
# busy with other work, the shape has no sound in it, or speech can't be told apart here.
NEEDS_KEEPING = "needs_keeping"
# A free receiver staying on it listens for a moment: now, soon, or it did and heard nothing.
PROBING, NEXT, QUIET = "probing", "next", "quiet"
WAITS = {
    LISTENING: "Listening…",
    PROBING: "Listening for a moment…",
    NEXT: "A receiver here listens to it for a moment soon",
    QUIET: "Nothing heard while a receiver listened for a moment; it listens again now and then",
    NEEDS_RECEIVER: "Needs a receiver to stay here",
    NEEDS_KEEPING: (
        "The receiver here can't listen to it by itself now: press Hear it to listen "
        "yourself, or free a receiver"
    ),
    NOT_YET: "Not identified yet",
}
BURSTS_SOUND = "Bursts too short for a voice"
TRY_UNLISTED = (
    "Nothing is listed here in this region's band plan. Stay longer, or note its "
    "frequency and look it up."
)
TRY_CARRIER = (
    "A steady line with nothing on it may be a link between two places, or a device "
    "left on. Stay longer, or note its frequency and look it up."
)


@dataclass(frozen=True)
class Heard:
    """What a receiver listening to it gave: a kept station running on it. ``speech`` and
    ``music``: an utterance passed the speech/music gate, or the gate called one a song;
    ``language``: the language set on the station (never ``auto``, never a recogniser's guess);
    ``line``: its latest line, with a translation (``translated`` in ``into``). Or what a short
    listen heard: ``speech``, ``music``, and ``sounds_like``, a language a language-telling
    model found likely (``sounds_like()``), said as "sounds like", never "is"."""

    speech: bool = False
    music: bool = False
    language: str | None = None
    sounds_like: str | None = None
    line: str | None = None
    translated: str | None = None
    into: str | None = None


def shape_words(
    looks_like: str | None,
    *,
    steady: bool | None = None,
    bursts: int = 0,
    swept_kind: str | None = None,
) -> str | None:
    """Rung 2 in words: how it looks (``Shape.kind``, steady and how often it came on), or a
    sweep's width alone (``swept_kind``: "wide" or "narrow") when nothing else measured it."""
    if looks_like == "wide_fm":
        return "Wide and steady, like a broadcast station" if steady else "Wide, now and then"
    if looks_like == "flat_block":
        return "Wide and flat on top, like a digital block"
    if looks_like == "narrow_fm":
        if steady:
            return "Narrow and steady, no gaps"
        return "Narrow, in short bursts" if bursts >= 2 else "Narrow, now and then"
    if looks_like == "am":  # a strong line with a little either side: AM, or a quiet FM voice
        return "Narrow, a strong carrier in the middle" + (
            ", steady" if steady else ", now and then"
        )
    if looks_like == "carrier":
        return "A single line, nothing either side of it"
    if looks_like == "data_bursts":
        return "Very short bursts, again and again"
    if swept_kind is not None:
        return ("Wide" if swept_kind == "wide" else "Narrow") + ", as one pass saw it"
    return None


def _rung(
    n: int, says: str | None, reason: str | None = None, words: str | None = None
) -> dict[str, Any]:
    if says is not None:
        return {"n": n, "name": RUNGS[n - 1], "says": says, "waits": None}
    return {
        "n": n,
        "name": RUNGS[n - 1],
        "says": None,
        "waits": {"reason": reason, "words": words or WAITS[reason or NOT_YET]},
    }


def view(
    *,
    place: Place,
    band_name: str | None,
    looks_like: str | None,
    steady: bool | None = None,
    bursts: int = 0,
    swept_kind: str | None = None,
    covered: bool = False,
    listen_confirmed: bool = True,
    heard: Heard | None = None,
    listening: bool = False,
    talk_or_music: str | None = None,
    pty_name: str | None = None,
    probe: str | None = None,
    keep_words: str | None = None,
    quiet_words: str | None = None,
    stay_teaches: str = "shape",
    station_name: str | None = None,
    your_name: str | None = None,
    ignored: bool = False,
) -> dict[str, Any]:
    """The ladder of one find, in words: ``status`` (``id``, ``words``, ``try``), ``rungs``
    (each ``n``, ``name`` and either ``says`` or ``waits``: ``reason`` and ``words``), ``rung``
    (the highest that says something), ``short`` (the few words a label shows after the
    frequency: ``_short``), ``name_from`` (``station``, ``you`` or None), ``swept`` and
    ``ignored``.

    ``covered``: a running receiver's window holds it now (its shape comes at the next look);
    ``listening``: a kept station on it runs (its sound comes as it is heard); ``heard``: what
    that station gave, or a probe; ``probe``: where a free receiver covers it and may listen to
    it for a moment, ``PROBING``, ``NEXT`` or ``QUIET`` (None: it can't or may not, so adding
    it is what lets it be heard, ``NEEDS_KEEPING``, said as ``keep_words`` say when given: why,
    with the receiver's name, and the ways out; ``QUIET`` as ``quiet_words`` say when given:
    too weak here, and what may help); ``stay_teaches``: what a free receiver
    staying on it would add, "name" (broadcast FM: its sound, and its name if it sends one),
    "sound" or "shape" (a probe can't or may not listen to it);
    ``talk_or_music``: from the programme type it sends (RDS);
    ``station_name``: the name it sends (RDS), ``your_name``: the one you gave it."""
    cls = place.privacy
    rungs = [_rung(1, place.name or "Not in this region's band plan")]
    # 2: shape.
    shaped = shape_words(looks_like, steady=steady, bursts=bursts, swept_kind=swept_kind)
    rungs.append(_rung(2, shaped, LISTENING if covered else NEEDS_RECEIVER))
    # 3: sound.
    sound_said = _sound(cls, looks_like, heard, talk_or_music, pty_name)
    if sound_said is not None:
        rungs.append(_rung(3, sound_said))
    elif not listen_confirmed:
        said = f"Waits for your tick: listening to {kinds.name(cls)} asks first"
        rungs.append(_rung(3, None, ASKS_FIRST, said))
    else:
        wait = LISTENING if listening else (probe or NEEDS_KEEPING) if covered else NEEDS_RECEIVER
        words = keep_words if wait == NEEDS_KEEPING else quiet_words if wait == QUIET else None
        rungs.append(_rung(3, None, wait, words))
    # 4: what it is.
    status, tip, name_from, what = "seen", None, None, None
    if station_name:
        what, status, name_from = (
            f"{station_name}. It sends its own name, so this is certain",
            "confirmed",
            "station",
        )
    elif your_name:
        what, status, name_from = f"{your_name}, as you named it", "looks_like", "you"
    elif sound_said is not None:
        what, status, tip = _what(place, band_name, looks_like, heard, talk_or_music)
    rungs.append(_rung(4, what, NOT_YET))
    if what is None:
        status = "heard" if sound_said is not None else "seen"
    out_status: dict[str, Any] = {"id": status, "words": STATUS[status], "try": tip}
    said = [r["n"] for r in rungs if r["says"] is not None]
    short = (
        station_name
        or your_name
        or _short(cls, looks_like, heard, talk_or_music)
        or (
            "listening…"
            if rungs[2]["waits"] and rungs[2]["waits"]["reason"] in (LISTENING, PROBING)
            else None
        )
    )
    return {
        "status": out_status,
        "rungs": rungs,
        "rung": max(said),
        "short": short,
        "name_from": name_from,
        "swept": swept_kind is not None,
        "ignored": ignored,
        "stay_teaches": stay_teaches,
    }


SPEECH_HEARD = "Speech heard. Which language is spoken?"


def offer(heard: Heard | None, *, kept: bool) -> dict[str, Any] | None:
    """What adding a find offers once speech was heard there and it isn't one of the person's
    stations (``kept``): ``language``, the one it sounds like, and ``words``, the offer to add
    it in that language as one act ("Sounds like French. Add it as a station in French?"); with
    no guess, no language and the question which is spoken (``SPEECH_HEARD``), which the
    person answers before it is added. None where no speech was heard. It is only offered:
    nothing is added by itself."""
    if kept or heard is None or not heard.speech:
        return None
    if heard.sounds_like:
        name = language_name(primary_subtag(heard.sounds_like))
        words = f"Sounds like {name}. Add it as a station in {name}?"
        return {"language": heard.sounds_like, "words": words}
    return {"language": None, "words": SPEECH_HEARD}


def _short(
    cls: str, looks_like: str | None, heard: Heard | None, talk_or_music: str | None
) -> str | None:
    """Rung 3 in a few words, as ``_sound`` says it, or None while it says nothing: "speech,
    French", "music", "talk"; "digital", "short bursts". The
    language is the one set on the station, by its name alone ("French")."""
    if cls == "digital":
        return "digital"
    if looks_like == "data_bursts":
        return "short bursts"
    kind = None
    if heard is not None and (heard.speech or heard.music):
        kind = (
            "music and speech"
            if heard.speech and heard.music
            else "music"
            if heard.music
            else "speech"
        )
    elif talk_or_music is not None:
        kind = talk_or_music
    if kind is None and not (heard is not None and heard.line):
        return None
    if heard is not None and heard.language:
        return f"{kind or 'speech'}, {language_name(primary_subtag(heard.language))}"
    if heard is not None and heard.sounds_like and heard.speech:
        return f"{kind}, sounds like {language_name(primary_subtag(heard.sounds_like))}"
    return kind or "speech"


def sound_words(heard: Heard) -> str | None:
    """What a listen heard, as rung 3 says it ("Speech; it sounds like French."), or None
    where it heard neither speech nor music."""
    return _sound("broadcast", None, heard, None, None)


def _sound(
    cls: str,
    looks_like: str | None,
    heard: Heard | None,
    talk_or_music: str | None,
    pty_name: str | None,
) -> str | None:
    """Rung 3 in words, or None while nothing says it."""
    if cls == "digital":  # heard by hand, it is noise: the note beside Hear it says so
        return offers.DIGITAL_NOTE
    if looks_like == "data_bursts":
        return BURSTS_SOUND
    kind = None
    if heard is not None and (heard.speech or heard.music):
        kind = (
            "Music and speech"
            if heard.speech and heard.music
            else "Music"
            if heard.music
            else "Speech"
        )
    elif talk_or_music is not None:
        kind = "Talk" if talk_or_music == "talk" else "Music"
    if kind is None and not (heard is not None and heard.line):
        return None
    said = kind or "Speech"
    if heard is not None and heard.language:
        said += f", in {language_name(heard.language)}"
    elif heard is not None and heard.sounds_like and heard.speech:
        said += f"; it sounds like {language_name(heard.sounds_like)}"
    if talk_or_music is not None and pty_name:
        said += f"; its programme type: {pty_name}"
    said += "."
    if heard is not None and heard.line:
        said += f" Last heard: \u201c{heard.line}\u201d"
        if heard.translated and heard.into:
            said += f" In {language_name(heard.into)}: \u201c{heard.translated}\u201d"
    return said


def _what(
    place: Place,
    band_name: str | None,
    looks_like: str | None,
    heard: Heard | None,
    talk_or_music: str | None,
) -> tuple[str, str, str | None]:
    """Rung 4 without a name: (words, status, what to try)."""
    if place.band is None:
        return "Unknown, so far", "unknown", TRY_UNLISTED
    if looks_like == "carrier":
        return "Unknown, so far", "unknown", TRY_CARRIER
    band = band_name or place.name or "this band"
    if place.privacy == "digital":
        return f"{band}: a digital service, by where it is", "looks_like", None
    if looks_like == "data_bursts":
        return f"{band}: a device sending data, by its short bursts", "looks_like", None
    if place.privacy == "broadcast" and looks_like in (None, "wide_fm", "am"):
        kind = talk_or_music or (
            "music" if heard is not None and heard.music and not heard.speech else None
        )
        what = {"talk": "A talk station", "music": "A music station"}.get(
            kind or "", "A broadcast station"
        )
        if heard is not None and heard.language:
            what += f" in {language_name(heard.language)}"
        return f"{what}. It sends no name, so it stays unnamed", "looks_like", None
    how = "sounds" if heard is not None and (heard.speech or heard.music) else "looks"
    return f"{band}, by where it is and how it {how}", "looks_like", None
