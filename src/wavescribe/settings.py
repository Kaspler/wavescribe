# SPDX-License-Identifier: Apache-2.0
"""Settings the web page changes, kept in their own machine-written file (``config/ui.toml``).

The hand-edited files (``config/stations.toml``, ``config/alerts.toml``) are never rewritten:
the page's changes live here and are laid over them when the app starts and whenever they
change. One file, one writer, atomic replaces. Sections:

    [node]               this machine's name and public URL (for feeds and webhook links)
    [home]               the home's languages: translate_to, or translate = false for the
                         original words only (home_languages)
    [retention]          audio_days (days, or "never": speech audio is not recorded),
                         audio_max_gb, text_days (days, or "keep": no age limit); 0 days is
                         refused, and an earlier version's 0 is written so at start
                         (retention.py)
    [models]             chain order per capability, e.g. asr = ["whisper-…", "parakeet-…"]
    [asr]                recheck = false: no Whisper second opinion on lines heard in another
                         language (asr/recheck.py); left out, it is on
    [overrides.<id>]     per station: name, language, translate_to, alert_languages, priority,
                         asr_model, disabled, device, fm_mhz, stream, stream_hls
    [device_overrides.<id>]  per SDR dongle: center_mhz, gain_db, sample_rate, ppm; while the
                         keeper has it away covering, also covering_from_mhz, covering_for
                         and covering_stations (radio/keeper.py)
    [[station]]          stations added from the page (same keys as stations.toml, plus remote)
    [[device]]           dongles added from the page
    [run]                stations: the ones to start next time
    [alerts]             laid over alerts.toml (alerts.merge_page): delivery, actions and
                         speak per key, sound (the alert sound: valve, wood, system or none),
                         the page's rules, disabled_rules, and [alerts.digest], the digest
                         schedule in place of the file's [digest] (off = true: none)
    [[output]]           webhooks and streams
    [[feed_token]]       access tokens for /feed/v1 from other machines
    [radio]              region (the band plan), and [radio.policy.<class>]: what is kept of
                         radio that isn't broadcast (radio/bandplan.py, docs/RADIO.md);
                         [radio.receiver.<id>] antenna: the antenna that feeds it ("": none);
                         [radio.look_around] groups: where to look around (radio/scope.py);
                         [radio.confirmed.<kind>] listen, keep_more, send_out: each with
                         when and by whom the person confirmed it, and version (the
                         migration was made); [radio.held] <kind>: the text days kept as
                         chosen until the person answers (radio/confirmations.py)
    [[antenna]]          antennas added on the page, or the file's changed (radio/antennas.py)
    [remote_privacy]     per remote station: the privacy class the other machine gave it
    [pushed_by]          per pushed station: the id of the push token that made it
"""

from __future__ import annotations

import copy
import logging
import math
import re
import threading
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from wavescribe import damaged, sound_input
from wavescribe.config import (
    ConfigError,
    SdrDevice,
    Station,
    StationsConfig,
    build_device,
    build_station,
    radio_policy,
)
from wavescribe.files import write_atomic
from wavescribe.home import SETTINGS_PATH
from wavescribe.invocation import typed
from wavescribe.refusal import said

if TYPE_CHECKING:
    from wavescribe.radio.policies import Policies

log = logging.getLogger(__name__)

HEADER = (
    f"# Written by the Wavescribe page ({typed('serve')}). Your hand-edited stations.toml and\n"
    "# alerts.toml are never touched: what you change on the page is kept here and laid over\n"
    "# them. Safe to edit while Wavescribe is stopped; delete it to undo every page change.\n"
)
OVERRIDE_KEYS = {
    "name",
    "language",
    "translate_to",
    "alert_languages",
    "priority",
    "asr_model",
    "disabled",
    "device",
    "fm_mhz",
    "stream",
    "stream_hls",
    "deemphasis_us",
    "mhz",
    "mode",
    "channel_khz",
    "squelch_db",
    "acknowledge",
    "transcribe",
    "translate",
    "mt_model",
    "privacy_floor",
    "languages",  # languages: only with language "auto"
    "pin",
    "accept_invalid_certificate",
    "input",  # a station on a sound input: which, and whether it is the microphone
    "privacy",  # a station on a sound input: the kind of radio it hears (app.update_station)
}
DEVICE_OVERRIDE_KEYS = {"center_mhz", "gain_db", "sample_rate", "ppm", "hf_gain_db"}


