# SPDX-License-Identifier: Apache-2.0
"""What the page can do that ``/api/v1`` can do too: every ``/api/manage`` route is either
covered by a v1 route (its ``covers``) or listed here with the reason it isn't. A test holds
this (tests/test_api_v1.py), so a route added for the page without a v1 counterpart, or a
listing here that no longer matches a route, fails until one or the other is said.

``PAGE``: serves only the page's own screens. ``MISSING``: no v1 route does it yet; the API
can't do it, which docs/API.md says by listing what it can.
"""

from __future__ import annotations

import re

PAGE = "page"
MISSING = "missing"

EXEMPT: dict[str, tuple[str, str]] = {
    # The page's own screens.
    "GET /radio/achievements": (PAGE, "the page's milestones in finding stations"),
}


def manage_key(method: str, pattern: str) -> str:
    """A page route as this file names it: ``POST /stations/{id}/{action}`` for the pattern
    ``^/api/manage/stations/(?P<id>…)/(?P<action>start|stop)$``; an optional last part is
    named as if given."""
    path = pattern.removeprefix("^/api/manage").removesuffix("$")
    path = re.sub(r"\(\?:(/\(\?P<\w+>[^)]*\))\)\?", r"\1", path)
    return f"{method} {re.sub(r'\(\?P<(\w+)>[^)]*\)', r'{\1}', path)}"


def manage_routes() -> list[str]:
    from wavescribe.web import api

    return [manage_key(m, p.pattern) for m, p, _fn in api.ROUTES]


def problems() -> list[str]:
    """What is wrong with the parity: a page route neither covered nor listed, one both, a
    listing or a ``covers`` that names no page route."""
    from wavescribe.web.v1 import ROUTES

    page = set(manage_routes())
    covered = {key: r.key for r in ROUTES for key in r.covers}
    out = [f"{k}: no /api/v1 route covers it and it isn't listed in parity.EXEMPT"
           for k in sorted(page - set(covered) - set(EXEMPT))]  # fmt: skip
    out += [f"{k}: covered by {covered[k]} and listed in parity.EXEMPT"
            for k in sorted(set(covered) & set(EXEMPT))]  # fmt: skip
    out += [f"{k}: listed in parity.EXEMPT, but the page has no such route"
            for k in sorted(set(EXEMPT) - page)]  # fmt: skip
    out += [f"{k}: {covered[k]} covers it, but the page has no such route"
            for k in sorted(set(covered) - page)]  # fmt: skip
    return out
