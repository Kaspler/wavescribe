# SPDX-License-Identifier: Apache-2.0
"""One name for each kind of radio (privacy class, radio/bandplan.py), everywhere: the page, the
first run, the confirmations and their sentences all read this table, and the page names no
kind itself (``kind_names`` in ``/api/state`` and in the confirmations).

Each kind has:
- ``label``: the short title for rows, cards and lists;
- ``name``: the kind as it stands inside a sentence. The confirmations' sentences
  (radio/confirmations.py ``says``) and the terms of use are made with these, so they don't
  change lightly;
- ``words``: one line saying what it is;
- ``warning``: what may be forbidden where the person lives, and what to check: shown beside
  each confirmation of the kind, before its tick, and in the first run (docs/RADIO.md, The law
  where you are). Wavescribe forbids nothing a confirmation can give (radio/offers.py).

In the order the page lists them: the kinds open to everyone first, private radio last. The
groups a look around offers (bands.toml: "Radio stations", "Aircraft", "Ships"…) are places to
look, not kinds, and keep their own names."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass


@dataclass(frozen=True)
class KindName:
    label: str
    name: str
    words: str
    warning: str


KIND_NAMES: dict[str, KindName] = {
    "broadcast": KindName("Broadcast radio", "broadcast radio",
                          "FM and medium-wave stations, made for everyone to hear.",
                          "In many countries broadcast radio is meant for the public: listening "
                          "is free, and recordings are for personal use (broadcasts are "
                          "copyrighted)."),
    "amateur": KindName("Radio amateurs", "radio amateurs",
                        "Licensed radio amateurs talking to each other.",
                        "In many countries amateur radio is open to listeners."),
    "utility": KindName("Aircraft and ship radio", "aircraft and ship radio",
                        "Pilots and air traffic control, ships and harbours.",
                        "In many countries it may be received, but what is said may not be "
                        "recorded, used, or passed on to anyone else."),
    "digital": KindName("Digital radio", "digital radio",
                        "Digital broadcasts, digital TV, mobile networks and other digital "
                        "signals. Wavescribe doesn't decode them: it shows that a signal is "
                        "there.",
                        "Wavescribe doesn't decode digital radio: it shows that a signal is "
                        "there. In some countries even passing on that a transmission was there "
                        "is restricted: check yours."),
    "private": KindName("Private radio",
                        "walkie-talkies, business radio and unlisted frequencies",
                        "Walkie-talkies, business radio, CB and anything no band plan lists: "
                        "people talking to people they know.",
                        "Fine for your own radios. Listening to, keeping or passing on other "
                        "people's conversations is against the law in many countries: check "
                        "yours."),
}  # fmt: skip


def name(kind: str) -> str:
    """``kind`` as it stands inside a sentence; an id the table doesn't hold, as it is. Some
    names are plural ("radio amateurs") and one is a list, so a sentence takes one in a place
    where any of them reads: "listening to {name}", "on {name}", "for {name}"."""
    k = KIND_NAMES.get(kind)
    return k.name if k is not None else kind


def label(kind: str) -> str:
    """``kind``'s short title (a heading, a tag); an id the table doesn't hold, as it is."""
    k = KIND_NAMES.get(kind)
    return k.label if k is not None else kind


def view() -> dict[str, dict[str, str]]:
    """``kind_names`` as the page reads it: kind -> ``label``, ``name``, ``words``,
    ``warning``, in order."""
    return {kind: dataclasses.asdict(n) for kind, n in KIND_NAMES.items()}