class Settings:
    """The page's settings: read once, changed through ``update``, saved atomically."""

    def __init__(
        self,
        path: Path = SETTINGS_PATH,
        *,
        set_aside: bool = False,
        writer: Callable[[Mapping[str, Any]], str] | None = None,
    ) -> None:
        """``set_aside``: serve's. A file that can't be read is moved aside as a dated copy and
        the settings start afresh (damaged.py), which asks again for every confirmation and the
        terms of use; any other reader refuses, saying so. ``writer`` turns the settings into
        the file's text (``dumps`` by default); what it writes is read back before it is
        kept."""
        self.path = path
        self._writer = writer or dumps
        self._lock = threading.RLock()
        self._observers: list[Callable[[dict[str, Any]], None]] = []
        self.data: dict[str, Any] = {}
        self.unsaved = False  # changed with ``save=False`` and not written since
        if path.exists():
            try:
                self.data = tomllib.loads(path.read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
                if not set_aside:
                    line, words = damaged.mistake(e, path)
                    at = f"line {line}: " if line else ""
                    raise ConfigError(
                        f"{path} can't be read ({at}{words}). Starting Wavescribe sets it aside "
                        "as a dated copy and starts with fresh settings."
                    ) from e
                damaged.set_aside(
                    path,
                    e,
                    "Wavescribe started with fresh settings: what was "
                    "set on the page is gone, and every confirmation and the "
                    "terms of use are asked again",
                    name="the settings file",
                    asks_again=("setup", "terms", "confirmations"),
                )

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self.data.get(key, default))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data)

    def observe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._observers.append(callback)

    def update(self, mutate: Callable[[dict[str, Any]], Any], *, save: bool = True) -> Any:
        """Apply ``mutate`` to a copy; if it doesn't raise, save it and tell the observers.
        With ``save=False`` it is in effect at once and written by the next ``save`` or
        update (a receiver going from place to place doesn't rewrite the file at every step)."""
        with self._lock:
            draft = copy.deepcopy(self.data)
            result = mutate(draft)
            _prune(draft)
            if save:
                self._write(draft)
            self.unsaved = not save
            self.data = draft
            data = copy.deepcopy(draft)
        for callback in list(self._observers):
            try:
                callback(data)
            except Exception:
                log.exception("settings observer %r failed", callback)
        return result

    def save(self) -> None:
        """Write what ``update(save=False)`` changed, if anything."""
        with self._lock:
            if self.unsaved:
                self._write(self.data)
                self.unsaved = False

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = HEADER + "\n" + self._writer(data)
        # The app doesn't start with a ui.toml it can't read, so what is about to replace
        # the file is read back first; if that fails, the file stays as it is.
        try:
            same = tomllib.loads(text) == _as_written(data)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{self.path}: not saved, it would not load again ({e})") from e
        if not same:
            raise ConfigError(f"{self.path}: not saved, it would not read back as it was set")
        write_atomic(self.path, text)  # only the user reads it: webhook secrets, feed tokens


def set_aside_receivers(saved: Mapping[str, Any]) -> set[str]:
    """The receivers the person set aside for another program, by id, from the settings'
    ``device_overrides`` (``set_aside = true`` in a receiver's)."""
    return {
        rid
        for rid, over in saved.items()
        if isinstance(over, dict) and over.get("set_aside") is True
    }


def _as_written(value: Any) -> Any:
    """``value`` as it reads back from the file: ``dumps`` leaves out None values, and TOML
    has one kind of array."""
    if isinstance(value, Mapping):
        return {k: _as_written(v) for k, v in value.items() if v is not None}
    if isinstance(value, list | tuple):
        return [_as_written(v) for v in value]
    return value


