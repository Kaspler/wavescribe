# SPDX-License-Identifier: Apache-2.0
"""What a digest keeps of the model's reply: its points with the excerpts each cites
(``parse_points``), or the notes a choice names (``parse_choice``); of those, only the points
that share a word with the lines they cite and whose names and numbers those lines say
(``sourced``), two that cite the same lines as one (``merged``), and a few from each station in
turn (``pick``, ``in_turn``), each cut at a sentence's end (``within``)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from wavescribe.digest.selection import Line
from wavescribe.events import local_time
from wavescribe.rules.text import _WORD, NO_SPACES, fold

POINT_CHARS = 300  # what is kept of a point: a reply in prose is cut at a sentence's end
# The lines a point keeps of those it cites: what the prompt asks for, and a check a reader
# makes. A point is one sentence; three moments back it, and five points then list fifteen.
CITED = 3
GROUND_LETTERS = 4  # a point's words that tie it to its lines: this long at least (sourced)
STEM_CHARS = 6  # words compared by their start: "outage" is "outages", "inunda" "inundação"
# Of the words within sentences, the share written with a capital above which a language
# writes its nouns with one, so that a capital doesn't make a name (stated): about a tenth in
# English, Portuguese or Spanish transcripts, names and all; over a quarter in German.
NOUN_CAPS = 0.2

_POINT = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+(.*\S)\s*$")  # "- ", also "* ", "1. "
_CITATION = re.compile(r"\[\s*(\d+(?:\s*[-\u2013,;]\s*\d+)*)\s*\]")
_NONE = re.compile(r"^\W*NONE\W*:")
_SENTENCE_END = re.compile(r"[.!?\u2026\u3002\uff01\uff1f](?=\s|$)")
_GROUP = re.compile(r"\d+(?:\s*\+\s*\d+)*")  # "3+9" in "3+9, 7, 1"
# A number as written: digits, with a mark between groups ("2,300", "2.9", "12 500").
_NUMBER = re.compile(r"\d+(?:[.,\u00a0\u202f ]\d+)*")
_MARK = re.compile(r"[.,\u00a0\u202f ]")
_DIGITS = re.compile(r"\d+")
_AROUND = " \t\n\"'()[]{}\u00ab\u00bb\u00bf\u00a1\u2018\u2019\u201c\u201d\u201e\u2039\u203a"
_STARTS = ".!?:\u2026\u3002\uff01\uff1f"  # what ends a sentence, so that a capital follows


@dataclass(frozen=True)
class Point:
    text: str
    ids: tuple[int, ...]  # the utterances it rests on, oldest first


@dataclass(frozen=True)
class Parsed:
    """A reply to an excerpts prompt."""

    points: list[tuple[str, list[int]]]  # each with the numbers it cites
    uncited: int  # points dropped for citing nothing they were given
    none: bool  # it said nothing of substance was said, and gave no point


def in_turn(points: Sequence[Point], station: Callable[[Point], Hashable]) -> list[Point]:
    """The points a station (or whatever ``station`` tells them apart by) at a time, one each
    in turn, in the order the stations first come, each station's in the order given."""
    queues: dict[Hashable, list[Point]] = {}
    for p in points:
        queues.setdefault(station(p), []).append(p)
    out: list[Point] = []
    while len(out) < len(points):
        out += [queue.pop(0) for queue in queues.values() if queue]
    return out


def pick(points: Sequence[Point], count: int, station: Callable[[Point], str]) -> list[Point]:
    """At most ``count`` points, in the order given. When there are more (a small model lists
    every story, a station at a time and in the order it read them, however few it is asked
    for), each station has as many as taking them in turn gives it, so that one station's list
    doesn't crowd out the others, spread over its list: its first, which should be the most
    important, and its last, the latest when the model wrote them in the order it read them.
    Never just the first few, which would be the start of the window."""
    share = Counter(station(p) for p in in_turn(points, station)[:count])
    queues: dict[str, list[Point]] = {}
    for p in points:
        queues.setdefault(station(p), []).append(p)
    chosen = {id(p) for sid, queue in queues.items() for p in evenly_spaced(queue, share[sid])}
    return [p for p in points if id(p) in chosen]


def evenly_spaced(items: Sequence[Point], k: int) -> list[Point]:
    """``k`` of ``items`` at most, evenly spaced from the first to the last."""
    if k >= len(items):
        return list(items)
    if k <= 1:
        return list(items[:k])
    return [items[round(i * (len(items) - 1) / (k - 1))] for i in range(k)]


