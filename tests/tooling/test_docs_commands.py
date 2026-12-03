# SPDX-License-Identifier: Apache-2.0
"""docs/COMMANDS.md names every command and every option the program takes, and none it
doesn't: a command or an option added, renamed or removed without the page fails here."""

import argparse
import importlib.util
import re
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from wavescribe.cli import build_parser

DOC = Path("docs/COMMANDS.md")
HEADING = re.compile(r"^#{2,3} (.+)$", re.MULTILINE)


@cache
def script() -> Any:
    """scripts/commands_doc.py, which writes the reference's option tables."""
    path = Path(__file__).resolve().parents[2] / "scripts" / "commands_doc.py"
    spec = importlib.util.spec_from_file_location("commands_doc", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("commands_doc", module)  # its dataclass looks it up
    spec.loader.exec_module(module)
    return module


# What the script reads the reference by, so the two read it alike.
commands, slug, named = script().commands, script().slug, script().named


def options(parser: argparse.ArgumentParser) -> set[str]:
    """What a command takes with a dash, ``--help`` aside."""
    return {
        o
        for a in parser._actions
        if not isinstance(a, argparse._HelpAction)
        for o in a.option_strings
    }


def sections(text: str) -> dict[str, str]:
    """{anchor: the text under that heading, up to the next one}. What comes before the first
    heading is under ``wavescribe``."""
    marks = list(HEADING.finditer(text))
    out = {"wavescribe": text[: marks[0].start()]}
    for m, nxt in zip(marks, [*marks[1:], None], strict=True):
        out[slug(m[1])] = text[m.end() : nxt.start() if nxt else len(text)]
    return out


def test_the_command_reference_names_every_command_and_every_option() -> None:
    doc = sections(DOC.read_text(encoding="utf-8"))
    missing = []
    every = list(commands(build_parser()))
    # An option every command takes (--home) is told once, before the first command.
    shared = set.intersection(*(options(p) for _, p in every)) & named(doc["wavescribe"])
    for path, parser in every:
        own = doc.get(slug(path))
        if own is None:
            missing.append(f"no section for `{path}`")
            continue
        # A command that takes another's options says so with a link to that section.
        linked = [doc.get(anchor, "") for anchor in re.findall(r"\]\(#([\w-]+)\)", own)]
        told = named(own).union(shared, *map(named, linked))
        missing += [f"`{path}`: {o}" for o in sorted(options(parser) - told)]
    assert not missing, f"{DOC} leaves out: " + "; ".join(missing)


def test_the_command_reference_describes_nothing_the_program_does_not_take() -> None:
    parsers = dict(commands(build_parser()))
    text = DOC.read_text(encoding="utf-8")
    extra = [h for h in HEADING.findall(text) if "wavescribe" in h and h.strip("`") not in parsers]
    for path in parsers:
        # An option in the first cell of a table row is the command's, or one its commands share.
        taken = set().union(*(options(p) for name, p in parsers.items() if name.startswith(path)))
        rows = re.findall(r"^\| (`-[^|]*) \|", sections(text).get(slug(path), ""), re.MULTILINE)
        extra += [f"`{path}`: {o}" for row in rows for o in sorted(named(row) - taken)]
    assert not extra, f"{DOC} describes what isn't there: " + "; ".join(extra)


def test_the_tripwire_reads_headings_options_and_links() -> None:
    doc = sections(
        "intro `wavescribe --version`\n## `wavescribe a b`\nsee [x](#shared-ones)\n"
        "| `-v`, `--verbose` | x |\n| `--tag TAG …` | x |\n## Shared ones\n`--all`\n"
    )
    assert set(doc) == {"wavescribe", "wavescribe-a-b", "shared-ones"}
    assert named(doc["wavescribe"]) == {"--version"}
    assert named(doc["wavescribe-a-b"]) == {"-v", "--verbose", "--tag"}


def test_the_option_tables_say_what_help_says() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert script().render(text, build_parser()) == text, (
        f"{DOC}'s option tables differ from --help: run `uv run python scripts/commands_doc.py`"
    )


def test_the_tables_are_written_from_help_and_the_prose_stays() -> None:
    top = argparse.ArgumentParser(prog="wavescribe")
    top.add_argument("--home", help="the home")
    sub = top.add_subparsers(dest="command")
    a = sub.add_parser("a")
    a.add_argument("--home", help="the home")
    a.add_argument("thing", help="what to do it to")
    a.add_argument("--limit", metavar="N", help="at most this many | none (docs/X.md#there)")
    a.add_argument("--said", help="told in the prose")
    a.add_argument("--new", action="store_true", help="joins the table")
    a.add_argument("--tag", nargs="+", metavar="TAG", help="these tags")
    a.add_argument("--hidden", help=argparse.SUPPRESS)
    b = sub.add_parser("b")
    b.add_argument("--home", help="the home")
    b.add_argument("--quiet", "-q", action="store_true", help="say less")
    doc = (
        "Every command takes `--home DIR`.\n\n"
        "## `wavescribe a`\n\nIt takes `--said`, and `--hidden`.\n\n"
        "| Option | What it does |\n|---|---|\n| `THING` | stays as written |\n"
        "| `--tag T` | old words |\n| `--gone` | no longer taken |\n| `--limit N` | old |\n\n"
        "After the table.\n\n## `wavescribe b`\n\nNo table yet.\n"
    )
    out = script().render(doc, top)
    assert out == (
        "Every command takes `--home DIR`.\n\n"
        "## `wavescribe a`\n\nIt takes `--said`, and `--hidden`.\n\n"
        "| Option | What it does |\n|---|---|\n| `THING` | stays as written |\n"
        "| `--limit N` | at most this many \\| none ([X.md](X.md#there)) |\n"
        "| `--new` | joins the table |\n| `--tag TAG …` | these tags |\n\n"
        "After the table.\n\n## `wavescribe b`\n\nNo table yet.\n\n"
        "| Option | What it does |\n|---|---|\n| `--quiet`, `-q` | say less |\n\n"
    )
    assert script().render(out, top) == out  # written once, it stays


def test_a_table_of_options_commands_share_needs_them_to_agree() -> None:
    top = argparse.ArgumentParser(prog="wavescribe")
    sub = top.add_subparsers(dest="command")
    group = sub.add_parser("g").add_subparsers(dest="g")
    for name, words in (("x", "the stations file"), ("y", "the stations file")):
        group.add_parser(name).add_argument("--config", metavar="FILE", help=words)
    doc = (
        "## `wavescribe g`\n\n| Option | What it does |\n|---|---|\n| `--config FILE` | old |\n\n"
        "## `wavescribe g x`\n\nTakes `--config`.\n\n## `wavescribe g y`\n\nTakes `--config`.\n"
    )
    assert "| `--config FILE` | the stations file |" in script().render(doc, top)
    group.add_parser("z").add_argument("--config", metavar="FILE", help="something else")
    with pytest.raises(ValueError, match="--config"):
        script().render(doc + "\n## `wavescribe g z`\n\nTakes `--config`.\n", top)