def _prune(data: dict[str, Any]) -> None:
    """Drop empty tables and lists, so the file stays readable."""
    for key in list(data):
        value = data[key]
        if isinstance(value, dict):
            _prune(value)
        if value in ({}, [], None):
            del data[key]


# -- the stations the app runs: stations.toml with the page's changes laid over it ---------------


def earlier_acknowledgements(base: StationsConfig) -> list[Mapping[str, Any]]:
    """The stations file's own reception confirmations, as the kinds they were given for, in the
    shape an earlier version's page stations had (radio/confirmations.py ``migrate``)."""
    return [{"acknowledge": ack} for ack in base.acknowledged.values()]


def apply_radio_policies(base: StationsConfig, data: Mapping[str, Any], policies: Policies) -> None:
    """Put the user's rules for each class of radio into effect in ``policies``: the stations
    file's [radio.policy], then the page's. A page entry that doesn't check out is logged and
    skipped."""
    from wavescribe.radio import confirmations
    from wavescribe.radio.bandplan import check_policies

    page = (data.get("radio") or {}).get("policy") or {}
    try:
        # 0, as an earlier version wrote "never", means that until serve writes it again
        page = check_policies(page, "config/ui.toml [radio.policy]", zero_is_never=True)
    except ValueError as e:
        log.warning("ignoring the page's radio rules: %s", e)
        page = {}
    radio = data.get("radio") or {}
    if not confirmations.migrated(data):
        # An earlier version's settings that serve hasn't carried over yet (``wavescribe
        # listen`` run first): carried over here, in memory only, so that nothing kept is cut
        # before serve writes the carry-over (App._migrate_confirmations).
        draft = copy.deepcopy(dict(data))
        confirmations.migrate(draft, earlier_acknowledgements(base), base.radio_policies)
        radio = draft.get("radio") or {}
    # In one step, so that no reader sees a policy beyond what the person confirmed.
    policies.put_in_effect(base.radio_confirmed, radio, dict(base.radio_policies), page)


def home_languages(
    home: Mapping[str, Any], defaults: Mapping[str, Any]
) -> tuple[str, tuple[str, ...], str | None]:
    """The home's languages, as ``(state, tags, source)``: what stations that name none are
    translated into, and what summaries and rule reasons are written in. Never guessed: the
    page's choice (``[home]`` in ui.toml: ``translate_to``, or ``translate = false`` for the
    original words only, since an empty list isn't kept there), else the stations file's
    ``[defaults] translate_to`` (an empty one is the original words only), else ``unset``.
    ``state`` is ``unset``, ``none`` or ``set``; ``source`` is ``page``, ``file`` or None."""
    if home.get("translate") is False:
        return "none", (), "page"
    tags = tuple(home.get("translate_to") or ())
    if tags:
        return "set", tags, "page"
    if "translate_to" in defaults:
        tags = tuple(defaults.get("translate_to") or ())
        return ("set" if tags else "none"), tags, "file"
    return "unset", (), None


