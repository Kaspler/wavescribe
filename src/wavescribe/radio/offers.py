# SPDX-License-Identifier: Apache-2.0
"""What may be done with each kind of radio now, as the page and the API offer it
(``kind_rules``), so the page holds no set of kinds of its own.

Wavescribe forbids nothing a person can confirm. Every act on every kind is open, or open once
the person has confirmed that kind's act (radio/confirmations.py: ``listen``, ``keep_more``,
``send_out``), with the kind's warning beside the tick (radio/kinds.py ``warning``); defaults
stay cautious and nothing is confirmed for them. What a fact rules out stays ruled out and is
said as one: digital radio has no decoder here, so it gives no words, and nothing of it is
added, watched or kept, though a digital signal is a find like any other. Any frequency a
receiver reaches can be heard by hand, digital radio too: it sounds like noise, and the note
beside Hear it says so.

Per kind:
- ``offers``: ``add`` (add a frequency as a station), ``hear`` (Hear it, the hand tuner),
  ``scan`` (a sweep or a look around: where signals are, never what they carry), ``watch`` (a
  band watch), ``ear`` (offered as the nearest station, and listened to for a moment to say
  how it sounds), ``caught`` (Read's *Caught on the air*). Each ``{now, after, fact, setting,
  note}``:
  ``now``, whether it may be done now; ``after``, the act that gives it (None: open to everyone,
  or confirmed already); ``fact``, why it can't be, whatever is confirmed (None: it can);
  ``setting``, when one of the person's settings closes it now (private radio's Caught on the
  air once keeping more is confirmed but its words are kept no days), the sentence that says so
  and where to change it (None otherwise); ``note``, a sentence that goes beside the act where
  it is offered (digital radio's ``hear``: ``DIGITAL_NOTE``), or None.
- ``marks_quiet``: whether its marks show only as seen on the dial now, never as active, until
  listening to it is confirmed (``QUIET_UNTIL_CONFIRMED``; radio/marking.py reads the same).
- ``kept``: ``line``, what is kept now in a few words (Events, a kept station, the ear);
  ``found_line``, a sentence on how long the frequency and time of its finds are kept (None
  for digital radio, whose ``line`` says it);
  ``days``, how long its words are kept (0: not at all; None: as long as the store keeps
  text; for digital radio, which gives no words, the frequency and time of each find),
  ``sound``, and ``leaves`` (whether it may leave this Mac now).
- ``fact``: the kind's fact line, or None."""

from __future__ import annotations

from typing import Any

from wavescribe.radio import bandplan, confirmations

DIGITAL_FACT = "Wavescribe doesn't decode digital radio: it shows that a signal is there."
DIGITAL_NOTE = "Digital radio: it will sound like noise; Wavescribe has no decoder for it."
WIDE_NOTE = "A wide signal that isn't FM radio: you'll hear what an FM or AM radio makes of it."
NOTHING_TO_KEEP = (
    f"{DIGITAL_FACT} It gives no words or sound to keep: only the frequency and "
    "time of each find, for as many days as you set."
)
OFFERS = ("add", "hear", "scan", "watch", "ear", "caught")
# Only "seen" on the dial until listening to them is confirmed: a kind people use to talk to
# people they know stays quiet there until then. The default, not a ban.
QUIET_UNTIL_CONFIRMED = ("private",)
WORDS_NOT_KEPT = "Its words aren't kept now: set how long under What's kept."


