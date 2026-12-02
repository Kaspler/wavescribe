# SPDX-License-Identifier: Apache-2.0
"""The policies in effect are clamped to what the person confirmed even at the moment a change
is put in effect (radio/confirmations.py ``put_in_effect``): one step makes the confirmations,
the chosen policies and the clamped ones, then puts them in place together. A reader on another
thread (an export, a prune, a feed request) never sees aircraft and ship radio leaving this Mac
while letting it leave isn't confirmed, nor its words kept longer than its default without
keep_more."""

from __future__ import annotations

import sys
import threading

from wavescribe.radio import bandplan, confirmations

CHOSEN = {"utility": {"export": True, "text_days": 30}}  # more than it may have unconfirmed


def test_the_policies_are_never_in_effect_before_they_are_clamped() -> None:
    seen, stop = [], threading.Event()

    def read() -> None:
        while not stop.is_set():
            p = bandplan.POLICIES["utility"]
            if p.export or p.text_days == 30:
                seen.append(p)

    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # threads change hands often, as on a busy machine
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        for _ in range(300):
            confirmations.put_in_effect({}, {}, None, CHOSEN)
    finally:
        stop.set()
        reader.join(10)
        sys.setswitchinterval(switch)
    assert seen == []
    policy = bandplan.POLICIES["utility"]
    assert (policy.export, policy.text_days) == (False, 3)
    assert confirmations.CHOSEN["utility"].export  # kept, for when it is confirmed

    # Confirmed, in the same step: what they chose is in effect.
    given = {"confirmed": {"utility": {"send_out": {"at": 1.0, "by": "page"}}}}
    confirmations.put_in_effect({}, given, None, CHOSEN)
    policy = bandplan.POLICIES["utility"]
    assert (policy.export, policy.text_days) == (True, 3)
    assert confirmations.confirmed("utility", "send_out")
