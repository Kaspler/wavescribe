# SPDX-License-Identifier: Apache-2.0
"""``/api/v1``: the terms of use (``wavescribe.terms``): reading them, and accepting them.

Until they are accepted, what would receive, download, process or send answers 409 with code
``terms`` (``table.terms_refused``), naming these two routes. Accepting is the person's own
decision: an admin token's explicit call, never a side effect of another, kept with ``via:
"api"`` and the token's id, and named in the audit line (``act=terms``). An agent that accepts
does so with its person's authority."""

from __future__ import annotations

from typing import Any

from wavescribe.invocation import typed
from wavescribe.web.v1.table import PAGE, Call, Refused, arr, b, i, nullable, obj, route, s

VIEW = obj(
    ["available", "accepted", "changed", "required", "gates"],
    available=b("false: this install has no terms to show (install it again)"),
    version=s("the version line's (`Version 1 · …`)"),
    sha256=s("of the text as shown: what accepting names"),
    title=s(),
    markdown=s("the text"),
    sections=arr(obj()),
    heading=s(),
    summary=arr(s(), description="the three lines shown above the text"),
    question=s(),
    what_changed=nullable(arr(s())),
    accepted=b("the text here now is accepted"),
    changed=b(
        "an older text was accepted, not this one; stations that are already running keep running"
    ),
    accepted_at=nullable(i("when, in seconds since 1970")),
    via=nullable(s("where it was accepted: page, cli, env or api")),
    accepted_previous=nullable(obj(["version", "at"], version=s(), at=i())),
    gates=arr(s(), description="what waits: receiver, station, listen, download, assistant, send"),
)
# A field called `required` can't be a keyword of obj(), whose first argument has that name.
VIEW["properties"]["required"] = b("whether anything waits for them")
EXAMPLE = {
    "available": True,
    "version": "1",
    "sha256": "9f2c…",
    "title": "Terms of use",
    "heading": "Before you start",
    "accepted": False,
    "changed": False,
    "accepted_at": None,
    "via": None,
    "accepted_previous": None,
    "required": True,
    "gates": ["assistant", "download", "listen", "receiver", "send", "station"],
}


@route(
    "GET",
    "/terms",
    name="get_terms",
    scope="read",
    tag="terms",
    summary="The terms of use: their text, version and sha256, and whether they are accepted",
    response=VIEW,
    example=EXAMPLE,
)
def _read(call: Call) -> Any:
    from wavescribe import terms

    return terms.view(call.app.settings)


@route(
    "POST",
    "/terms/accept",
    name="accept_terms",
    scope="admin",
    tag="terms",
    summary="Accept the terms of use, the person's own decision: the version and sha256 of "
    "the text they were shown",
    body=obj(
        ["version", "sha256"],
        additional=False,
        version=s(minLength=1, maxLength=40),
        sha256=s(pattern="^[0-9a-fA-F]{64}$"),
        via=s(
            "how the person accepted, said only with this machine's control key and no token, "
            "as the `terms` command sends them: `cli` (at the Terminal) or `env` "
            "(WAVESCRIBE_ACCEPT_TERMS=1)",
            enum=["cli", "env"],
        ),
    ),
    response=VIEW,
    example={**EXAMPLE, "accepted": True, "accepted_at": 1764400000, "via": "api"},
    refusals=("terms_changed", "no_terms", "scope"),
)
def _accept(call: Call) -> Any:
    """Refused (409 ``terms_changed``, with the ``version`` and ``sha256`` here now) unless it
    names the text on this machine now, so nobody accepts a text they weren't shown. The
    stations held for the terms at the start then start. Kept with who accepted: the page on
    this machine (``via`` page: it never sends the control key), the person at the Terminal
    (``via`` cli or env, said by `wavescribe terms`, which sends this machine's control key and
    no token), another program that sends the key and no token (``via`` api, with no token
    id), or a program with a token (``via`` api, with the token's id). `via` from any other
    request is refused (403 ``scope``)."""
    assert call.token is not None
    body = call.body or {}
    if "via" in body and not call.person:
        raise Refused(
            403,
            "scope",
            "how the terms were accepted is said only with this machine's control key and no "
            f"token, as `{typed('terms accept')}` sends them when run on the Wavescribe machine "
            "with the home Wavescribe runs with (its folder, or its --home)",
        )
    call.acts.append("terms")
    if call.person:  # a program on this machine with its key: the page never sends it
        return call.app.accept_terms(body["version"], body["sha256"], via=body.get("via") or "api")
    if call.token.get("grant") == PAGE["grant"]:
        return call.app.accept_terms(body["version"], body["sha256"], via="page")
    return call.app.accept_terms(body["version"], body["sha256"], via="api", token=call.token["id"])