def effective_config(
    base: StationsConfig,
    data: Mapping[str, Any],
    bound: Mapping[str, str] | None = None,
    lent: Mapping[str, int] | None = None,
) -> tuple[StationsConfig, dict[str, str]]:
    """``base`` plus the page's devices, overrides and added stations. Entries the page broke
    (say, a device that no longer covers a station) are reported, not fatal: the station keeps
    its base definition, or an added one is left out. A station whose frequency the page's
    region moves into a class that needs confirming is reported too, and switched off.
    ``bound`` puts radio stations on the receivers chosen to write them where those hear them
    (station id → receiver id, ``build_station``'s ``prefer``). ``lent``: the receivers lent
    elsewhere now (receiver id → where the loan has it, Hz): stations are placed on them as
    heard from there, where the dongle is, while the devices keep their saved places."""
    from wavescribe.radio import confirmations

    # What these settings confirm for each kind of radio, which their stations are checked
    # against. Nothing is put in effect: a draft tried before it is saved confirms nothing.
    listening = confirmations.listening(base.radio_confirmed, data.get("radio") or {})
    bound = bound or {}
    errors: dict[str, str] = {}
    devices: dict[str, SdrDevice] = {}
    region = (data.get("radio") or {}).get("region") or base.radio_region
    dev_over = data.get("device_overrides", {})
    for d in base.devices:
        devices[d.id] = d
    for raw in data.get("device", []):
        try:
            d = build_device(raw, f"page device {raw.get('id')!r}")
        except ConfigError as e:
            errors[f"device:{raw.get('id')}"] = str(e)
            continue
        if d.id in devices:
            errors[f"device:{d.id}"] = f"device id {d.id!r} already exists"
            continue
        devices[d.id] = d
    for device_id, over in dev_over.items():
        d = devices.get(device_id)
        if d is None:
            continue
        raw = {**device_dict(d), **{k: v for k, v in over.items() if k in DEVICE_OVERRIDE_KEYS}}
        try:
            devices[device_id] = build_device(raw, f"device {device_id!r} (page change)")
        except ConfigError as e:
            errors[f"device:{device_id}"] = str(e)

    # Where the stations are placed: each receiver where its dongle is now (a loan's centre).
    on_loan = lent or {}
    placing = {
        k: replace(d, center_hz=on_loan[k]) if k in on_loan else d for k, d in devices.items()
    }
    overrides = data.get("overrides", {})
    # A station that names no languages of its own translates into the home's, None included,
    # once there is a choice: the page's takes the place of the file's [defaults].
    state, home, _source = home_languages(data.get("home") or {}, base.defaults)
    follows = state != "unset"
    stations: list[Station] = []
    seen: set[str] = set()
    for s in base.stations:
        raw = station_dict(s)
        if s.id in base.acknowledged:  # the file's own word, for the kind it was given for
            raw["acknowledge"] = base.acknowledged[s.id]
        if follows and s.id in base.follows_home:
            raw["translate_to"] = list(home)
            raw["alert_languages"] = raw["alert_languages"] or list(home)
        over = {k: v for k, v in overrides.get(s.id, {}).items() if k in OVERRIDE_KEYS}
        built = _build(raw, over, placing, errors, s, region, bound.get(s.id), listening)
        stations.append(built or s)  # with its base definition to fall back on, never None
        seen.add(s.id)
    for raw in data.get("station", []):
        sid = raw.get("id")
        if sid in seen:
            errors[str(sid)] = f"station id {sid!r} already exists"
            continue
        merged = {**base.defaults, **raw}
        if follows and "translate_to" not in raw:  # it names none: the home's, as they change
            merged["translate_to"] = list(home)
            if home:
                merged.setdefault("alert_languages", list(home))
        over = {k: v for k, v in overrides.get(sid, {}).items() if k in OVERRIDE_KEYS}
        station = _build(
            merged, over, placing, errors, None, region, bound.get(str(sid)), listening
        )
        if station is not None:
            stations.append(station)
            seen.add(station.id)
    config = replace(
        base,
        stations=tuple(_as_given(stations, data)),
        devices=tuple(devices.values()),
        radio_region=region,
    )
    return config, errors


def _as_given(stations: list[Station], data: Mapping[str, Any]) -> list[Station]:
    """The stations with what the page settings give them after they are built: the kind
    another machine gave each remote one ([remote_privacy]), an input whose ``via`` was left
    out as the whole guess has it (``sound_input.guess_all``), and a microphone let out
    ([microphone_out])."""
    stations = sound_input.guess_all(stations, lambda s, inp: replace(s, input=inp))
    classes = data.get("remote_privacy", {})
    stations = [
        _remote_class(s, classes[s.id]) if s.remote and s.id in classes else s for s in stations
    ]
    opened = data.get("microphone_out") or {}
    return [_let_out_as(s, opened[s.id]) if _let_out(s, opened) else s for s in stations]


def _let_out_as(station: Station, entry: Mapping[str, Any]) -> Station:
    """A station let out, as an admin let it out: a microphone, or counted as a cable."""
    heard_in = station.input
    if heard_in is not None and entry.get("cable") is True:
        heard_in = replace(heard_in, cable_given=True)
    return replace(station, microphone_out=True, input=heard_in)


