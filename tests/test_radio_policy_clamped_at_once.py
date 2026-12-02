# SPDX-License-Identifier: Apache-2.0
"""The policies in effect are clamped to what the person confirmed even at the moment a change
is put in effect (radio/confirmations.py ``put_in_effect``): one step makes the confirmations,
the chosen policies and the clamped ones, then puts them in place together. A reader on another
thread (an export, a prune, a feed request) never sees aircraft and ship radio leaving this Mac
while letting it leave isn't confirmed, nor its words kept longer than its default without
keep_more."""

from __future__ import annotations

import pytest

from wavescribe.radio import bandplan, confirmations

CHOSEN = {"utility": {"export": True, "text_days": 30}}  # more than it may have unconfirmed


def test_the_policies_are_never_in_effect_before_they_are_clamped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bandplan.Policy] = []
    write = bandplan.put_in_effect

    def put_in_effect(table: dict[str, bandplan.Policy]) -> None:
        write(table)  # the only way a table goes in effect: what a reader would see right now
        seen.append(bandplan.POLICIES["utility"])

    monkeypatch.setattr(bandplan, "put_in_effect", put_in_effect)
    confirmations.put_in_effect({}, {}, None, CHOSEN)
    assert [(p.export, p.text_days) for p in seen] == [(False, 3)]
    policy = bandplan.POLICIES["utility"]
    assert (policy.export, policy.text_days) == (False, 3)
    assert confirmations.CHOSEN["utility"].export  # kept, for when it is confirmed

    # Confirmed, in the same step: what they chose is in effect.
    given = {"confirmed": {"utility": {"send_out": {"at": 1.0, "by": "page"}}}}
    confirmations.put_in_effect({}, given, None, CHOSEN)
    policy = bandplan.POLICIES["utility"]
    assert (policy.export, policy.text_days) == (True, 3)
    assert confirmations.confirmed("utility", "send_out")
