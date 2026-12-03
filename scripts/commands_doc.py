# SPDX-License-Identifier: Apache-2.0
"""docs/COMMANDS.md's option tables, written from the command line, as docs/openapi.json is
from the API: each row is an option as it is typed (``--limit N``) and its ``--help`` text, with
``docs/NAME.md`` turned into a link. The prose around the tables is left as written.

A table keeps the options it lists, in the order the command takes them. An option the command
no longer takes leaves its table; one its section tells nowhere, neither in its prose, nor in a
section it links to, nor before the first command (``--home``), joins the section's last table,
or a new one at the section's end. An option hidden from ``--help`` gets no row. Rows that
aren't options (a command's arguments, a source's parameters) stay as written. A command's table
may list options its commands share (``radio``'s ``--config``): written from them, so they must
say the same.

    uv run python scripts/commands_doc.py          # writes the tables
    uv run python scripts/commands_doc.py --check  # exit code 1 when they differ from the program
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "COMMANDS.md"
HEADING = re.compile(r"^#{2,3} (.+)$", re.MULTILINE)
HEAD = "| Option | What it does |\n|---|---|\n"
ROW = re.compile(r"^\| (`-[^|]*?`) \| .* \|$")
CELLS = re.compile(r"^\|.*\|$")
DOCS_LINK = re.compile(r"\bdocs/([A-Z][A-Z_]*\.md)(#[\w-]+)?")


def commands(
    parser: argparse.ArgumentParser, path: str = "wavescribe"
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    """Every command with its parser: ``wavescribe``, ``wavescribe radio``, ``… radio scan``."""
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield from commands(sub, f"{path} {name}")


def slug(heading: str) -> str:
    """A heading's anchor, as the Markdown renderer makes it."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def named(text: str) -> set[str]:
    """The options a text names in `code`: ``--tag TAG …`` names ``--tag``."""
    spans = re.findall(r"`([^`\n]+)`", text)
    return {w.rstrip(",.;:") for span in spans for w in span.split() if w.startswith("-")}


