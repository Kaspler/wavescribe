# SPDX-License-Identifier: Apache-2.0
"""The parts `listen` and `serve` both run, built one way: the keys, the store, the alerter and
the pipeline's wiring. What differs between the two commands is a parameter here rather than a
second copy; each command keeps what is its own (listen's printer, serve's page and its hub)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from wavescribe import damaged, pipeline
from wavescribe.alerts import (
    AlertConfig,
    Alerter,
    merge_page,
    parse_alerts,
    read_alerts,
    resolve_alerts_path,
)
from wavescribe.alerts.actions import Actions
from wavescribe.config import ConfigError, Station
from wavescribe.home import example
from wavescribe.outside import JOBS
from wavescribe.outside.keys import KeyStore
from wavescribe.outside.source import start_hosts
from wavescribe.radio.policies import Policies
from wavescribe.retention import audio_on, text_age_days
from wavescribe.store import AudioArchive, Store
from wavescribe.units import GB


def open_keys(config_dir: Path, settings: dict[str, Any]) -> KeyStore:
    """Where each job's key for another place is kept (outside/keys.py). A key given as
    ``WAVESCRIBE_KEY_<JOB>`` is taken out of the environment here, for the host its job has in
    ``settings`` now, so no program the command starts afterwards inherits it."""
    return KeyStore.default(config_dir, JOBS, start_hosts(settings))


def open_store(
    data_dir: Path,
    *,
    audio_days: float | str,
    audio_max_gb: float,
    text_days: float | str,
    policies: Policies | None = None,
) -> Store:
    """The SQLite store in ``data_dir``, with its speech audio archive unless recording is off:
    ``audio_days`` "never" (0 from a program), or ``audio_max_gb`` 0. ``text_days`` "keep" (or
    0): no age limit on the words. ``policies``: what it keeps of each kind of radio, the ones
    the command put in effect (radio/policies.py)."""
    archive = None
    recording = audio_on(audio_days)
    if recording and audio_max_gb > 0:
        archive = AudioArchive(
            data_dir / "audio",
            max_bytes=int(audio_max_gb * GB),
            max_age_days=float(audio_days),
        )
    store = Store(
        data_dir / "wavescribe.db",
        archive=archive,
        audio_dir=data_dir / "audio",
        max_text_age_days=text_age_days(text_days),
        policies=policies,
    )
    if archive is None:  # which option switched recording off, for the page to say
        store.audio_off = "--audio-days never" if not recording else "--audio-max-gb 0"
    return store


def alert_file(alerts_path: Path | None, *, stand_in: bool) -> tuple[dict[str, Any], Path | None]:
    """alerts.toml as written (``alerts_path``, else config/alerts.toml, else its example) and
    where it was read; ({}, None) when there is none. One a person wrote that can't be read is
    refused (ConfigError), or with ``stand_in`` left as it is while the example's rules stand
    in for it until it is corrected (damaged.py): alerts go on."""
    path = resolve_alerts_path(alerts_path)
    try:
        return (read_alerts(path) if path else {}), path
    except ConfigError as e:
        spare = example("alerts.example.toml") if stand_in else None
        if path is None or not path.exists() or spare is None or path == spare:
            raise
        damaged.by_hand(
            path,
            e.__cause__ or e,
            "its alert rules are left out and the example's alert rules are used instead",
            name="the alert rules file",
        )
        return read_alerts(spare), spare


def alert_rules(
    raw: dict[str, Any], path: Path | None, page: dict[str, Any], keywords_dir: Path
) -> AlertConfig:
    """The rules alerts run: alerts.toml as read (``alert_file``) with the page's changes laid
    over it (``[alerts]`` in config/ui.toml: its own rules, file rules it switched off, its
    delivery settings), keyword packs from ``keywords_dir``."""
    merged, rules, disabled = merge_page(raw, page)
    return parse_alerts(merged, path, keywords_dir, rules, disabled)


def open_alerter(
    config: AlertConfig,
    *,
    store: Store | None,
    station_names: dict[str, str],
    clock: Callable[[], float],
    on_alert: Callable[[dict[str, Any]], None] | None = None,
    actions: Actions | None = None,
    muted: Mapping[str, float | None] | None = None,
    policies: Policies | None = None,
) -> Alerter:
    """The alerter for ``config``: ``actions`` deliver its alerts (this machine's own when
    None), ``muted`` are the rules muted now, ``on_alert`` hears each one raised, ``policies``
    say what an alert may quote (the store's when None)."""
    return Alerter(
        config,
        store=store,
        actions=actions,
        station_names=station_names,
        on_alert=on_alert,
        clock=clock,
        muted=muted,
        policies=policies,
    )


def open_pipeline(
    stations: list[Station],
    plan: pipeline.Plan,
    *,
    store: Store | None,
    alerter: Alerter | None,
    on_result: Callable[[pipeline.Result], None],
    store_transcript: Callable[[pipeline.Result], None] | None = None,
    after: Sequence[Callable[[pipeline.Result], None] | None] = (),
    policies: Policies | None = None,
    **parts: Any,
) -> pipeline.Pipeline:
    """The pipeline for ``stations``, with what hears each line wired in one order. The store
    runs first: it assigns the segment id that alert mentions and the page's payloads point
    to (``store_transcript`` keeps the line, the store's own when None). The alerter runs
    next, so those ``after`` it get the line with its keyword highlights. A flagged line
    Whisper heard again (asr/recheck.py) goes the same way: the store takes its final text,
    and the rules read it now (they skipped it while it was rechecking). ``policies`` say what
    its log may quote and place, the store's and the alerter's. ``parts`` go to the Pipeline as
    they are: its source, clock and the page's hooks."""
    keep = store and (store_transcript or store.add_transcript)
    hear = (alerter and alerter.on_transcript, *after)
    # Looked up in its module at each call: listen's tests put a stand-in in its place there.
    return pipeline.Pipeline(
        stations,
        plan,
        pipeline.fan_out(store and store.add_translations, on_result),
        on_transcript=pipeline.fan_out(keep, *hear),
        on_filtered=alerter and alerter.on_filtered,
        on_rechecked=pipeline.fan_out(store and store.update_transcript, *hear),
        policies=policies,
        **parts,
    )


def connect_alerter(alerter: Alerter, pipe: pipeline.Pipeline, stations: Callable[[], Any]) -> None:
    """The alerter has an alert's text translated by ``pipe``, ahead of every station's
    backlog, and watches its health for ``stations`` as they are at each look."""
    alerter.attach(pipe.request_translation)
    alerter.watch(pipe.status, stations)
