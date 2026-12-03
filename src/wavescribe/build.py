# SPDX-License-Identifier: Apache-2.0
"""The parts `listen` and `serve` both run, built one way: the keys, the store, the alerter,
the bus each line goes through and the pipeline. What differs between the two commands is a
parameter here rather than a second copy; each command keeps what is its own (listen's
printer, serve's page and its hub)."""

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


Hear = Callable[[pipeline.Result], None]


class Bus:
    """Where each line goes, in stages that run in this order under listen and serve alike:

    1. **keep:** the store keeps the line and gives the segment id that alerts mention and the
       page's lines point to. ``keep`` keeps it in the store's place: the page's hub notes the
       id in flight in the same step, which the feed's resume points rely on (feed.Cursor);
    2. **judge:** the alerter, which marks the line with its keyword highlights, then ``judge``
       (the LLM rules);
    3. **show:** ``show`` (the page's live line), which so has the id and the highlights;
    4. **finished:** once the line is translated, the store keeps the translations, then
       ``finished`` (the page's final line, listen's printer); then ``send`` (the outputs)
       take a line that has words as the page takes it (``pipeline.line_view``), its kind of
       radio as ``policies`` have it now, without where it was heard.

    A line Whisper heard again (asr/recheck.py) goes through keep, judge and show once more:
    the store takes its final text, and the rules read it now (they skipped it while it was
    rechecking). Each one that fails is logged and stops none of the others."""

    def __init__(
        self,
        store: Store | None,
        alerter: Alerter | None,
        *,
        keep: Hear | None = None,
        judge: Sequence[Hear] = (),
        show: Sequence[Hear] = (),
        finished: Sequence[Hear] = (),
        send: Sequence[Callable[[dict[str, Any]], None]] = (),
        policies: Policies | None = None,
    ) -> None:
        if send and policies is None:
            raise ValueError("what sends lines on needs the policies that say what may leave")
        heard = (alerter and alerter.on_transcript, *judge, *show)
        self.heard = pipeline.fan_out(store and (keep or store.add_transcript), *heard)
        self.rechecked = pipeline.fan_out(store and store.update_transcript, *heard)
        sends = pipeline.fan_out(*send)

        def sent(result: pipeline.Result) -> None:
            if not result.transcript.text or policies is None:
                return  # nothing was said (a re-check that heard nothing): nothing to send
            archived = store is not None and store.archive is not None
            sends(pipeline.line_view(result, policies.now(), final=True, audio=archived))

        stages = (store and store.add_translations, *finished, sent if send else None)
        self.finished = pipeline.fan_out(*stages)
        self.filtered = alerter and alerter.on_filtered  # what the ASR checks dropped, and why


def open_pipeline(
    stations: list[Station],
    plan: pipeline.Plan,
    bus: Bus,
    *,
    policies: Policies | None = None,
    **parts: Any,
) -> pipeline.Pipeline:
    """The pipeline for ``stations``, each of their lines going through ``bus``. ``policies``
    say what its log may quote and place, the store's and the alerter's. ``parts`` go to the
    Pipeline as they are: its source, clock and the page's hooks."""
    # Looked up in its module at each call: listen's tests put a stand-in in its place there.
    return pipeline.Pipeline(
        stations,
        plan,
        bus.finished,
        on_transcript=bus.heard,
        on_filtered=bus.filtered,
        on_rechecked=bus.rechecked,
        policies=policies,
        **parts,
    )


def connect_alerter(alerter: Alerter, pipe: pipeline.Pipeline, stations: Callable[[], Any]) -> None:
    """The alerter has an alert's text translated by ``pipe``, ahead of every station's
    backlog, and watches its health for ``stations`` as they are at each look."""
    alerter.attach(pipe.request_translation)
    alerter.watch(pipe.status, stations)