def _let_out(station: Station, opened: Mapping[str, Any]) -> bool:
    """Whether a station on a microphone may let its words leave: the person turned it on for
    this station on this input ([microphone_out], ``App.let_microphone_out``). A station given
    another input since then is off again."""
    entry = opened.get(station.id)
    heard_in = station.input
    return (
        isinstance(entry, dict) and heard_in is not None and entry.get("device") == heard_in.device
    )


def _remote_class(station: Station, said: object) -> Station:
    """A station heard through another machine has the class that machine gave it, which the
    app notes in [remote_privacy] as events arrive. One nobody gave a class stays broadcast
    (``read_utterance`` says why); a class that isn't one is handled as private. Never less
    strict than the station's own ``privacy`` (``stricter_kind``)."""
    from wavescribe.radio.bandplan import PRIVACY, stricter_kind

    cls = said if said in PRIVACY else "private"
    return replace(station, privacy=stricter_kind(cls, station.privacy_set or cls))


def _build(
    raw: dict[str, Any],
    over: dict[str, Any],
    devices: Mapping[str, SdrDevice],
    errors: dict[str, str],
    fallback: Station | None,
    region: str | None = None,
    prefer: str | None = None,
    listening: frozenset[str] = frozenset(),
) -> Station | None:
    sid = str(raw.get("id"))
    merged = {**raw, **over}
    # Page-only choices: in a page station's own entry, or in a file station's overrides.
    extra = {k: merged.pop(k) for k in ("asr_model", "mt_model", "disabled") if k in merged}
    try:
        station = build_station(merged, f"station {sid!r}", devices, region, prefer, listening)
    except ConfigError as e:
        errors[sid] = said(e)  # its code kept beside the words, for the page (refusal.py)
        if fallback is None and e.code == "acknowledge":
            # A page station whose kind isn't confirmed (taken back, say): listed, switched
            # off until it is, as one a region moved; confirming it, not switching it on,
            # starts it again.
            try:
                unconfirmed = build_station(
                    {**merged, "acknowledge": True}, f"station {sid!r}", devices, region, prefer
                )
            except ConfigError:
                return None
            return replace(unconfirmed, disabled=True, unconfirmed=str(e))
        if fallback is None:
            return None
        station = fallback  # the base definition still works
        if fallback.sdr is not None:
            # Unless a region chosen on the page puts its frequency in a class that wants a
            # confirmation the file never gave. It can't go on running as the class it was
            # made in: it stays listed, switched off, with what to do about it.
            where, confirmed = f"station {sid!r}", raw.get("acknowledge", False)
            try:
                hz, width = fallback.sdr.policed(region)  # a watch: its strictest channel
                radio_policy(
                    hz, fallback.sdr.mode, region, confirmed, where, width, listening=listening
                )
            except ConfigError as unconfirmed:
                errors[sid] = said(unconfirmed)
                return replace(fallback, disabled=True)
    return replace(
        station,
        asr_model=extra.get("asr_model") or None,
        mt_model=extra.get("mt_model") or None,
        # Switched off on the page, or by a confirmation it still wants (build_station):
        # switching it on doesn't confirm it.
        disabled=bool(extra.get("disabled")) or station.disabled,
    )


