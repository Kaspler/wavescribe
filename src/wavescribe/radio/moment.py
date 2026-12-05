# SPDX-License-Identifier: Apache-2.0
"""Listening for a moment, asked for: the person (``radio moment``, ``POST
/api/v1/radio/moment``) asks a receiver whose window holds a find to listen to it now, and is
told what it heard: speech, music or neither, and, where a speech model that tells languages
apart is running already, the language it sounds like, with the offer to add it as a station
in that language (``ladder.offer``). Nothing is added by itself, and no words or sound are
kept; what it heard is kept with the find, as a probe's is (``MarkKeeper``).

It is the probe of radio/probe.py, asked for: the same demodulation through the window the
receiver holds (no retune: AM on medium wave and shortwave broadcasting, on the band's own
channel, 9 kHz, or 10 on medium wave in the Americas), the same 8 seconds of sound and 16
seconds at most, the same gate and language teller, and the same things never done: nothing kept
as words or sound, no model loaded for it, no receiver opened, moved or held. Only a receiver on
already and free, or writing stations, listens (``MarkKeeper.moment_at``); a look around doesn't
go to shortwave yet, so there a receiver the person puts on the window is the way.

Refused, each with its sentence and the way out (``MomentError``): digital radio (no decoder),
single sideband (heard as AM it is noise taken for speech), a shape with no sound in it, a kind
of radio the person hasn't confirmed they may listen to (the find's own, ``kind_at``: the listen
confirmation's own refusal), the music filter not here, listening paused, no receiver taking it
in now, or every one that does busy with other work."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from wavescribe.config import asks_to_confirm
from wavescribe.radio import bandplan, confirmations, kinds, ladder
from wavescribe.radio.marking import NEAR_NARROW_HZ, NEAR_WIDE_HZ
from wavescribe.radio.service import RadioError, require_listen
from wavescribe.radio.words import receiver_name

if TYPE_CHECKING:
    from wavescribe.radio.marking import MarkKeeper
    from wavescribe.radio.probe import Moment

# Why each receiver isn't free now, by id: a code and the rest of a sentence after its name
# (``RadioService.busy``).
Busy = Callable[[], dict[str, tuple[str, str]]]

HEAR_IT = "Press Hear it to listen yourself"

WORDS = {
    "waiting": ladder.WAITS[ladder.NEXT] + ".",
    "listening": ladder.WAITS[ladder.PROBING],
    "missed": "Not listened to in time: the receiver moved or stayed busy. Ask again.",
}
NEITHER = "Neither speech nor music heard."


class MomentError(RadioError):
    """A moment's listening that can't be had; ``code`` says why (module docstring)."""


def kind_at(keeper: MarkKeeper, freq_hz: int) -> str:
    """The kind a moment at ``freq_hz`` listens as: the find's own there, the kind it is held
    and shown under, which may be stricter than its place's (after a change of region, or by
    its own width at a band's edge); else the place's. Who may ask and be told, and what the
    person confirms, go by it."""
    m = keeper.moment_at(freq_hz)[0]
    return m.privacy if m is not None else bandplan.privacy_of(freq_hz, keeper.marks.region)


def ask(keeper: MarkKeeper, busy_now: Busy, freq_hz: int, *, paused: bool) -> dict[str, Any]:
    """Ask ``keeper``'s receivers for a moment's listening at ``freq_hz``: how it stands
    (``told``), or ``MomentError``. ``busy_now``: why each receiver isn't free, read only when
    one takes it in; ``paused``: listening is paused (``app.paused_since``), as scans read it."""
    region = keeper.marks.region
    m, target, covering = keeper.moment_at(freq_hz)
    width = m.width_hz if m is not None and m.kind == "wide" else None
    kind = kind_at(keeper, freq_hz)
    band = bandplan.lookup(freq_hz, region, width)
    mhz = f"{bandplan.mhz_text(freq_hz / 1e6)} MHz"
    if kind == "digital":
        raise MomentError(
            "Not listened to for a moment: it is digital radio, which Wavescribe has no "
            f"decoder for, so it would hear only noise. {HEAR_IT}.",
            "digital",
        )
    if band is not None and band.voice == "ssb":
        raise MomentError(
            f"{bandplan.SSB_NOTE} So it isn't listened to for a moment: heard as AM, that hiss "
            "could be taken for speech.",
            "ssb",
        )
    if ladder.may_probe(kind) is None:  # its kind's listen confirmation, as Hear it asks
        _confirmed(freq_hz, kind, band, region)
    if target is None:
        if not keeper.probes.can_hear() and (m is None or m.kind != "wide"):
            raise MomentError(
                f"Listening for a moment needs the music filter (Settings → Languages). {HEAR_IT}.",
                "cant_hear",
            )
        raise MomentError(
            f"Not listened to for a moment: its shape holds no sound to tell. {HEAR_IT}.",
            "no_sound",
        )
    if paused:
        raise MomentError("Listening is paused: resume it, then ask again.", "paused")
    if not covering:
        raise MomentError(
            f"No receiver takes in {mhz} now, so none can listen to it for a moment. Put a free "
            f"receiver there (on Radio, Stay here), or press Hear it to listen yourself.",
            "not_covered",
        )
    busy = busy_now()
    free = [r for r in covering if r not in busy or busy[r][0] in ("writing", "covering")]
    if not free:
        rid = covering[0]
        doing = busy[rid][1]
        raise MomentError(
            f"Receiver {receiver_name(rid)} {doing}, so it can't listen to it for a moment now. "
            "Press Hear it to listen yourself, or free a receiver.",
            "busy",
            receiver=rid,
        )
    keeper.probes.ask(target, keeper.now())
    return told(keeper, freq_hz, receiver=free[0])


def _confirmed(freq_hz: int, kind: str, band: bandplan.Band | None, region: str) -> None:
    """Refuse (``acknowledge``) a moment as ``kind``, not confirmed for listening: Hear it's
    refusal where the place is of that kind (``require_listen``), else the same fields with a
    sentence that says the find is held as that kind."""
    if bandplan.privacy_of(freq_hz, region) == kind:
        require_listen(freq_hz, (band.mode if band is not None else None) or "nfm", region, None)
    mhz = bandplan.mhz_text(freq_hz / 1e6)
    raise MomentError(
        f"The find at {mhz} MHz is held as {kinds.name(kind)} ({kinds.label(kind)}). Laws on "
        f"receiving it differ by country. {asks_to_confirm('Confirm')}",
        "acknowledge",
        privacy=kind,
        kind=kind,
        act="listen",
        says=confirmations.says(kind, "listen"),
        confirm=confirmations.route(kind, "listen"),
    )


def _may_hear(kind: str) -> bool:
    """Whether a moment of ``kind`` may still be listened to: its listen confirmation, read
    now (``ladder.may_probe``)."""
    return ladder.may_probe(kind) is not None


def _words(m: Moment) -> str | None:
    if m.state == "taken_back":
        name = kinds.name(m.target.privacy)
        return f"Not listened to: listening to {name} was taken back. Confirm it to ask again."
    return WORDS.get(m.state)


def told(keeper: MarkKeeper, freq_hz: int, receiver: str | None = None) -> dict[str, Any]:
    """How the moment asked for at ``freq_hz`` stands: ``state`` (``waiting``, ``listening``,
    ``heard``, ``missed``, ``taken_back`` (its kind's listen confirmation was taken back before
    it was heard: said at once), or ``none`` where none was asked), ``words``, and once heard
    ``speech``, ``music``, ``sounds_like`` (a guess, said as one), ``telling`` (the language is
    being told still) and ``offer`` (``ladder.offer``)."""
    m: Moment | None = keeper.probes.moment(freq_hz, keeper.now())
    if m is not None and m.state in ("waiting", "listening") and not _may_hear(m.target.privacy):
        keeper.probes.taken_back(freq_hz)
        m = keeper.probes.moment(freq_hz, keeper.now())
    out: dict[str, Any] = {
        "mhz": round(freq_hz / 1e6, 6),
        "receiver": receiver,
        "state": m.state if m is not None else "none",
        "words": _words(m) if m is not None else None,
        "speech": None,
        "music": None,
        "sounds_like": None,
        "telling": False,
        "offer": None,
    }
    if m is None or m.state != "heard":
        return out
    near = NEAR_WIDE_HZ if m.target.fm else NEAR_NARROW_HZ
    got = keeper.probes.learnt(freq_hz, near)
    heard = ladder.Heard(
        speech=bool(got and got.speech),
        music=bool(got and got.music),
        sounds_like=ladder.sounds_like(got.languages) if got is not None else None,
    )
    out.update(
        speech=heard.speech,
        music=heard.music,
        sounds_like=heard.sounds_like if heard.speech else None,
        telling=m.telling,
        words=ladder.sound_words(heard) or NEITHER,
        offer=ladder.offer(heard, kept=keeper.kept_at(freq_hz, near)),
    )
    return out
