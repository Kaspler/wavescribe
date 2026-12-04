# SPDX-License-Identifier: Apache-2.0
"""The guides' tables that copy what the program holds, written from it, as
scripts/commands_doc.py writes COMMANDS.md's option tables:

- ``kinds``: each kind of radio and what Wavescribe does with it by default (radio/kinds.py,
  radio/bandplan.py's policies, radio/confirmations.py, the store's limits as ``serve`` takes
  them);
- ``regions``: the band plans' regions (radio/bandplan.py);
- ``antennas``: the kinds of antenna and the bands each suits (radio/antennas.toml);
- ``achievements``: the firsts Wavescribe notes (radio/achievements.toml).

A table's place is a section of a guide (by its heading) and the table in it whose header starts
with the table's own first cell. A place that still holds a table written by hand (its header
starts with ``was``) is replaced on the first run that writes, and until then ``--check`` lists
it without failing; once written, a table that differs from the program fails ``--check``. The
prose around the tables is left as written.

    uv run python scripts/radio_tables.py               # writes the tables
    uv run python scripts/radio_tables.py --check       # exit code 1 when a written one differs
    uv run python scripts/radio_tables.py --show kinds  # prints one table
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DOCS = Path(__file__).resolve().parent.parent / "docs"
HEADING = re.compile(r"^(#{2,6}) (.+?)\s*$")
DASH = "\u2013"  # an en dash, as the guides write a range


@dataclass(frozen=True)
class Place:
    doc: str  # in docs/
    heading: str  # the section's heading as written
    was: str | None = None  # the first header cell of the table written by hand, if any


def span(days: float) -> str:
    return {7: "a week", 365: "a year"}.get(int(days), f"{days:g} days") if days else "nothing"


def ranges(rs: Iterable[tuple[float, float]]) -> str:
    return ", ".join(f"{lo:g}{DASH}{hi:g}" for lo, hi in rs)


def table(head: list[str], rows: Iterable[list[str]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def serve_defaults() -> dict[str, Any]:
    """``wavescribe serve``'s defaults: how long the store keeps text and speech audio."""
    from wavescribe.cli import build_parser

    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return {a.dest: a.default for a in action.choices["serve"]._actions}
    raise LookupError("serve")


def kinds() -> str:
    from wavescribe.radio.bandplan import DEFAULT_POLICIES
    from wavescribe.radio.confirmations import LISTEN, NOT_PUBLIC
    from wavescribe.radio.kinds import KIND_NAMES

    store = serve_defaults()
    text = span(float(store["text_days"]))
    audio = f"{span(float(store['audio_days']))}, at most {store['audio_max_gb']:g} GB"
    rows = []
    for key, names in KIND_NAMES.items():
        policy = DEFAULT_POLICIES[key]
        kept = text if policy.text_days is None else span(policy.text_days)
        if key == "digital":
            kept = f"no words; where and when it was found: {kept}"
        elif not policy.text_days and policy.text_days is not None:
            kept = "nothing: shown live only"
        alerts = (
            "yes, with the words"
            if policy.export
            else "no, until you confirm"
            if key in NOT_PUBLIC
            else "yes, without the words"
        )
        rows.append(
            [
                f"{names.label} (`{key}`)",
                "yes, once" if key in LISTEN else "no",
                kept,
                audio if policy.audio else "no",
                "yes" if policy.export else "no",
                alerts,
            ]
        )
    head = ["Kind", "Asks before you listen", "Text kept", "Speech audio kept"]
    return table([*head, "Text leaves this machine", "Alerts leave this machine"], rows)


def regions() -> str:
    from wavescribe.radio.bandplan import REGION_NAMES, REGIONS

    rows = ([f"`{r}`", REGION_NAMES[r][0].upper() + REGION_NAMES[r][1:]] for r in REGIONS)
    return table(["Region (`region`)", "Where"], rows)


