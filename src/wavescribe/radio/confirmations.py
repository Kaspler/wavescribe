# SPDX-License-Identifier: Apache-2.0
"""What the person has confirmed for each kind of radio, and what each confirmation is for.

Some acts on radio that isn't broadcast are against the law in some countries (docs/RADIO.md,
*The law where you are*). Wavescribe asks for each such act only when the person does it, once
per kind of radio, in one sentence (``says``), and never ahead of need:

- ``listen``: before listening to aircraft and ship radio (utility) or to walkie-talkies,
  business radio and unlisted frequencies (private) the first time: hearing it, writing it
  down, adding it as a station, watching its band;
- ``keep_more``: before keeping more of a kind than its default: its words for longer, any of
  its sound;
- ``send_out``: before what is heard on a kind other than broadcast may leave this Mac (the
  feed, webhooks, pushes, mesh, other Wavescribes, programs reading everything kept, the
  assistant's model online: ``Policy.online``). Until then alerts heard on utility, private and
  digital radio stay on this Mac too, without words or with.

A confirmation is kept per kind in ``config/ui.toml`` (``[radio.confirmed.<kind>]``, each act
with when and by whom), or in the stations file (``[radio.confirmed] <kind> = [acts]``). It can
be taken back as easily as it was given. Nothing here looks around: a sweep finds where signals
are, never what they carry, and asks nothing. Nothing ever decodes digital radio.

What is kept and what leaves follows from the policies (``bandplan.POLICIES``) clamped to what
was confirmed (``clamp``), so every part that reads a policy follows without asking here.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from wavescribe.radio import bandplan, kinds
from wavescribe.radio.kinds import KIND_NAMES
from wavescribe.refusal import Refusal

if TYPE_CHECKING:
    from wavescribe.radio.policies import Snapshot

log = logging.getLogger(__name__)

ACTS = ("listen", "keep_more", "send_out")
LISTEN = frozenset({"utility", "private"})  # listening asks first
NOT_PUBLIC = frozenset({"utility", "private", "digital"})  # their alerts stay here unless sent
VERSION = 1  # ``[radio.confirmed] version``: the migration from earlier versions was made

# The kinds as the person knows them, and the one sentence of each confirmation: the only
# wording of it anywhere (the page, the commands, the API's refusals, the assistant).
# Each kind that asks something, as it stands in its sentences (radio/kinds.py, the one table).
NAMES = {k: KIND_NAMES[k].name for k in ("amateur", "utility", "private", "digital")}


# Each sentence opens with why Wavescribe asks: a safeguard where some countries restrict the
# act, not a proof that it is lawful. The person confirms they may do it where they are.
ASKS_BECAUSE = "Some countries restrict this, so Wavescribe asks: "


def says(kind: str, act: str) -> str:
    """The sentence the person confirms, for ``act`` on ``kind``. Listening says what is then
    kept of it by default (its default days, ``bandplan.DEFAULT_POLICIES``), so that one
    sentence covers what happens; keeping more than that is ``keep_more``'s. Nothing records
    the sentence itself: a confirmation is its kind, act, time and who (``record``), so a new
    wording asks nothing again."""
    name = NAMES.get(kind, kind)
    if act == "listen":
        return (
            f"{ASKS_BECAUSE}I confirm I may listen to {name} where I am"
            f"{_kept_after_listening(kind)}, and I take responsibility for it."
        )
    if act == "keep_more":
        return (
            f"{ASKS_BECAUSE}I confirm I may keep more of {name} on this Mac (its words for "
            "longer, its sound), and I take responsibility for it."
        )
    if kind == "digital":  # no words or sound: the frequency and time of each find
        return (
            f"{ASKS_BECAUSE}I confirm I may let the frequencies and times at which "
            f"Wavescribe found {name} leave this Mac, to the people and programs I send "
            "them to, and I take responsibility for it."
        )
    return (
        f"{ASKS_BECAUSE}I confirm I may let what Wavescribe hears on {name} leave this "
        "Mac, to the people and programs I send it to, and I take responsibility for "
        "it."
    )


def _kept_after_listening(kind: str) -> str:
    """What listening to ``kind`` keeps of it by default, as its sentence says it: its
    transcript for its default days; nothing to say where it keeps none."""
    default = bandplan.DEFAULT_POLICIES.get(kind)
    days = default.text_days if default is not None else 0
    return "" if days == 0 else f" and keep its transcript on this Mac for {_days(days)}"


@dataclass(frozen=True)
class Given:
    """One confirmation: when (seconds since 1970; None for the stations file's) and by whom:
    ``page``, ``cli``, ``token <id>``, ``stations file`` or ``earlier version``."""

    at: float | None
    by: str

    def view(self) -> dict[str, Any]:
        return {"at": self.at, "by": self.by}


# In effect: kind -> act -> Given; kind -> the text days kept while the person hasn't answered
# (set by the migration: an upgrade never deletes what was kept); the policies as the person
# set them, before ``clamp``. Each is replaced whole, never changed in place, as the policies
# are (``bandplan.put_in_effect``): what reads one on another thread holds the table before
# or after a change, whole. So they are read as ``confirmations.CONFIRMED`` and so on.
CONFIRMED: dict[str, dict[str, Given]] = {}
HELD: dict[str, float | None] = {}
CHOSEN: dict[str, bandplan.Policy] = {}
# One change at a time: each makes its table from the one it replaces.
_CHANGING = threading.Lock()


def snapshot() -> Snapshot:
    """The policies and confirmations in effect, whole and of one moment: read under the lock
    a change holds, so never a policy from before a change beside a confirmation from after it
    (``Policies.now``, radio/policies.py)."""
    from wavescribe.radio.policies import Snapshot

    with _CHANGING:
        return Snapshot(bandplan.POLICIES, CHOSEN, CONFIRMED, HELD)


def asks(kind: str, act: str) -> bool:
    """Whether ``act`` on ``kind`` asks the person first, wherever they are."""
    if kind == "broadcast" or kind not in bandplan.DEFAULT_POLICIES:
        return False
    if act == "listen":
        return kind in LISTEN
    if act == "keep_more":  # digital radio: nothing of it exists to keep more of (no decoder)
        return kind != "digital"
    return act == "send_out"


def confirmed(kind: str, act: str) -> bool:
    """``Snapshot.confirmed`` (radio/policies.py), by the process's tables."""
    return _now().confirmed(kind, act)


class Unconfirmed(Refusal):
    """An act that waits for its confirmation: code ``unconfirmed`` (or the caller's), with the
    kind, the act, the sentence to confirm (``says``) and the route that confirms it."""

    def __init__(
        self, kind: str, act: str, message: str = "", code: str = "unconfirmed", **extra: Any
    ) -> None:
        super().__init__(
            message or why(kind, act),
            code,
            kind=kind,
            act=act,
            says=says(kind, act),
            confirm=route(kind, act),
            **extra,
        )


def why(kind: str, act: str) -> str:
    name = NAMES.get(kind, kind)
    if act == "listen":
        return f"Listening to {name} waits until you confirm you may listen to it where you are."
    if act == "keep_more":
        return f"Keeping more of {name} waits until you confirm you may keep it."
    return f"Letting {name} leave this Mac waits until you confirm you may pass it on."


def route(kind: str, act: str) -> str:
    return f"POST /api/v1/radio/confirmations/{kind}/{act}"


def program_clause(call: str) -> str:
    """What ends a refusal to listen that the API gives: the call a program confirms it with.
    A command says its own way instead (``agent.home_cli.run``)."""
    return f"; a program confirms it with {call}."


def needs(kind: str, act: str) -> None:
    """``Snapshot.needs`` (radio/policies.py), by the process's tables."""
    _now().needs(kind, act)


def wanted(kind: str, changes: Mapping[str, Any]) -> list[str]:
    """The confirmations a change to what is kept of ``kind`` wants (``bandplan.POLICY_KEYS``):
    ``keep_more`` for its sound, or for its words longer than the default where keeping them
    longer is the restricted act (not amateur radio's); ``send_out`` for letting it leave, to
    the outputs (``export``) or to the assistant's model online (``online``)."""
    default = bandplan.DEFAULT_POLICIES.get(kind)
    if default is None or kind == "broadcast":
        return []
    acts = []
    days = changes.get("text_days")
    # "never" is the shortest and "keep" the longest, as 0 and None are in a policy
    kept_longer = days is not None and longer(bandplan.days_in(days), default.text_days)  # type: ignore[arg-type]
    if asks(kind, "keep_more") and (
        changes.get("audio") is True or (kept_longer and kind != "amateur")
    ):
        acts.append("keep_more")
    if changes.get("export") is True or changes.get("online") is True:
        acts.append("send_out")
    return acts


def _now() -> Any:
    """The snapshot of the process's tables (radio/policies.py)."""
    from wavescribe.radio import policies

    return policies.process()


# -- in effect --------------------------------------------------------------------------------


def put_in_effect(
    file: Mapping[str, Any],
    page: Mapping[str, Any],
    *layers: dict[str, dict[str, object]] | None,
) -> None:
    """What the person confirmed (``file`` and ``page`` as ``load`` reads them) and the
    policies they chose (``layers``, as ``bandplan.apply_policies`` reads them), in effect in
    one step, clamped as ``clamp`` does: the tables are made first, then put in place together,
    so the policies are never in effect before they are clamped, and two changes at once never
    interleave."""
    global CONFIRMED, HELD, CHOSEN
    confirmed, held = _loaded(file, page)
    chosen = bandplan.chosen_policies(*layers)
    clamped = {kind: effective_by(kind, p, confirmed, held) for kind, p in chosen.items()}
    with _CHANGING:
        # The policies first: taken back, a confirmation is stricter at once.
        bandplan.put_in_effect(clamped)
        CONFIRMED, HELD, CHOSEN = confirmed, held, chosen


def load(file: Mapping[str, Any], page: Mapping[str, Any]) -> None:
    """Put the confirmations into effect: the stations file's ``[radio.confirmed]`` (``<kind>
    = [acts]``), then the page's (``[radio.confirmed.<kind>]``, an act each with ``at`` and
    ``by``), and the text held by the migration (``[radio.held]``). An entry that doesn't
    check out is logged and skipped."""
    global CONFIRMED, HELD
    confirmed, held = _loaded(file, page)
    with _CHANGING:
        CONFIRMED, HELD = confirmed, held


def listening(file: Mapping[str, Any], page: Mapping[str, Any]) -> frozenset[str]:
    """The kinds of radio ``file`` and ``page`` (as ``load`` reads them) confirm listening to,
    read from them alone: what is in effect stays as it is."""
    confirmed, _ = _loaded(file, page)
    return frozenset(kind for kind, acts in confirmed.items() if "listen" in acts)


def _loaded(
    file: Mapping[str, Any], page: Mapping[str, Any]
) -> tuple[dict[str, dict[str, Given]], dict[str, float | None]]:
    """``load``'s confirmations and held text, made and not yet in effect."""
    out: dict[str, dict[str, Given]] = {}
    for kind, acts in (file or {}).items():
        if kind == "version":
            continue
        for act in [acts] if isinstance(acts, str) else acts if isinstance(acts, list) else []:
            if _known(kind, act, "the stations file's [radio.confirmed]"):
                out.setdefault(kind, {})[act] = Given(None, "stations file")
    for kind, acts in (page.get("confirmed") or {}).items():
        if not isinstance(acts, Mapping):
            continue  # ``version``
        for act, given in acts.items():
            if not isinstance(given, Mapping):
                continue
            if _known(kind, act, "config/ui.toml [radio.confirmed]"):
                at = given.get("at")
                when = float(at) if isinstance(at, int | float) else None
                out.setdefault(kind, {})[act] = Given(when, str(given.get("by") or "page"))
    held: dict[str, float | None] = {}
    for kind, days in (page.get("held") or {}).items():  # (digital radio's asks nothing now)
        if (
            kind in NOT_PUBLIC
            and asks(kind, "keep_more")
            and (days is None or isinstance(days, int | float) or days == "keep")
        ):
            held[kind] = None if days in (None, "keep") else float(days)
    return out, held


def _known(kind: str, act: str, where: str) -> bool:
    if asks(kind, act):
        return True
    log.warning("%s: %s for %s asks nothing: skipped", where, act, kind)
    return False


def clamp() -> None:
    """The policies in effect (``bandplan.POLICIES``) as far as the person has confirmed: words
    kept longer than the default and any sound only with ``keep_more`` (or while held), and
    leaving this Mac (to the outputs, or to the assistant's model online) only with
    ``send_out``. What the person chose is kept (``CHOSEN``), so a confirmation given later puts
    it into effect."""
    global CHOSEN
    with _CHANGING:
        CHOSEN = dict(bandplan.POLICIES)
        bandplan.put_in_effect({kind: effective(kind, p) for kind, p in CHOSEN.items()})


def effective(kind: str, chosen: bandplan.Policy) -> bandplan.Policy:
    """``Snapshot.effective`` (radio/policies.py), by the process's tables."""
    return _now().effective(kind, chosen)


def effective_by(
    kind: str,
    chosen: bandplan.Policy,
    given: Mapping[str, Mapping[str, Given]],
    held: Mapping[str, float | None],
) -> bandplan.Policy:
    """``chosen`` as far as the confirmations ``given`` and the text ``held`` allow: words kept
    longer than the default and any sound only with ``keep_more`` (or while held), and leaving
    this Mac (to the outputs, or to the assistant's model online) only with ``send_out``."""

    def confirmed(act: str) -> bool:
        return not asks(kind, act) or act in given.get(kind, {})

    default = bandplan.DEFAULT_POLICIES[kind]
    out = chosen
    if kind == "digital":  # a fact, not a setting: no decoder, so no sound exists to keep
        out = replace(out, audio=False)  # (its days are its finds' frequency and time)
    if not confirmed("keep_more"):
        if chosen.audio and not default.audio:
            out = replace(out, audio=False)
        if kind != "amateur" and kind not in held and longer(chosen.text_days, default.text_days):
            out = replace(out, text_days=default.text_days)
    if not confirmed("send_out"):
        if chosen.export and not default.export:
            out = replace(out, export=False)
        if chosen.online and not default.online:
            out = replace(out, online=False)
    return out


def longer(days: float | None, default: float | None) -> bool:
    """Whether ``days`` keeps text longer than ``default`` (None: as long as the store does)."""
    if default is None:
        return False
    return days is None or days > default


def held(kind: str) -> dict[str, Any]:
    """``Snapshot.held`` (radio/policies.py), by the process's tables."""
    return _now().held(kind)


def held_view(kind: str) -> dict[str, Any]:
    """``Snapshot.held_view`` (radio/policies.py), by the process's tables."""
    return _now().held_view(kind)


def lines() -> list[dict[str, Any]]:
    """``Snapshot.lines`` (radio/policies.py), by the process's tables."""
    return _now().lines()


def waiting_lines(kind: str, h: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the person is told about ``kind``'s choices waiting for a confirmation (``h``, what
    is held of it: ``Snapshot.held``), each with its kind, the act and the line."""
    out: list[dict[str, Any]] = []
    name = NAMES.get(kind, kind)
    if "export" in h:
        out.append(
            {
                "kind": kind,
                "act": "send_out",
                "line": (
                    f"{name[0].upper()}{name[1:]} no longer leaves this Mac until you "
                    "confirm you may pass it on."
                ),
            }
        )
    elif "online" in h:
        out.append(
            {
                "kind": kind,
                "act": "send_out",
                "line": (
                    f"What Wavescribe hears on {name} no longer goes to the assistant's model "
                    "online until you confirm you may pass it on."
                ),
            }
        )
    if "text_days_held" in h:
        default = bandplan.DEFAULT_POLICIES[kind].text_days
        back = "none of it is kept again" if default == 0 else f"it goes back to {_days(default)}"
        out.append(
            {
                "kind": kind,
                "act": "keep_more",
                "back_to_days": bandplan.days_out(default),
                "line": (
                    f"You keep {name} for {_days(h['text_days_held'])}: confirm you may, or {back}."
                ),
            }
        )
    if h.get("audio"):
        out.append(
            {
                "kind": kind,
                "act": "keep_more",
                "line": (f"The sound of {name} isn't kept until you confirm you may keep it."),
            }
        )
    return out


def _days(days: float | None) -> str:
    if days is None:
        return "as long as Wavescribe keeps text"
    if days == 0:
        return "no time at all"
    n = f"{days:g}"
    return f"{n} day" if n == "1" else f"{n} days"


# -- what taking one back does -----------------------------------------------------------------

IN_FILE = "Confirmed in the stations file: take it out of that file to take it back."
LEAVES_ALREADY = "Nothing is removed here, and what has already left can't be called back."


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {many or one + 's'}"


def back(
    kind: str,
    act: str,
    in_file: bool,
    *,
    stations: int = 0,
    watches: int = 0,
    removes: Mapping[str, int] | None = None,
) -> str:
    """What taking back ``act`` on ``kind`` does, in a sentence, from what it would stop or
    remove now: ``stations`` and ``watches`` of that kind (``listen``), and ``removes``
    (``keep_more``: ``Store.taken_back``'s counts). The page shows it beside the given
    confirmation, and the CLI and the API say it as it is taken back. One given in the stations
    file (``in_file``) says where to take it out instead."""
    if in_file:
        return IN_FILE
    if act == "listen":
        return _back_listen(kind, stations, watches)
    if act == "keep_more":
        return _back_keep_more(kind, removes or {})
    if kind == "digital":
        return f"The frequency and time of its finds stop leaving this Mac. {LEAVES_ALREADY}"
    if kind not in NOT_PUBLIC:  # its alerts leave unconfirmed, without words (bandplan.exports)
        return (
            "What is heard on it stops leaving this Mac, and the assistant's model online stops "
            "reading it. Its alerts still leave without the words, as they do by default. "
            f"{LEAVES_ALREADY}"
        )
    return (
        "What is heard on it stops leaving this Mac, its alerts included, and the "
        f"assistant's model online stops reading it. {LEAVES_ALREADY}"
    )


def _back_listen(kind: str, stations: int, watches: int) -> str:
    from wavescribe.radio.offers import QUIET_UNTIL_CONFIRMED

    def its(n: int, one: str, many: str) -> str:
        return "" if n == 0 else one if n == 1 else f"{n} {many}"

    listed = " and ".join(
        x for x in (its(stations, "station", "stations"), its(watches, "watch", "watches")) if x
    )
    out = []
    if listed:
        verb = "stays" if stations + watches == 1 else "stay"
        out.append(f"Its {listed} {verb} listed, switched off.")
    quiet = ", and its marks go quiet on the dial," if kind in QUIET_UNTIL_CONFIRMED else ""
    out.append(f"Hear it and the hand tuner stop playing it{quiet} until you confirm again.")
    out.append("Nothing is removed.")
    return " ".join(out)


def _back_keep_more(kind: str, removes: Mapping[str, int]) -> str:
    default = bandplan.DEFAULT_POLICIES[kind].text_days
    lines, sound = removes.get("lines", 0), removes.get("sound", 0)
    catches, finds, alerts = (removes.get(k, 0) for k in ("catches", "finds", "alerts"))
    older = "" if default == 0 or default is None else f", older than {_days(default)}"
    gone = []
    if lines:
        every = "all " if default == 0 and lines > 1 else ""
        gone.append(
            f"{every}{_n(lines, 'line')} heard on it{older}, with their translations and sound"
        )
    if sound:
        more = "more " if lines else ""
        gone.append(f"the sound kept of {_n(sound, more + 'line')}")
    if catches:
        gone.append(f"{_n(catches, 'transmission')} caught on the air")
    if finds:
        gone.append(f"the frequency and time of {_n(finds, 'find')}")
    if alerts:
        each = "it was" if alerts == 1 else "each was"
        gone.append(f"the words of {_n(alerts, 'alert')} (that {each} raised stays)")
    if not gone:
        return "Removes nothing: none of it is kept beyond the default now."
    if kind == "amateur":  # its keep_more is its sound alone
        instead = (
            "To stop keeping its sound from now on without removing it, turn Audio kept "
            "off under What's kept instead."
        )
    else:
        instead = (
            "To stop keeping more from now on without removing this, change Kept for or "
            "Audio kept under What's kept instead: a shorter time removes only what is "
            "older than it."
        )
    return f"Removes within a minute: {'; '.join(gone)}. {instead}"


def taking_back(
    kind: str,
    act: str,
    *,
    stations: int = 0,
    watches: int = 0,
    removes: Mapping[str, int] | None = None,
) -> str:
    """``Snapshot.taking_back`` (radio/policies.py), by the process's tables."""
    return _now().taking_back(kind, act, stations=stations, watches=watches, removes=removes)


def back_before(kind: str, now: float) -> float:
    """``Snapshot.back_before`` (radio/policies.py), by the process's tables."""
    return _now().back_before(kind, now)


def view() -> dict[str, Any]:
    """``Snapshot.view`` (radio/policies.py), by the process's tables."""
    return _now().view()


def view_of(
    given: Mapping[str, Mapping[str, Given]], waiting: list[dict[str, Any]]
) -> dict[str, Any]:
    """The confirmations ``given`` and the lines ``waiting`` as the page and the API show them:
    per kind, each act that asks, with when and by whom it was given (None: not given), and its
    sentence; every kind's name and warning (``kind_names``, radio/kinds.py), broadcast
    included; and what may be done with each kind now (``kind_rules``, radio/offers.py)."""
    from wavescribe.radio import offers

    out: dict[str, Any] = {}
    for kind in bandplan.PRIVACY:
        acts = {
            a: (g.view() if (g := given.get(kind, {}).get(a)) is not None else None)
            for a in ACTS
            if asks(kind, a)
        }
        if acts:
            out[kind] = {
                "name": NAMES[kind],
                "acts": acts,
                "says": {a: says(kind, a) for a in acts},
            }
    return {
        "kinds": out,
        "waiting": waiting,
        "kind_names": kinds.view(),
        "kind_rules": offers.kind_rules(),
    }


# -- changes ----------------------------------------------------------------------------------


Mutate = Callable[[Callable[[dict[str, Any]], None]], Any]


def _table(d: dict[str, Any]) -> dict[str, Any]:
    return d.setdefault("radio", {}).setdefault("confirmed", {})  # type: ignore[no-any-return]


def record(update: Mutate, kind: str, act: str, by: str) -> bool:
    """Save a confirmation the person gave (``update`` is ``Settings.update``); False when it
    was given already. ``keep_more`` ends what was held for the kind: what they chose holds."""
    global CONFIRMED, HELD
    if kind == "digital" and act == "keep_more":
        from wavescribe.radio.offers import NOTHING_TO_KEEP

        raise Refusal(NOTHING_TO_KEEP, "nothing_to_keep")
    if not asks(kind, act):
        raise Refusal(
            f"{act.replace('_', ' ')} on {NAMES.get(kind, kind)} asks nothing.", "bad_request"
        )
    if act in CONFIRMED.get(kind, {}):
        return False

    def mutate(d: dict[str, Any]) -> None:
        _table(d).setdefault(kind, {})[act] = {"at": round(time.time(), 1), "by": by}
        if act == "keep_more":
            (d["radio"].get("held") or {}).pop(kind, None)

    update(mutate)
    with _CHANGING:
        given = Given(round(time.time(), 1), by)
        CONFIRMED = {**CONFIRMED, kind: {**CONFIRMED.get(kind, {}), act: given}}
        if act == "keep_more":
            HELD = _without(HELD, kind)
    log.info("radio confirmation given: %s %s by %s", kind, act, by)
    return True


def withdraw(update: Mutate, kind: str, act: str, by: str) -> bool:
    """Take a confirmation back; False when it wasn't given. One the stations file gives is
    refused: it is that file's to change."""
    global CONFIRMED
    given = CONFIRMED.get(kind, {}).get(act)
    if given is None:
        return False
    if given.by == "stations file":
        raise Refusal(
            f"{says(kind, act)!r} is confirmed in the stations file: take it out there.", "in_file"
        )

    def mutate(d: dict[str, Any]) -> None:
        acts = _table(d).get(kind) or {}
        acts.pop(act, None)
        if not acts:
            _table(d).pop(kind, None)

    update(mutate)
    with _CHANGING:
        if kind in CONFIRMED:
            CONFIRMED = {**CONFIRMED, kind: _without(CONFIRMED[kind], act)}
    log.info("radio confirmation withdrawn: %s %s by %s", kind, act, by)
    return True


def drop_held(update: Mutate, kind: str | None = None) -> None:
    """The person answered what was held (a change to the kind's policy, or back to the
    defaults): held no more."""
    global HELD
    if not (HELD if kind is None else kind in HELD):
        return

    def mutate(d: dict[str, Any]) -> None:
        h = d.get("radio", {}).get("held") or {}
        if kind is None:
            h.clear()
        else:
            h.pop(kind, None)
        if not h:
            d.get("radio", {}).pop("held", None)

    update(mutate)
    with _CHANGING:
        HELD = {} if kind is None else _without(HELD, kind)


def _without(table: Mapping[str, Any], key: str) -> dict[str, Any]:
    """A copy of ``table`` without ``key``: the table that replaces it."""
    return {k: v for k, v in table.items() if k != key}


# -- from earlier versions --------------------------------------------------------------------


def migrated(d: Mapping[str, Any]) -> bool:
    """Whether ``d`` (config/ui.toml as a dict) was carried over from an earlier version."""
    return ((d.get("radio") or {}).get("confirmed") or {}).get("version") == VERSION


def carried(d: Mapping[str, Any]) -> list[str]:
    """The kinds in ``d`` (config/ui.toml as a dict) whose listening an earlier version's
    confirmations carried over (``migrate``): none in a new home."""
    table = (d.get("radio") or {}).get("confirmed") or {}
    return sorted(
        kind
        for kind, acts in table.items()
        if isinstance(acts, Mapping)
        and isinstance(given := acts.get("listen"), Mapping)
        and given.get("by") == "earlier version"
    )


def migrate(
    d: dict[str, Any],
    base_stations: list[Mapping[str, Any]],
    base_policies: Mapping[str, Any] | None = None,
) -> bool:
    """From an earlier version, once (``[radio.confirmed] version``), in ``d`` (config/ui.toml
    as a dict): a reception confirmation given before, on any station (``acknowledge``) or for
    looking around, becomes ``listen`` for its kind; nothing is assumed for ``keep_more`` or
    ``send_out``. Text kept longer than the default without ``keep_more``, as the stations
    file's ``[radio.policy]`` (``base_policies``) or the page's set it, the page's over the
    file's, is held as it is (``[radio.held]``) until the person answers: an upgrade never
    deletes what was kept. Whether it changed ``d``."""
    radio = d.get("radio") or {}
    if migrated(d):
        return False
    kinds: set[str] = set()
    entries = [*(d.get("station") or []), *(d.get("overrides") or {}).values(), *base_stations]
    for e in entries:
        ack = e.get("acknowledge") if isinstance(e, Mapping) else None
        if isinstance(ack, str):
            kinds.add(ack)
        elif isinstance(ack, list):
            kinds.update(a for a in ack if isinstance(a, str))
    look = radio.get("look_around") or {}
    kinds.update(c for c in look.get("confirmed") or [] if isinstance(c, str))
    now = round(time.time(), 1)
    table = d.setdefault("radio", {}).setdefault("confirmed", {})
    for kind in sorted(kinds & LISTEN):
        table.setdefault(kind, {}).setdefault("listen", {"at": now, "by": "earlier version"})
    look.pop("confirmed", None)
    chosen_days: dict[str, Any] = {}  # the text_days in effect before: the page's over the file's
    for layer in (base_policies or {}, radio.get("policy") or {}):
        for kind, chosen in layer.items():
            if isinstance(chosen, Mapping) and "text_days" in chosen:
                chosen_days[kind] = chosen["text_days"]
    for kind, days in chosen_days.items():
        default = bandplan.DEFAULT_POLICIES.get(kind)
        if (
            default is not None
            and kind in NOT_PUBLIC
            and days is not None
            and "keep_more" not in (table.get(kind) or {})
        ):
            value = bandplan.days_in(days)  # "never" (an earlier 0) is never longer
            if isinstance(value, int | float | type(None)) and longer(value, default.text_days):
                d["radio"].setdefault("held", {})[kind] = "keep" if value is None else value
    table["version"] = VERSION
    return True