def parse_choice(reply: str, count: int, limit: int) -> list[list[int]]:
    """The notes chosen in a reply like "3+9, 7, 1", as groups of numbers among the ``count``
    given ("3+9" is a story told in note 3 and again in note 9), each note once, ``limit``
    groups at most; empty when the reply chose none."""
    for line in reply.replace("[", "").replace("]", "").splitlines():
        groups: list[list[int]] = []
        used: set[int] = set()
        for match in _GROUP.findall(line):
            group = [n for n in map(int, re.findall(r"\d+", match)) if 1 <= n <= count]
            group = [n for n in dict.fromkeys(group) if n not in used]
            if group:
                groups.append(group)
                used.update(group)
        if groups:
            return groups[:limit]
    return []


def parse_points(reply: str, count: int) -> Parsed:
    """The points of a reply, each with every number it cites among the ``count`` it was given,
    in the order given, a range ("[1-23]") read whole. A point that cites nothing it was given
    is dropped and counted: every point shown rests on a moment that can be checked. Numbers
    apart from a point, on a line of their own or after a label ("Sources: [1, 2]"), are no
    source of anything: they would credit the points above with moments that may not back
    them. When the model wrote prose, a point keeps its sentences up to ``POINT_CHARS``. The
    model's "NONE:" line counts only as saying that nothing stood out; its words are never
    kept. Which of the numbers a point keeps, and whether it is kept at all, is ``sourced``'s
    to say."""
    found: list[tuple[str, list[int]]] = []
    uncited, none = 0, False
    for line in reply.splitlines():
        m = _POINT.match(line)
        body = m.group(1) if m else line.strip()
        if _NONE.match(body):
            none = True
            continue
        cited = [n for group in _CITATION.findall(body) for n in _numbers(group, count)]
        cited = [n for n in dict.fromkeys(cited) if 1 <= n <= count]
        bare = _CITATION.sub("", body)
        # "said so: [3]" and "said so — [3]" lose what stood before the numbers too.
        text = re.sub(r"\s+([.,;:])", r"\1", bare).strip().rstrip(":;,-\u2013\u2014 ")
        label = bare.strip().rstrip(",;. ")
        if not text or (label.endswith(":") and len(label.split()) <= 3):
            continue
        if not cited:
            uncited += m is not None  # a line of prose without numbers is no point
            continue
        found.append((within(text, POINT_CHARS), cited))
    return Parsed(found, uncited, none and not found)


def _numbers(group: str, count: int) -> list[int]:
    """The numbers a citation gives: "1, 4", or a range, "1-3", up to ``count`` (the excerpts
    given); a range backwards gives none."""
    out: list[int] = []
    for part in re.split(r"\s*[,;]\s*", group.strip()):
        ends = [int(n) for n in re.split(r"\s*[-\u2013]\s*", part)]
        if len(ends) == 1:
            out.append(ends[0])
        elif len(ends) == 2 and ends[0] <= ends[1]:
            out += range(ends[0], min(ends[1], count) + 1)
    return out


def sourced(
    points: Iterable[tuple[str, Sequence[int]]],
    lines: Sequence[Line],
    *,
    names: Mapping[str, str] | None = None,
    why: Counter[str] | None = None,
) -> tuple[list[Point], int]:
    """The points of a reply that its excerpts (``lines``, numbered from 1) can back, each on
    at most ``CITED`` of those it cites, and how many were dropped for sharing no word with
    them, or for stating a name or a number none of those it keeps says.

    The checks are cheap and know no language. First, a point must share a word (``words``)
    with one of the lines it cites, in what the model read or in any other text of the line
    (the words as said, a translation). It catches a point that cites another story than its
    own, or lines a number or two off; a little word shared by chance (that, with, para) lets
    one through. Words common to many lines aren't left out: in "now", that is what the station
    is on about. It is made only when one of those lines has text in the reader's language,
    which the point is written in: a point written from another language may share no word
    with it.

    Then every name and every number the point states (``stated``) must be in one of the lines
    it keeps, in any of its texts, by the same rule as a word (a name) or by value (a number,
    "2,9" being 2.9): that is where a small model goes wrong while sharing words with its
    lines, adding a name from another story or from what it knows, or a figure no one said.
    The station's name and the time each line was shown with count as said: the model was
    given them (``names``: station id -> name as shown). Names are checked only when one of
    the lines has text in the reader's language, as a place's name may change with the
    language; numbers always. It can't tell a detail taken from another story told in the same
    line, a relation turned round, or a number written in words.

    When a point cites more lines than it keeps, those that say what it states go first, as
    few as say it all; then those that share a word with it, spread evenly over the order it
    cited them in; the others, spread too, make up the rest.

    ``why``, when given, counts the points dropped by what they lacked: ``no_word``,
    ``no_name`` (a name, whatever else) or ``no_number``."""
    points = list(points)
    why = Counter() if why is None else why
    # Whether a capital makes a name in the language the points are written in.
    nouns = _capitalises_nouns([ln.text for ln in lines if ln.readers] + [t for t, _ in points])
    known: dict[int, tuple[frozenset[str], frozenset[float]]] = {}

    def said_in(line: Line) -> tuple[frozenset[str], frozenset[float]]:
        if line.id not in known:
            known[line.id] = _said_in(line, (names or {}).get(line.station, line.station))
        return known[line.id]

    out, unsourced = [], 0
    for text, numbers in points:
        cited = [lines[n - 1] for n in numbers]
        said = words(text)
        backing = [line for line in cited if _shares(said, _heard(line))]
        readers = any(line.readers for line in cited)
        if not backing and readers:
            unsourced += 1
            why["no_word"] += 1
            continue
        claims = stated(text, names=readers, nouns=nouns)
        if len(cited) > CITED:
            cited = _kept(cited, backing, claims, said_in)
        unsaid = [c for c in claims if not any(_found(c, said_in(line)) for line in cited)]
        if unsaid:
            unsourced += 1
            why["no_name" if any(isinstance(c, str) for c in unsaid) else "no_number"] += 1
            continue
        out.append(Point(text, tuple(line.id for line in sorted(cited, key=lambda x: x.t))))
    return out, unsourced


