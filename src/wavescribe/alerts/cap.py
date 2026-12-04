# SPDX-License-Identifier: Apache-2.0
"""Alerts as CAP 1.2 (OASIS Common Alerting Protocol) documents.

CAP is the standard emergency-alert format, so any CAP consumer (an alert hub,
a dashboard, a mesh gateway) can take Wavescribe's alerts. One ``<info>`` block carries the
source-language text; each checked translation gets its own ``<info>`` in its language, marked as
machine translation.

Honesty about what we know: a keyword heard on the radio says nothing about how sure or how
urgent the underlying event is, so certainty and urgency are always "Unknown". The CAP severity
maps from the rule's configured severity. A station alert (a station gone silent, an RDS traffic
announcement) was seen on the station's status rather than heard, and its note says so.

Every alert goes out with scope Restricted and a ``<restriction>`` saying it was made by machine
and isn't an official warning, so a consumer never passes it on as a public warning. Its status
is Actual (a real alert, not a drill); an output's Test button sends Test.
"""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from typing import Any

NS = "urn:oasis:names:tc:emergency:cap:1.2"
SEVERITY = {"critical": "Extreme", "high": "Severe", "medium": "Moderate", "low": "Minor"}
CATEGORY = {"silence": "Infra", "traffic": "Transport"}  # station alerts; words are "Other"
TEST_RESTRICTION = "A test of a Wavescribe output, for its receiver only: disregard."
RESTRICTION = (
    "Made by machine from radio speech recognition, for the system it was sent to. "
    "Not an official warning."
)
# A station alert was seen on the station's status, not in what was said.
STATION_RESTRICTION = (
    "Made by machine from a radio station's status, for the system it was sent to. "
    "Not an official warning."
)
NOT_OFFICIAL = "Not an official warning."


def _seconds(epoch: float) -> int:
    """Whole seconds; 0 (the epoch, as in events.iso) for a time the calendar can't hold: a
    wrong clock, in a database from before times were checked."""
    try:
        dt.datetime.fromtimestamp(int(epoch), dt.UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return 0
    return int(epoch)


def _time(epoch: float) -> str:
    # CAP wants an explicit offset ("+00:00"), never "Z".
    return dt.datetime.fromtimestamp(_seconds(epoch), dt.UTC).isoformat()


def to_cap(
    alert: dict[str, Any],
    *,
    station_names: dict[str, str] | None = None,
    sender: str = "wavescribe@localhost",
) -> str:
    """A CAP 1.2 XML document for one alert (a ``Store.alert()`` payload)."""
    names = station_names or {}
    ids: list[str] = alert["stations"]
    stations = [names.get(s, s) for s in ids]
    checked = alert.get("checked")
    root = ET.Element("alert", xmlns=NS)

    def sub(parent: ET.Element, tag: str, text: str) -> ET.Element:
        el = ET.SubElement(parent, tag)
        el.text = text
        return el

    # Each message about one alert is its own CAP message: the first one (or the stored alert)
    # is an Alert, and one sent again because it rose, goes on being mentioned or is over is an
    # Update of it, with its own identifier, in the same incident.
    incident = f"wavescribe-{alert['id']}-{_seconds(alert['first_at'])}"
    change = alert.get("change")
    update = change in ("escalated", "reminder", "ended")
    sub(
        root,
        "identifier",
        f"{incident}-{change}-{_seconds(alert['last_at'])}" if update else incident,
    )
    sub(root, "sender", sender)
    sub(root, "sent", _time(alert["last_at"]))
    test = alert.get("status") == "test"  # an output's Test button
    sub(root, "status", "Test" if test else "Actual")  # Test: "all recipients disregard"
    sub(root, "msgType", "Update" if update else "Alert")
    kind = alert.get("kind") or "keyword"
    # Restricted, never Public: made by machine, for the system it was sent to; Restricted
    # needs its <restriction>.
    sub(root, "scope", "Restricted")
    if test:  # for nobody but the receiver being tried
        sub(root, "restriction", TEST_RESTRICTION)
    else:
        sub(root, "restriction", STATION_RESTRICTION if kind in CATEGORY else RESTRICTION)
    if kind in CATEGORY:
        note = (
            f"Seen by Wavescribe on the station's status ({kind}), not in what was said. "
            f"{NOT_OFFICIAL}"
        )
    else:
        note = (
            f"Heard on the radio by Wavescribe; {alert['mentions']} mention(s). "
            f"Keyword match on speech recognition output: verify before acting. {NOT_OFFICIAL}"
        )
    sub(root, "note", note)
    sub(root, "incidents", incident)

    def info(lang: str, description: str, machine_translation: str | None) -> None:
        el = ET.SubElement(root, "info")
        sub(el, "language", lang)
        sub(el, "category", CATEGORY.get(kind, "Other"))
        sub(el, "event", alert["rule"])
        sub(el, "urgency", "Unknown")
        sub(el, "severity", SEVERITY.get(alert["severity"], "Unknown"))
        sub(el, "certainty", "Unknown")
        sub(el, "effective", _time(alert["first_at"]))
        sub(el, "senderName", f"Wavescribe (machine transcription): {', '.join(stations)}")
        sub(el, "headline", f"{alert['rule']}: {', '.join(stations)}"[:160])
        sub(el, "description", description)
        for name, value in (
            ("terms", ", ".join(alert["terms"])),
            ("stations", ", ".join(alert["stations"])),
            ("mentions", str(alert["mentions"])),
            # A rule that has the LLM check its matches: whether this one's check answered.
            ("checked", None if checked is None else {True: "true", False: "false"}.get(checked)),
            ("machine_translation", machine_translation),
        ):
            if value:
                p = ET.SubElement(el, "parameter")
                sub(p, "valueName", name)
                sub(p, "value", value)

    info(alert["language"], alert["quote"], None)
    for lang, text in alert.get("summaries", {}).items():
        info(lang, text, alert.get("summaries_model") or "unknown")
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