def _offer(
    now: bool,
    after: str | None = None,
    fact: str | None = None,
    setting: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    return {"now": now, "after": after, "fact": fact, "setting": setting, "note": note}


def _listening(kind: str, act: str) -> dict[str, Any]:
    """Listening to a kind by ``act``: open, or after its ``listen``. Digital radio is heard
    only by hand (``hear``), with its note: adding, watching and the ear's moment listen for
    words, which it never gives."""
    if kind == "digital":
        if act == "hear":
            return _offer(True, note=DIGITAL_NOTE)
        return _offer(False, fact=DIGITAL_FACT)
    if confirmations.asks(kind, "listen"):
        return _offer(confirmations.confirmed(kind, "listen"), "listen")
    return _offer(True)


def _caught(kind: str) -> dict[str, Any]:
    """Read's Caught on the air: what a watch caught there whose words are kept
    (``bandplan.caught_classes``); private radio's once its words are kept, after keep_more.
    Kept more but for no days: closed by that setting, which ``setting`` says, not waiting for
    a tick."""
    if kind == "digital":
        return _offer(False, fact=DIGITAL_FACT)
    now = kind in bandplan.caught_classes()
    if kind in bandplan.OPEN_CLASSES:
        return _offer(now)
    if not now and confirmations.confirmed(kind, "keep_more"):
        return _offer(False, setting=WORDS_NOT_KEPT)
    return _offer(now, "keep_more")


def hear_note(kind: str | None, *, wide: bool, fm: bool) -> str | None:
    """The note beside a find's Hear it (its ``hear_note``): a wide signal that isn't FM radio
    (``fm``: heard as wide FM, in a broadcast FM band) is heard in narrow FM or AM, which make
    what they can of it. None for a narrow one, FM radio, and digital radio, whose kind's own
    note says it (``DIGITAL_NOTE``, on its ``hear``): one sentence, one home."""
    return WIDE_NOTE if wide and not fm and kind != "digital" else None


def marks_quiet(kind: str) -> bool:
    """Whether ``kind``'s marks show only as seen on the dial now: quiet until listening to it
    is confirmed."""
    return kind in QUIET_UNTIL_CONFIRMED and not _listening(kind, "hear")["now"]


def kept_line(kind: str) -> str:
    """What is kept of ``kind`` now, in a few words, from the policy in effect."""
    policy = bandplan.POLICIES.get(kind, bandplan.POLICIES["private"])
    days = policy.text_days
    if kind == "digital":  # no words: the frequency and time of each find
        if days == 0:
            return "Nothing kept"
        what = "Frequency and time of each find kept"
        return what if days is None else f"{what} {days:g} day{'' if days == 1 else 's'}"
    if days == 0:
        words = "Shown live · nothing kept"
    elif days is None:
        words = "Words kept"
    else:
        words = f"Words kept {days:g} day{'' if days == 1 else 's'}"
    return words + (" · sound kept" if policy.audio else "")


def offer(kind: str, act: str) -> dict[str, Any]:
    """One cell of ``kind_rules``: whether ``act`` (one of ``OFFERS``) may be done on ``kind``
    now, what opens it and the fact that rules it out. A kind no band plan has counts as
    private, as for the policy."""
    kind = kind if kind in bandplan.POLICIES else "private"
    if act == "scan":
        return _offer(True)
    if act == "caught":
        return _caught(kind)
    if act not in OFFERS:
        raise ValueError(f"{act!r} isn't one of {OFFERS}")
    return _listening(kind, act)


def found_line(kind: str) -> str | None:
    """How long the frequency and time of ``kind``'s finds are kept (the marks, the radio's
    history, the heard list: ``bandplan.where_days``), in a sentence; None for digital radio,
    whose ``kept_line`` says it all."""
    if kind == "digital":
        return None
    days = bandplan.where_days(kind)
    what = "The frequency and time of each find"
    if days == 0:
        return f"{what} are shown until Wavescribe stops, and not kept."
    if days is None:
        return f"{what} are kept as long as its words."
    return f"{what} are kept {days:g} day{'' if days == 1 else 's'}, as its words are."


def kind_rules() -> dict[str, dict[str, Any]]:
    """``kind_rules`` as the page and the API read it, in the order kinds are listed."""
    from wavescribe.radio.kinds import KIND_NAMES

    out: dict[str, dict[str, Any]] = {}
    for kind in KIND_NAMES:
        policy = bandplan.POLICIES.get(kind)
        if policy is None:
            continue
        out[kind] = {
            "offers": {act: offer(kind, act) for act in OFFERS},
            "kept": {
                "line": kept_line(kind),
                "found_line": found_line(kind),
                "days": bandplan.days_out(policy.text_days),
                "sound": policy.audio,
                "leaves": policy.export,
            },
            "fact": DIGITAL_FACT if kind == "digital" else None,
            "marks_quiet": marks_quiet(kind),
        }
    return out