def _kept(
    cited: Sequence[Line],
    backing: Sequence[Line],
    claims: Sequence[str | frozenset[float]],
    said_in: Callable[[Line], tuple[frozenset[str], frozenset[float]]],
) -> list[Line]:
    """``CITED`` of the lines a point cites: first, one by one, the line that says most of
    what the point states and no line kept says yet; then those that share a word with it,
    then the rest, each spread evenly over the order cited."""
    kept: list[Line] = []
    left = list(claims)
    while left and len(kept) < CITED:
        scored = [(sum(_found(c, said_in(ln)) for c in left), ln) for ln in cited if ln not in kept]
        count, best = max(scored, key=lambda s: s[0])  # the first cited of those saying most
        if not count:
            break
        kept.append(best)
        left = [c for c in left if not _found(c, said_in(best))]
    kept += _evenly([ln for ln in backing if ln not in kept], CITED - len(kept))
    kept += _evenly([ln for ln in cited if ln not in kept and ln not in backing], CITED - len(kept))
    return kept


def stated(text: str, *, names: bool = True, nouns: bool = False) -> list[str | frozenset[float]]:
    """What a point (``text``) states that the lines it keeps must say too: its names, folded
    and cut as ``words`` cuts a word, and its numbers, each as the set of values it may have.

    A name is a word written with a capital within a sentence, not as its first word ("the
    mayor of Velmora"), or with a capital after its first letter wherever it is (EU, McAdam);
    each word of a run of them ("Ana Velmora") is a name of its own. With ``nouns`` (a language
    that writes its nouns with a capital, so that a capital doesn't make a name), only the
    latter; in a point written mostly in capitals, none. A number is any written in digits:
    "2,300" is 2300 or 2.3, as languages write it one way or the other (``_values``); "three"
    isn't one."""
    out: list[str | frozenset[float]] = []
    cased = [(w, first) for w, first in _in_sentences(text) if len(w) > 1 and w[0].isalpha()]
    if names and 2 * sum(w.isupper() for w, _ in cased) <= len(cased):
        for word, first in cased:
            inner = any(c.isupper() for c in word[1:])  # EU, McAdam
            if inner or (not nouns and not first and word[0].isupper()):
                out.append(_stem(fold(word)))
    out += [values for token in _NUMBER.findall(text) for values in _values(token)]
    return list(dict.fromkeys(out))


def _in_sentences(text: str) -> Iterator[tuple[str, bool]]:
    """Each word of ``text`` with whether it is the first of a sentence: the first of the text,
    or after a full stop, a question or exclamation mark or a colon, with any quotes and
    brackets around."""
    end = None
    for m in _WORD.finditer(text):
        gap = "" if end is None else text[end : m.start()].strip(_AROUND)
        yield m.group(), end is None or (bool(gap) and gap[-1] in _STARTS)
        end = m.end()


def _capitalises_nouns(texts: Iterable[str]) -> bool:
    """Whether ``texts`` are in a language that writes its nouns with a capital, as German does:
    more than ``NOUN_CAPS`` of their words within sentences start with one. Told from the text,
    as no code here knows a language by its name."""
    capital = within = 0
    for text in texts:
        for word, first in _in_sentences(text):
            if first or not (word[0].isupper() or word[0].islower()):  # digits, uncased scripts
                continue
            within += 1
            capital += word[0].isupper()
    return capital > NOUN_CAPS * within