def shown(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    """The options a command's ``--help`` lists, ``--help`` aside, in its order."""
    return [
        a
        for a in parser._actions
        if a.option_strings
        and not isinstance(a, argparse._HelpAction)
        and a.help is not argparse.SUPPRESS
    ]


def typed(parser: argparse.ArgumentParser, action: argparse.Action) -> str:
    """How the option is typed: ``-v``, ``--verbose``; ``--limit N``; ``--tag TAG …``."""
    if action.nargs == 0:
        return ", ".join(f"`{o}`" for o in action.option_strings)
    formatter = parser._get_formatter()
    metavar = formatter._get_default_metavar_for_optional(action)
    if action.nargs in ("+", "*"):
        name = formatter._metavar_formatter(action, metavar)(1)[0]
        args = f"{name} …"
    else:
        args = formatter._format_args(action, metavar)
    return ", ".join(f"`{o} {args}`" for o in action.option_strings)


def said(parser: argparse.ArgumentParser, action: argparse.Action) -> str:
    """Its ``--help`` text as a table cell: a docs/ file is a link, a pipe is escaped."""
    text = parser._get_formatter()._expand_help(action)

    def link(m: re.Match[str]) -> str:
        return f"[{m[1]}]({m[1]}{m[2] or ''})"

    return DOCS_LINK.sub(link, text).replace("|", "\\|")


Row = tuple[str, set[str] | None]  # the line, and the options it names (None: no option row)


@dataclass
class Table:
    start: int  # the header's first character
    end: int  # after the last row's newline
    rows: list[Row]


def tables(section: str, offset: int) -> list[Table]:
    out = []
    for m in re.finditer(re.escape(HEAD), section):
        end = m.end()
        rows: list[Row] = []
        for line in section[end:].splitlines(keepends=True):
            if not CELLS.match(line.rstrip("\n")):
                break
            row = ROW.match(line.rstrip("\n"))
            rows.append((line, named(row[1]) if row else None))
            end += len(line)
        out.append(Table(offset + m.start(), offset + end, rows))
    return out


def line(parser: argparse.ArgumentParser, action: argparse.Action) -> str:
    return f"| {typed(parser, action)} | {said(parser, action)} |\n"


class Section:
    """One command's section: where its options' rows come from."""

    def __init__(self, path: str, parsers: dict[str, argparse.ArgumentParser]) -> None:
        self.path = path
        self.parser = parsers[path]
        self.own = shown(self.parser)
        self.below = [(p, shown(p)) for name, p in parsers.items() if name.startswith(path + " ")]

    def row(self, option: str) -> tuple[str, int] | None:
        """The row of an option the command takes, or that its commands share: they must say
        the same of it."""
        for a in self.own:
            if option in a.option_strings:
                return line(self.parser, a), self.own.index(a)
        rows = {line(p, a) for p, acts in self.below for a in acts if option in a.option_strings}
        if len(rows) > 1:
            raise ValueError(f"`{self.path}`'s commands say different things of {option}")
        return (rows.pop(), len(self.own)) if rows else None


def render(text: str, parser: argparse.ArgumentParser) -> str:
    """``text`` with every command's option tables written from ``parser``."""
    parsers = dict(commands(parser))
    marks = list(HEADING.finditer(text))
    bounds = {
        slug(m[1]): (m.end(), nxt.start() if nxt else len(text))
        for m, nxt in zip(marks, [*marks[1:], None], strict=True)
    }
    intro = text[: marks[0].start()] if marks else text
    every = [{o for a in shown(p) for o in a.option_strings} for p in parsers.values()]
    shared = set.intersection(*every) & named(intro) if every else set()
    edits: list[tuple[int, int, str]] = []
    for m in marks:
        path = m[1].strip("`")
        if path not in parsers:
            continue
        here = Section(path, parsers)
        start, end = bounds[slug(m[1])]
        section = text[start:end]
        found = tables(section, start)
        prose = section
        for t in reversed(found):
            prose = prose[: t.start - start] + prose[t.end - start :]
        told = named(prose) | shared
        for anchor in re.findall(r"\]\(#([\w-]+)\)", prose):
            if anchor in bounds:
                told |= named(text[slice(*bounds[anchor])])
        listed = {o for t in found for _, names in t.rows for o in names or ()}
        homeless = [a for a in here.own if not set(a.option_strings) & (listed | told)]
        for i, t in enumerate(found):
            # Rows that aren't options (arguments, a source's parameters) stay where they are;
            # the options' rows, written afresh, go where the first of them was.
            before = []
            after = []
            options: dict[str, int] = {}
            for at, (text_line, names) in enumerate(t.rows):
                if names is None:
                    (after if options else before).append(text_line)
                    continue
                for o in sorted(names):
                    got = here.row(o)
                    if got and got[0] not in options:
                        options[got[0]] = got[1] * 1000 + at
            if i == len(found) - 1:
                for a in homeless:
                    options.setdefault(line(here.parser, a), here.own.index(a) * 1000)
            rows = before + sorted(options, key=options.__getitem__) + after
            edits.append((t.start, t.end, HEAD + "".join(rows) if rows else ""))
        if homeless and not found:
            body = "".join(line(here.parser, a) for a in homeless)
            gap = "" if section.endswith("\n\n") else "\n"
            edits.append((end, end, f"{gap}{HEAD}{body}\n"))
    for s, e, new in sorted(edits, reverse=True):
        text = text[:s] + new + text[e:]
    return text


def main(argv: list[str] | None = None) -> int:
    from wavescribe.cli import build_parser

    ap = argparse.ArgumentParser(
        description="Writes docs/COMMANDS.md's option tables from the command line."
    )
    ap.add_argument("--check", action="store_true", help="only say whether they differ")
    args = ap.parse_args(argv)
    text = DOC.read_text(encoding="utf-8")
    new = render(text, build_parser())
    if args.check:
        if new != text:
            print(f"{DOC.name}: option tables differ; run scripts/commands_doc.py", file=sys.stderr)
            return 1
        return 0
    DOC.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