def station_dict(s: Station) -> dict[str, Any]:  # noqa: C901 - one key for each station field that is set
    """A station back as the TOML keys it came from (for overlays and the page)."""
    d: dict[str, Any] = {
        "id": s.id,
        "name": s.name,
        "language": s.language,
        "translate_to": list(s.translate_to),
        "alert_languages": list(s.alert_languages),
        "priority": s.priority,
    }
    if not s.transcribe:
        d["transcribe"] = False
    if not s.translate:
        d["translate"] = False
    if s.stream:
        d["stream"] = s.stream
    if s.stream_hls:
        d["stream_hls"] = s.stream_hls
    if s.accept_invalid_certificate:
        d["accept_invalid_certificate"] = True
    if s.fm_mhz:
        d["fm_mhz"] = list(s.fm_mhz)
    if s.mw_khz is not None:
        d["mw_khz"] = s.mw_khz
    if s.mhz:
        d["mhz"] = list(s.mhz)
    if s.sdr is not None:
        if not s.unconfirmed:  # one that is off till confirmed came naming none: it still does
            d["device"] = s.receiver or s.sdr.device.id
        if s.pin:
            d["pin"] = True
        d["deemphasis_us"] = s.sdr.deemphasis_us
        if s.sdr.mode != "wfm":
            d["mode"] = s.sdr.mode
        if s.sdr.channel_hz:
            d["channel_khz"] = s.sdr.channel_hz / 1e3
        if s.sdr.squelch_db is not None:
            d["squelch_db"] = s.sdr.squelch_db
        if s.privacy_region is not None:
            d["privacy_floor"] = s.privacy  # kept stricter after a change of region
        if (w := s.sdr.watch) is not None:
            d["watch"] = w.spec if isinstance(w.spec, str) else list(w.spec)
            d["threshold_db"] = w.threshold_db
    if s.languages:
        d["languages"] = list(s.languages)
    if s.input is not None:
        d["input"] = s.input.table()
        d["privacy"] = s.privacy
    if s.remote is not None:
        d["remote"] = s.remote
        d["remote_station"] = s.remote_station
        if s.remote_token:
            d["remote_token"] = s.remote_token
        if s.privacy_set:
            d["privacy"] = s.privacy_set
    return d


def device_dict(d: SdrDevice) -> dict[str, Any]:
    return {
        "id": d.id,
        "serial": d.serial,
        "center_mhz": d.center_hz / 1e6,
        "gain_db": d.gain_db,
        "sample_rate": d.sample_rate,
        "ppm": d.ppm,
        "hf_gain_db": d.hf_gain_db,
    }


# -- a small TOML writer (tomllib only reads) --------------------------------------------------

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def dumps(data: Mapping[str, Any]) -> str:
    """TOML for nested dicts and lists of dicts with simple values. Lists of dicts become arrays
    of tables at the top level and inline tables deeper down; ``None`` values are skipped."""
    lines: list[str] = []
    _table(data, [], lines)
    return "\n".join(lines).strip() + "\n"


def _table(data: Mapping[str, Any], path: list[str], lines: list[str]) -> None:
    scalars = {k: v for k, v in data.items() if not _is_table(v) and not _is_table_list(v)}
    tables = {k: v for k, v in data.items() if _is_table(v)}
    arrays = {k: v for k, v in data.items() if _is_table_list(v)}
    for k, v in scalars.items():
        if v is not None:
            lines.append(f"{_key(k)} = {_value(v)}")
    for k, v in tables.items():
        sub = [*path, k]
        if any(not _is_table(x) for x in v.values()):  # it has keys of its own
            lines += ["", f"[{'.'.join(_key(p) for p in sub)}]"]
        _table(v, sub, lines)
    for k, items in arrays.items():
        for item in items:
            lines += ["", f"[[{'.'.join(_key(p) for p in [*path, k])}]]"]
            for ik, iv in item.items():
                if iv is not None:
                    lines.append(f"{_key(ik)} = {_value(iv)}")


def _is_table(v: Any) -> bool:
    return isinstance(v, Mapping)


def _is_table_list(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, Mapping) for x in v)


def _key(k: str) -> str:
    return k if _BARE_KEY.fullmatch(k) else _string(k)


def _value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            raise ValueError(f"TOML can't hold {v}")
        return repr(v)
    if isinstance(v, str):
        return _string(v)
    if isinstance(v, Mapping):
        return (
            "{ "
            + ", ".join(f"{_key(k)} = {_value(x)}" for k, x in v.items() if x is not None)
            + " }"
        )
    if isinstance(v, list | tuple):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    raise TypeError(f"can't write {type(v).__name__} to TOML")


def _string(s: str) -> str:
    """A TOML basic string: the quote, the backslash and every control character escaped
    (U+0000 to U+001F and U+007F; TOML allows a bare tab, the others it refuses)."""

    def escaped(c: str) -> str:
        if c in _ESCAPES:
            return _ESCAPES[c]
        return f"\\u{ord(c):04x}" if c < " " or c == "\x7f" else c

    return '"' + "".join(map(escaped, s)) + '"'
