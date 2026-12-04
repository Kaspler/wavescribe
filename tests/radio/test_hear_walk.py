# SPDX-License-Identifier: Apache-2.0
"""A walk over every kind of radio as a person meets it on Radio, on the stand-in rtl_sdr: for
each kind the page's table (``kind_rules``) offers Hear it, or says the one thing it waits for
(its kind's tick, asked once, in its own words); pressed, it plays, and where something is on
the air what comes out isn't silence. Digital radio plays too, as noise, with its note beside
the button: nothing is withheld silently."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.air import WHERE, air, loud  # noqa: F401 (air: a fixture)
from tests.support.ear import URL, listen, play, sound
from tests.support.radio import B, radio_app, sky, stations  # noqa: F401 (sky: a fixture)
from wavescribe.radio import offers


@pytest.mark.usefixtures("air")
def test_every_kind_offers_hear_it_or_says_what_it_waits_for(tmp_path: Path) -> None:
    r = radio_app(tmp_path, stations(devices=(B,)), [])
    try:
        rules = r.call("GET", "/api/state")[1]["kind_rules"]
        assert set(WHERE) == set(rules)  # every kind the table carries
        heard = {}
        for kind, mhz in WHERE.items():
            hear = rules[kind]["offers"]["hear"]
            assert hear["fact"] is None, kind  # never ruled out
            if not hear["now"]:  # its tick, asked once in its own words, then it plays
                assert hear["after"] == "listen", kind
                status, got = r.call("POST", URL, {"mhz": mhz})
                assert (status != 200, got["code"], got["privacy"]) == (True, "acknowledge", kind)
                assert got["error"], kind
                assert r.call("POST", f"/api/v1/radio/confirmations/{kind}/listen", {})[0] == 200
            got = play(r, mhz=mhz)
            assert (got["privacy"], got["stopped"]) == (kind, None), got
            heard[kind] = loud(sound(listen(r), 1.0))  # as the page's player gets it
        assert rules["digital"]["offers"]["hear"]["note"] == offers.DIGITAL_NOTE
        # Something is on the air at each of them, a digital block's noise too: none came out
        # as silence.
        assert all(v > 0.01 for v in heard.values()), heard
    finally:
        r.close()
