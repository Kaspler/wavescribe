# SPDX-License-Identifier: Apache-2.0
"""Every kind of radio by every act a person does with it: hear, add, keep, send. One row each,
from the table the page and the API read (``offers.kind_rules``), with the defaults a new home
has, as ``GET /api/v1/radio/confirmations`` gives it. Hearing, adding and keeping are offered
or say why not, in the API's own words (a fact, the confirmation that opens it, what is kept).
Sending is ``kept.leaves`` alone: the API gives no sentence for it, so its row names the
setting that opens it, checked to be a kind's own (``export``). A change to a rule shows as a
changed row, printed as a table."""

from __future__ import annotations

from typing import Any

from tests.support.app import Running
from tests.support.live import fake_rtl, node  # noqa: F401 (fixtures)
from tests.support.v1 import call, token
from wavescribe.radio import bandplan, offers
from wavescribe.radio.kinds import KIND_NAMES

ACTS = ("hear", "add", "keep", "send")


def cell(kind: str, act: str, rules: dict[str, Any]) -> tuple[bool, str | None]:
    """Whether ``act`` is offered on ``kind`` now, and what is said where it isn't: the fact
    that rules it out, the confirmation that opens it, or the setting that does; where it is
    offered, the note that goes beside it, if any."""
    if act in ("hear", "add"):
        c = rules["offers"][act]
        why = c["fact"] or c["setting"] or (f"after {c['after']}" if c["after"] else None)
        return c["now"], why or c["note"]
    kept = rules["kept"]
    if act == "keep":
        return kept["days"] != "never", kept["line"]
    # Whether its words leave this computer (feed, webhooks, followers): a setting under What's
    # kept, per kind (``[radio.policy.<kind>] export``).
    return kept["leaves"], None if kept["leaves"] else "export, under What's kept"


def rows(rules: dict[str, dict[str, Any]]) -> list[str]:
    out = []
    for kind in rules:
        for act in ACTS:
            now, why = cell(kind, act, rules[kind])
            said = "offered" if now else "not now"
            out.append(f"{kind:9} {act:4} {said:7}  {why or ''}".rstrip())
    return out


def test_every_kind_and_act_is_offered_or_says_why(node: Running) -> None:  # noqa: F811 (the fixture)
    status, data, _ = call(node, "GET", "/radio/confirmations", token(node, "control"))
    assert status == 200, data
    rules = data["kind_rules"]
    assert list(rules) == [k for k in KIND_NAMES if k in bandplan.POLICIES]
    assert "export" in bandplan.POLICY_KEYS  # sending is a kind's own setting
    table = rows(rules)
    silent = [r for r in table if r.split()[2:4] == ["not", "now"] and len(r.split()) == 4]
    assert silent == []
    assert table == [
        "broadcast hear offered",
        "broadcast add  offered",
        "broadcast keep offered  Words kept · sound kept",
        "broadcast send offered",
        "amateur   hear offered",
        "amateur   add  offered",
        "amateur   keep offered  Words kept 7 days",
        "amateur   send not now  export, under What's kept",
        "utility   hear not now  after listen",
        "utility   add  not now  after listen",
        "utility   keep offered  Words kept 3 days",
        "utility   send not now  export, under What's kept",
        f"digital   hear offered  {offers.DIGITAL_NOTE}",
        f"digital   add  not now  {offers.DIGITAL_FACT}",
        "digital   keep offered  Frequency and time of each find kept",
        "digital   send not now  export, under What's kept",
        "private   hear not now  after listen",
        "private   add  not now  after listen",
        "private   keep not now  Shown live · nothing kept",
        "private   send not now  export, under What's kept",
    ]
