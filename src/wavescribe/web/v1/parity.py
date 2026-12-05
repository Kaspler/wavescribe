# SPDX-License-Identifier: Apache-2.0
"""The page's addresses outside ``/api/v1``: its own (``OWN``), which draw, update and play the
page itself, and those it or the Mac app still read outside the API until later work moves them
(``LATER``), each with its reason (docs/API.md, "What the page uses that isn't the API"). The
page, its tests and the Mac app name no other address outside /api/v1, and none of these is
listed for nothing (tests/web/test_route_literals.py).
"""

from __future__ import annotations

# The page's own addresses beside the API: what draws, updates and plays the page itself, each
# with why it isn't an /api/v1 route. ``{}`` is one part of a path; one that ends in ``/`` is
# everything under it.
OWN: dict[str, str] = {
    "GET /api/state": "the page's whole picture in one read, as it draws it",
    "GET /api/events": "the page's live updates, as server-sent events",
    "POST /feed/v1/ticket": "a short-lived ticket for what the browser opens itself (the "
    "events, a sound), which can't carry a token's header",
    "GET /audio/{}": "live sound for the page's player: a station's, the ear's, a trial's",
    "GET /api/segments/{}/audio.pcm": "a line's sound, replayed in the page",
    "GET /api/guides": "the guides shipped with the program, as the page's help lists them",
    "GET /api/guides/": "one guide, its images and its videos, shown in the page's help",
    "GET /api/sounds/": "an alert sound, previewed where it is chosen",
}
# Read outside /api/v1 by the page or the Mac app until later work moves them (docs/API.md). The
# API already does each one: the reason names its route.
LATER: dict[str, str] = {
    "GET /api/history": "a station's lines around a time, read by the page; "
    "GET /api/v1/utterances does it with at",
    "GET /api/alerts/{}": "one alert, for the page's #/alert/<id>; GET /api/v1/alerts/{id} does it",
    "GET /api/catches": "what band watches caught, as Find lists it; "
    "GET /api/v1/radio/catches does it",
    "GET /api/hello": "the Mac app: whether the server is up, and how things stand; "
    "GET /api/v1/hello does it",
    "POST /api/notify/": "the Mac app: a notification shown, or why it failed; "
    "POST /api/v1/notify/{id}/{answer} does it",
}