def _values(token: str) -> list[frozenset[float]]:
    """The numbers written as ``token`` (digits and the marks between them), each as the
    values it may have, read with "." or "," as the decimal mark and the other, or a space,
    between thousands: "2,300" is 2300 or 2.3, "2.9" and "2,9" are 2.9, "12 500" is 12500.
    Digits that make no one number either way ("1.5.2025", "2026 300") are numbers of their
    own."""
    groups, marks = _MARK.split(token), _MARK.findall(token)
    if not marks:
        return [frozenset({float(token)})]
    found = set()
    for decimal in ".,":
        whole, fraction = (groups[:-1], groups[-1]) if marks[-1] == decimal else (groups, "0")
        if decimal in marks[: len(whole) - 1]:
            continue
        if len(whole) > 1 and (len(whole[0]) > 3 or any(len(g) != 3 for g in whole[1:])):
            continue
        found.add(float(f"{''.join(whole)}.{fraction}"))
    return [frozenset(found)] if found else [frozenset({float(g)}) for g in groups]


def _said_in(line: Line, station: str) -> tuple[frozenset[str], frozenset[float]]:
    """What a point's names and numbers are looked for in: the words of every text of ``line``
    (folded and cut, of any length) and of its station's name and the time it was shown with,
    and their numbers, each with every value it may have and each run of digits alone."""
    texts = (line.text, *line.also, station, local_time(line.t, "%a %H:%M"))
    said = frozenset(_stem(w) for t in texts for w in _WORD.findall(fold(t)))
    numbers = {v for t in texts for n in _NUMBER.findall(t) for vs in _values(n) for v in vs}
    numbers.update(float(d) for t in texts for d in _DIGITS.findall(t))
    return said, frozenset(numbers)


def _found(claim: str | frozenset[float], said: tuple[frozenset[str], frozenset[float]]) -> bool:
    """Whether a line says ``claim``, a name (one word of it the start of the other, as
    ``_shares`` has it) or a number (any of its values)."""
    words_, numbers = said
    if isinstance(claim, frozenset):
        return bool(claim & numbers)
    if claim in words_:
        return True
    return (
        claim.isalpha()
        and len(claim) >= GROUND_LETTERS
        and any(
            w.startswith(claim) or claim.startswith(w)
            for w in words_
            if w.isalpha() and len(w) >= GROUND_LETTERS
        )
    )


def _stem(word: str) -> str:
    """A folded word as ``words`` compares it: its first ``STEM_CHARS`` letters when it is all
    letters and ``GROUND_LETTERS`` long or more, else whole."""
    return word[:STEM_CHARS] if word.isalpha() and len(word) >= GROUND_LETTERS else word


def merged(points: Iterable[Point]) -> list[Point]:
    """``points`` with each set of sources once: a point citing the same moments as one before
    it is that point again, or rests on moments that tell another story."""
    seen: set[tuple[int, ...]] = set()
    out = []
    for p in points:
        if p.ids not in seen:
            seen.add(p.ids)
            out.append(p)
    return out


def words(text: str) -> frozenset[str]:
    """The words of ``text`` that can tie a point to what it cites, in any language: folded
    (case and accents) and cut to their first ``STEM_CHARS`` letters, those of
    ``GROUND_LETTERS`` letters or more (shorter ones are mostly little words: the, und, les,
    que), and numbers of two digits or more. In scripts written without spaces between words,
    every two characters."""
    out: set[str] = set()
    for w in _WORD.findall(fold(text)):
        if NO_SPACES.search(w):
            out.update(w[i : i + 2] for i in range(len(w) - 1))
        elif any(c.isdigit() for c in w):
            if len(w) >= 2:
                out.add(w)
        elif len(w) >= GROUND_LETTERS:
            out.add(w[:STEM_CHARS])
    return frozenset(out)


def _shares(said: frozenset[str], heard: frozenset[str]) -> bool:
    """Whether a point's words meet a line's: the same, or one the start of the other
    ("game", "games"), which spares listing each language's endings."""
    if said & heard:
        return True
    letters = [w for w in heard if w.isalpha() and len(w) >= GROUND_LETTERS]
    return any(
        v.startswith(w) or w.startswith(v)
        for w in said
        if w.isalpha() and len(w) >= GROUND_LETTERS
        for v in letters
    )


def _heard(line: Line) -> frozenset[str]:
    """The words of every text of ``line``."""
    return frozenset().union(*map(words, (line.text, *line.also)))


def _evenly(items: Sequence[Line], k: int) -> list[Line]:
    """``k`` of ``items`` at most, one from the middle of each equal stretch of them."""
    if len(items) <= k:
        return list(items)
    return [items[int((i + 0.5) * len(items) / k)] for i in range(k)]


def within(text: str, limit: int) -> str:
    """``text`` up to the last sentence end within ``limit`` characters; cut at a word, with an
    ellipsis, when there is none."""
    if len(text) <= limit:
        return text
    ends = [m.end() for m in _SENTENCE_END.finditer(text, 0, limit)]
    if ends:
        return text[: ends[-1]]
    return text[: limit - 1].rsplit(" ", 1)[0] + "\u2026"