def antennas() -> str:
    from wavescribe.radio.antennas import LPDA_ABOVE, groups
    from wavescribe.radio.antennas import kinds as antenna_kinds
    from wavescribe.radio.reach import QUARTER_WAVE

    grouped = groups()
    by_length: list[tuple[str, str]] = []
    rows = []
    for kind in antenna_kinds().values():
        name = kind.name
        if kind.group:
            name = f"{grouped[kind.group].name}: {name[0].lower()}{name[1:]}"
        if kind.element:
            by_length.append((name if not by_length else name[0].lower() + name[1:], kind.key))
            continue
        name += {"maybe": ", may be filtered", "yes": ", filtered"}.get(kind.filtered, "")
        if kind.deaf_why:
            suits, near = kind.deaf_why, ""
        elif kind.labelled:
            suits, near = (
                "the range printed on it (`range_mhz`)",
                f"up to {LPDA_ABOVE:g} times its top",
            )
        else:
            suits, near = ranges(kind.tuned), ranges(kind.near)
            if kind.loss_db:
                suits += f", about {kind.loss_db:g} dB below a full-size antenna"
        rows.append([name, f"`{kind.key}`", suits, near])
    if by_length:
        names = ", ".join(n for n, _ in by_length)
        keys = ", ".join(f"`{k}`" for _, k in by_length)
        length = f"around {QUARTER_WAVE} / its length in cm, and near three times that"
        rows.insert(0, [names, keys, length, "between and beyond, by its length"])
    return table(["Antenna", "`kind`", "Suits, in MHz", "Near, in MHz"], rows)


def achievements() -> str:
    from wavescribe.radio.achievements import definitions

    return table(["Achievement", "What it takes"], ([a.title, a.takes] for a in definitions()))


TABLES: dict[str, Callable[[], str]] = {
    "kinds": kinds,
    "regions": regions,
    "antennas": antennas,
    "achievements": achievements,
}
# Where each is written. Empty until a guide takes it in: the first run that writes then puts it
# in place of the table written by hand (``was``).
PLACES: dict[str, list[Place]] = {name: [] for name in TABLES}


def first_cell(line: str) -> str:
    return line.strip().strip("|").split("|")[0].strip()


def section(lines: list[str], heading: str) -> tuple[int, int] | None:
    """The lines under ``heading`` up to the next heading of its level or above."""
    for i, line in enumerate(lines):
        m = HEADING.match(line)
        if m and m[2] == heading:
            level = len(m[1])
            for j in range(i + 1, len(lines)):
                n = HEADING.match(lines[j])
                if n and len(n[1]) <= level:
                    return i + 1, j
            return i + 1, len(lines)
    return None


def put(text: str, place: Place, new: str) -> tuple[str, str]:
    """``text`` with the table at ``place`` written, and what was found there: "written" (a
    table of this shape), "by hand" (``was``) or "missing"."""
    lines = text.split("\n")
    where = section(lines, place.heading)
    if where is None:
        return text, "missing"
    own = first_cell(new.split("\n")[0])
    for i in range(*where):
        if not lines[i].startswith("|"):
            continue
        cell = first_cell(lines[i])
        if cell == own or (place.was is not None and cell == place.was):
            end = i
            while end < len(lines) and lines[end].startswith("|"):
                end += 1
            lines[i:end] = new.rstrip("\n").split("\n")
            return "\n".join(lines), "written" if cell == own else "by hand"
    return text, "missing"


def main(argv: list[str] | None = None, docs: Path = DOCS) -> int:
    ap = argparse.ArgumentParser(description="Writes the guides' tables from the program.")
    ap.add_argument("--check", action="store_true", help="only say whether they differ")
    ap.add_argument("--show", choices=sorted(TABLES), help="print one table")
    args = ap.parse_args(argv)
    if args.show:
        print(TABLES[args.show](), end="")
        return 0
    failed = 0
    for name, places in PLACES.items():
        if not places:
            continue
        new = TABLES[name]()
        for place in places:
            path = docs / place.doc
            text = path.read_text(encoding="utf-8")
            done, found = put(text, place, new)
            where = f"{place.doc}, {place.heading}: the {name} table"
            if found == "missing":
                print(f"{where} isn't there", file=sys.stderr)
                failed = 1
            elif args.check and found == "by hand":
                print(f"{where} is still written by hand; run scripts/radio_tables.py")
            elif args.check and done != text:
                print(f"{where} differs; run scripts/radio_tables.py", file=sys.stderr)
                failed = 1
            elif not args.check and done != text:
                path.write_text(done, encoding="utf-8")
    return failed


if __name__ == "__main__":
    sys.exit(main())
