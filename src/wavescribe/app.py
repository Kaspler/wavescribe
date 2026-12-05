# SPDX-License-Identifier: Apache-2.0
"""``wavescribe serve`` as one object: the pipeline, store, alerts, outputs and page, and every
change the page makes to them while they run.

Each change follows one path: validate it against a draft of the settings, save it to
``config/ui.toml`` (``settings.py``), then apply it to the running parts. Nothing the page does
needs a restart, and the hand-edited TOML files are never rewritten.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import math
import os
import re
import secrets
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterable
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from wavescribe import build, damaged, mesh, sound_input
from wavescribe.asr.recheck import wanted as recheck_wanted
from wavescribe.clock import Clock, ZoneFollower
from wavescribe.config import (
    ConfigError,
    Station,
    StationsConfig,
    source_kind,
    transcribed_languages,
)
from wavescribe.events import NODE_ID
from wavescribe.home import DATA_DIR
from wavescribe.httpclient import same_place
from wavescribe.invocation import typed
from wavescribe.languages import language_name
from wavescribe.log import event
from wavescribe.models import backends
from wavescribe.outputs import OutputConfig, OutputError, Outputs
from wavescribe.pipeline import (
    NO_VAD,
    Plan,
    Result,
    StationStopping,
    plan_available,
    plan_station,
)
from wavescribe.radio.bandplan import kind_given, stricter_kind
from wavescribe.radio.found import refused_at
from wavescribe.radio.policies import Policies
from wavescribe.radio.words import given_names, told_names
from wavescribe.refusal import Refusal, said
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry
from wavescribe.rules import RULE_KEYS, VIEW_KEYS, KeywordRule, LlmRule, parse_rule
from wavescribe.settings import (
    OVERRIDE_KEYS,
    Settings,
    apply_radio_policies,
    effective_config,
    home_languages,
    station_dict,
)
from wavescribe.sources.stream import checks_certificates
from wavescribe.translate import unsupported_targets
from wavescribe.web.server import LOOPBACK_NAMES, reachable_urls

if TYPE_CHECKING:
    from wavescribe.alerts import Alerter
    from wavescribe.ask import Asker
    from wavescribe.radio.marking import MarkKeeper
    from wavescribe.remote import Heard, RemoteFollower
    from wavescribe.rules.llm import LlmRuleChecker
    from wavescribe.store import Store
    from wavescribe.web.server import WebHub

log = logging.getLogger(__name__)

# The parts made when first asked for (``App.radio``, ``views``, ``live``) are made once, however
# many requests ask at the same moment: the Radio page asks for every receiver's waterfall at once.
_PARTS = threading.RLock()

TOKEN_SCOPES = ("read", "push", "control", "admin")
# What each scope lets a token do (docs/API.md): control reads too, admin controls too. push only
# sends events here (/feed/v1/ingest) and is part of no other.
SCOPE_GRANTS = {
    "read": ("read",),
    "push": ("push",),
    "control": ("read", "control"),
    "admin": ("read", "control", "admin"),
}
TOKEN_NOTE = (
    "Send it as Authorization: Bearer <token>. Where a header can't be set (a browser's "
    "EventSource), get a one-time ticket from POST /feed/v1/ticket and use ?ticket=: "
    "a token in a URL (?token=) works, but ends up in logs (docs/FEED.md)."
)
# A place runs a handful of stations and a household collects a few places. Past these, a push
# token is filling ui.toml and the page with stations, by mistake or on purpose.
MAX_PUSH_STATIONS_PER_NODE = 25
MAX_PUSH_STATIONS = 100
# Why an event pushed into a station another push token made is refused (``ingest``).
OTHER_TOKEN = "another push token made that station"
MAX_BATCH_EVENTS = 500  # a batch holds a few seconds of utterances; the rest is dropped
MAX_HOME_LANGUAGES = 12  # what new stations translate into: each costs time on every line
PUSH_ID_CHARS = 40  # a pushed station's id here: <node>-<station>
PUSH_NODE_CHARS = 16  # what is kept of a long node name in it
# Overrides kept even when the station comes out the same without them: what the user confirmed.
KEPT_OVERRIDES = {"acknowledge", "privacy_floor"}


def push_id(node: str, remote_id: str) -> str:
    """The id here of a station another machine pushes: ``<node>-<station>``. When that is too
    long, the node part is shortened first and a short hash of both names is added, so two
    long names never come out the same."""
    sid = f"{node}-{remote_id}"
    if len(sid) <= PUSH_ID_CHARS:
        return sid
    tag = hashlib.sha256(f"{node}\n{remote_id}".encode()).hexdigest()[:6]
    head = _push_node(node)
    return f"{head}-{remote_id[: PUSH_ID_CHARS - len(head) - len(tag) - 2].rstrip('-')}-{tag}"


def _push_node(node: str) -> str:
    return node[:PUSH_NODE_CHARS].rstrip("-")


# Why a station that is switched off doesn't run (``App._mark_unavailable``).
SWITCHED_OFF = "switched off on the page"
UNCONFIRMED = "switched off until you confirm you may listen to this kind of radio"
NO_SOURCE = "no SDR device or stream URL configured"


def _plays_meanwhile(reason: str) -> str:
    """Why a station that should be written down only plays: its models aren't downloaded."""
    if reason == NO_VAD:
        return (
            "Plays without text until the speech models are downloaded: Settings → Languages "
            f"(or {typed('models fetch')})."
        )
    return f"Plays without text until its speech model is downloaded: {reason}"


def _untranslated(mt_id: str | None, missing: list[str]) -> str:
    """Why some of a station's translations are missing. It still runs and alerts on its own
    words, and the other languages are translated. ``mt_id`` None: no translation model is
    downloaded."""
    names = ", ".join(_lang_name(t) for t in missing)
    if mt_id is None:
        return (
            f"Not translated into {names} until a translation model is downloaded: "
            f"Settings → Languages (or {typed('models fetch')})."
        )
    return (
        f"Not translated into {names}: {mt_id} can't translate into "
        f"{'it' if len(missing) == 1 else 'them'}. Choose another translator for this "
        "station, or other translation languages."
    )


def _differing(over: dict[str, Any], s: Station, file: Station | None) -> list[str]:
    """The overridden keys that make the station differ from stations.toml. One saved before
    unchanged overrides were dropped, or one the file now says too, isn't a change; a key that
    isn't a plain station field (a device, a confirmation) always counts."""
    if file is None:
        return sorted(over)
    plain = {f.name for f in fields(Station)}
    return sorted(k for k in over if k not in plain or getattr(s, k) != getattr(file, k))


class ChangeError(Refusal):
    """A change from the page that can't be applied; the message is shown to the user, and a
    technical refusal has a ``code`` beside it for the page (wavescribe/refusal.py)."""


def starts_by_itself(stopping: object) -> ChangeError:
    """The refusal of a start made while the station's old source still lets go (``stopping``,
    the pipeline's sentence): it is started once that source has ended
    (``Keeper.start_once_let_go``), and the words say so, with code ``stopping``."""
    return ChangeError(f"{stopping}: it starts again by itself once it has", code="stopping")


class NotFound(ChangeError):
    """What the change is about doesn't exist (a 404 on the page's routes)."""


def start_again_without(option: str) -> str:
    """How to have Wavescribe start without a start option, as this run was started: by the
    background service (launchd names its job in ``XPC_SERVICE_NAME``), else by hand. The Mac
    app passes none of these options."""
    from wavescribe.service import LABEL

    if os.environ.get("XPC_SERVICE_NAME") == LABEL:
        return (
            f"set up the background service again without {option} "
            f"(`{typed('service install')}` in Terminal, with the options you want)"
        )
    return f"start Wavescribe again without {option}"


# Digests on a schedule are delivered as alerts are: without alerts, there are none.
DIGESTS_TOO = "to have them, and digests on a schedule with them"


def alerts_off(what: str = "to change them") -> str:
    """Why alerts can't be had or changed on this run, and how to have them: ``what`` they are
    wanted for."""
    return (
        f"Alerts are off for this run (it was started with --no-alerts): "
        f"{start_again_without('--no-alerts')} {what}."
    )


def no_store(what: str) -> str:
    """Why ``what`` can't be done on a run started with ``--no-store``."""
    return (
        f"Nothing is kept on this run (it was started with --no-store), so {what}: "
        f"{start_again_without('--no-store')}."
    )


def slug(text: str) -> str:
    """An id from a name: "Rádio Sol" -> "radio-sol"; names with no Latin letters -> "station"."""
    from wavescribe.rules.text import fold

    s = re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")
    return s[:40].strip("-") or "station"


def token_grants(entry: dict[str, Any]) -> set[str]:
    """What a token's scopes let it do: ``SCOPE_GRANTS`` of each."""
    return {g for s in entry.get("scopes", []) for g in SCOPE_GRANTS.get(s, ())}


def _controls(entry: dict[str, Any]) -> bool:
    return bool({"control", "admin"} & set(entry.get("scopes", [])))


def _reaches(entry: dict[str, Any]) -> bool:
    """Whether a token may be used from other machines: a control or admin token only when the
    person said so when making it (``remote``)."""
    return not _controls(entry) or bool(entry.get("remote"))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class App:
    def __init__(
        self,
        base: StationsConfig,
        settings: Settings,
        registry: ModelRegistry,
        *,
        translate: bool = True,
        asr_model: str | None = None,
        mt_model: str | None = None,
        use_gate: bool = True,
        store: Store | None = None,
        alerts_path: Path | None = None,
        keywords_dir: Path | None = None,
        alerts_enabled: bool = True,
        host: str = "127.0.0.1",
        port: int = 8765,
        start: list[str] | None = None,
        pipeline_kwargs: dict[str, Any] | None = None,
        outputs_transport: Any = None,
        keys: Any = None,
        clock: Clock | None = None,
        policies: Policies | None = None,
    ) -> None:
        from wavescribe import terms
        from wavescribe.alerts import DEFAULT_KEYWORDS_DIR

        self.base = base
        self.settings = settings
        terms.bind(settings)  # the gate reads the acceptance here, as it changes
        terms.accept_from_env(settings)  # WAVESCRIBE_ACCEPT_TERMS=1: an unattended install
        self.registry = registry
        self.translate = translate
        self.asr_model = asr_model
        self.mt_model = mt_model
        self.use_gate = use_gate
        self.store = store
        self.host, self.port = host, port
        self.alerts_path = alerts_path
        self.keywords_dir = keywords_dir or DEFAULT_KEYWORDS_DIR
        # Which stations are on (listen_only_run here, the keeper's ``on``) and the config
        # they run from. Never held while waiting for a source to let go.
        self._lock = threading.RLock()
        self._ear_lock = threading.Lock()  # one Ear, however many requests ask first
        self._marks_lock = threading.Lock()  # the marks are made once, by the first session
        self.clock = clock or Clock()  # what the pipeline and the alerter go by
        # What is kept of each kind of radio and what leaves, as chosen and confirmed: what the
        # app's parts read, a snapshot at a time (radio/policies.py). The store's, unless given:
        # one for both, so that what is put in effect here is what the store keeps by.
        self.policies = policies or (store.policies if store is not None else Policies())
        self.started_at = time.time()
        # Paused (POST /api/v1/pause): since when, and what resume starts again. Never saved.
        self.paused_since: float | None = None
        self._held: dict[str, Any] = {}
        self._pause_lock = threading.RLock()  # one pause or resume at a time
        self._held_lock = threading.Lock()  # paused_since and _held, for a moment each
        self._node_id = self._make_node_id()  # written once, at the first start

        for cap, ids in (settings.get("models") or {}).items():
            try:
                registry.set_chain(cap, [i for i in ids if _known(registry, i)])
            except ModelError as e:
                log.warning("ignoring the page's %s model order: %s", cap, e)
        from wavescribe.radio.keeper import Keeper

        # Which receiver writes each kept radio station, as receivers move (radio/keeper.py).
        self.keeper = Keeper(self)
        from wavescribe.radio.history import History

        # What happens on the radio over time, for the Radio map's Events (radio/history.py):
        # noted from ``run`` on.
        self.history = History(store, self._radio_region)
        self._history_hooks: list[Callable[[], None]] = []
        from wavescribe.sources import sdr

        # Every dongle opened gets a session: its waterfall (radio/receiver.py, radio/views.py).
        sdr.on_new_device = self._session_for
        sdr.clock = self.clock  # and each dongle goes by the app's clock
        self._migrate_confirmations()  # once, from an earlier version
        self._spell_never()  # a kind's text days of 0, written "never", which it meant
        self._spell_retention()  # the general retention's 0s, written "never" and "keep"
        self.config, self.config_errors = self._effective(settings.snapshot())
        self.keeper.guard()  # the dongle layer knows what is set aside before anything opens
        self._loaded()
        apply_radio_policies(base, settings.snapshot(), self.policies)
        for waiting in self.policies.now().lines():  # what the person is told on the page too
            log.warning("radio: %s", waiting["line"])
        self.plan, missing = plan_available(
            registry,
            list(self.config.stations),
            translate,
            asr_model=asr_model,
            mt_model=mt_model,
            use_gate=use_gate,
            recheck=recheck_wanted(settings.snapshot()),
        )
        # Stations that can't start, with the reason (no source, switched off).
        self.unavailable: dict[str, str] = {}
        # Stations to be written down whose models aren't downloaded yet: they play without
        # text meanwhile, and the reason says what to download. A new install starts so.
        self.listen_only: dict[str, str] = {sid: _plays_meanwhile(r) for sid, r in missing.items()}
        # Stations started listen-only for this run (the page's start with listen_only): the
        # saved mode is untouched, and the next start, or the next serve, goes back to it.
        # Guarded by _lock.
        self.listen_only_run: set[str] = set()
        # Translation languages a station's translator lacks (MADLAD has a fixed list): it
        # still runs and alerts, translated into the rest, and its reason names them.
        self.untranslated: dict[str, list[str]] = {}
        self._target_checks: dict[tuple[object, ...], list[str]] = {}
        self._check_translations(quiet=True)  # plan_available has logged them
        self._mark_unavailable()
        if store is not None:
            self._apply_retention(settings.get("retention") or {})
            for s in self.config.stations:
                store.add_station(s)
            # Only now is it known what is kept and for how long (the policies, the retention):
            # from here on the store prunes by itself, also while no station says anything.
            store.adopt_classes(self.config.stations)
            store.keep_pruned()
            from wavescribe.radio.watch import subscribe

            self._keep_catches = subscribe(store.add_catch)  # kept like the words (watch.py)

        from wavescribe.web.server import WebHub

        self.hub: WebHub = WebHub(
            self.config, self.plan, self.unavailable, store=store, policies=self.policies
        )
        self.hub.app = self
        self.outputs = Outputs(
            self._output_configs(),
            store=store,
            stations=lambda: {s.id: s for s in self.config.stations},
            node=self.node,
            via=self.via,
            policies=self.policies,
            **({"transport": outputs_transport} if outputs_transport else {}),
        )

        from wavescribe.alerts.actions import platform_actions
        from wavescribe.alerts.notify import Notifier
        from wavescribe.digest.speech import Speech

        # A program on this machine can take the notifications over (alerts/notify.py)
        self.notifier = Notifier(platform_actions(), page_url=self._alert_page)
        self.notifier.on_change = lambda: self.hub.publish("status", self.hub.status())
        self.hub.notifier = self.notifier
        self.speech = Speech(self.notifier)  # alerts and digests take turns to speak
        self.alerter: Alerter | None = None
        if alerts_enabled:
            self.alerter = self._make_alerter()
        self.llm_rules: LlmRuleChecker | None = None

        starting = start if start is not None else self._autostart()
        # Nothing starts that waits for the terms of use; an older version accepted
        # resumes what was running (terms.py). Those held start once they are accepted.
        self._terms_held = [s for s in starting if self._terms_refusal(s, carrying_on=True)]
        if self._terms_held:
            event(log, "terms_hold", stations=self._terms_held)
        starting = [s for s in starting if s not in self._terms_held]
        # Kept on: those out of reach too, which start when a receiver hears them.
        self.keeper.on = {s for s in starting if self._startable(s) or self._waits(s)}
        self.keeper.begin()  # a cover from before a restart waits to know if it is needed
        starting = [s for s in starting if self._startable(s)]
        bus = build.Bus(
            store,
            self.alerter,
            keep=self.hub.store_transcript,
            judge=(self._llm_rules_transcript,),
            show=(self.hub.on_transcript,),
            finished=(self.hub.on_result,),
            send=(self.outputs.on_utterance,),
            policies=self.policies,
        )
        self.pipeline = build.open_pipeline(
            [self._runtime(self.config.get(s)) for s in starting if not self.config.get(s).remote],
            self.plan,
            bus,
            on_audio=self.hub.on_audio,
            on_rds=self.hub.on_rds,
            clock=self.clock,
            policies=self.policies,
            **(pipeline_kwargs or {}),
        )
        self.hub.attach(self.pipeline)
        from wavescribe.outside.assistant import Assistant

        # Where the assistant's jobs run (outside/): the built-in model unless the person chose
        # a model program or an online service. Its calls are the pipeline's LLM queue's.
        self.assistant = Assistant(
            self.pipeline,
            lambda: self.settings.data,
            lambda: self.config.stations,
            # A key from the environment goes only to the host each job has now.
            keys or build.open_keys(self.settings.path.parent, self.settings.data),
            # A translator that only translates (MADLAD) can't answer a question either. The
            # hub's plan, as the page's checks read it.
            has_built_in=lambda: (
                (mt := self.hub.plan.mt) is not None and backends.writes(mt[0].backend)
            ),
        )
        if self.alerter is not None:
            from wavescribe.rules.llm import LlmRuleChecker

            build.connect_alerter(self.alerter, self.pipeline, lambda: self.config.stations)
            self.alerter.on_alert = self.hub.on_alert
            self.alerter.on_delivered = self.outputs.on_alert
            self.llm_rules = LlmRuleChecker(
                self._llm_rule_list,
                self.assistant.request_llm,
                self.alerter.on_hits,
                reason_language=self.home_language,  # none chosen: the line's own
                has_llm=self.assistant.available,
                policies=self.policies,
            )
            self.alerter.verify = self.llm_rules.verify
        self.asker: Asker | None = None
        if store is not None:
            from wavescribe.ask import Asker
            from wavescribe.digest.calls import model_of
            from wavescribe.digest.digester import Digester
            from wavescribe.digest.speech import Speaker

            self.asker = Asker(
                store,
                list(self.config.stations),
                self.assistant.request_llm,
                gate=self.assistant.gate,
            )
            self.hub.asker = self.asker
            self.hub.digester = Digester(
                store,
                lambda: self.config.stations,
                home=self.home_language,
                running=self.running,
                started=self.started_at,
                music=self.pipeline.music_heard,
                gate=self.assistant.gate,
                policies=self.policies,
                **model_of(self.assistant),
            )
            self.hub.speaker = Speaker(self.speech, self._alert_voices, self.hub._closed)
        self._digests_lock = threading.Lock()  # the page replaces the scheduler
        self._digests_running = False  # run() started them: a replacement starts at once
        self.digest_error: str | None = None  # why the page's schedule wasn't used at start
        try:
            self.digests = self._digest_schedule()
        except ConfigError as e:
            if not self._page_digest() and getattr(e, "code", None) != "no_language":
                raise  # alerts.toml's: it stops the start, as a broken file does
            # The page's, written by the program: a station it names may have gone since.
            log.warning("the page's digest schedule is not used: %s", e)
            self.digests, self.digest_error = None, said(e)
        from wavescribe.downloads import Downloads

        self.downloads = Downloads(registry, on_done=self.models_changed)
        from wavescribe.setup import DownloadQueue

        self.setup_downloads = DownloadQueue(self.downloads)  # the first run's, in order
        from wavescribe.guide_videos import Videos

        self.videos = Videos(_data_dir(self.store))  # the screen videos: their own download
        self.followers: dict[str, RemoteFollower] = {}
        self._pushed: dict[str, float] = {}  # pushed station -> when it last sent something
        # A station from another machine -> the machines its last line passed through, so what
        # is passed on says so and never comes back (``via``). In memory: a restart learns it
        # again from the next line.
        self._upstream: dict[str, tuple[str, ...]] = {}
        self._monitor: Any = None
        self._resources: deque[dict[str, Any]] = deque(maxlen=240)  # an hour at 15 s
        self._last_snapshot: dict[str, Any] | None = None
        self._starting_remote = [s for s in starting if self.config.get(s).remote]

    # -- lifecycle ----------------------------------------------------------------------------

    def run(self) -> None:
        """Run until Ctrl-C (the pipeline's loop)."""
        for sid in self._starting_remote:
            self._start_follower(self.config.get(sid))
        with self._digests_lock:
            self._digests_running = True
            if self.digests is not None:
                self.digests.start()
        self._note_history()
        try:
            self.pipeline.run(until_idle=False)
        finally:
            self.close()

    def stop(self, why: str) -> None:
        """Stop serving through the same cleanup as Ctrl-C, when it is asked (``POST
        /api/v1/stop``): ``run`` returns once the pipeline has stopped and this app has closed,
        and serve ends with exit code 0. Returns at once."""
        event(log, "serve_stop", why=why)
        self.pipeline.end()

    def _note_history(self) -> None:
        """Note what happens on the radio from now on (radio/history.py): the stations on the
        air and the receivers' troubles every minute, overloads and steps down of a gain,
        private radio's transmissions from band watches. The receivers' detectors and sweeps
        tell it through the marks."""
        from wavescribe.radio.history import on_air
        from wavescribe.radio.watch import subscribe
        from wavescribe.sources import sdr

        h = self.history
        self._history_hooks = [
            subscribe(h.caught),
            sdr.on_trouble(h.trouble),
            sdr.on_level(h.level),
            sdr.on_gain_lowered(h.lowered),
        ]
        h.start(lambda: on_air(self))

    def close(self) -> None:
        self.setup_downloads.close()  # starts no download after this
        self.downloads.close()  # a download runs as a child process: it mustn't outlive serve
        self.videos.close()
        if getattr(self, "assistant", None) is not None:
            self.assistant.close()
        if getattr(self, "_later", None) is not None:
            self._later.close()  # what waits to be translated afterwards stops here
        self.keeper.close()  # a receiver's place not written yet; and nothing starts now
        if getattr(self, "_radio", None) is not None:  # no scan's rtl_power outlives serve
            self._radio.close()
        if getattr(self, "_views", None) is not None:
            self._views.close_all(closing=True)
        if getattr(self, "_ear", None) is not None:
            self._ear.close()
        if getattr(self, "_trials", None) is not None:
            self._trials.close()  # each trial's ffmpeg is killed: none outlives serve
        if getattr(self, "_marks", None) is not None:
            self._marks.close()  # written as they are now
        for unhook in self._history_hooks:
            unhook()
        self.history.close()  # what is open is written, of the classes that keep it
        from wavescribe.sources import sdr

        if sdr.on_new_device == self._session_for:
            sdr.on_new_device = None
            sdr.clock = sdr.REAL
        if getattr(self, "_live", None) is not None:
            self._live.close_all(resume=False)
        if getattr(self, "_keep_catches", None) is not None:
            self._keep_catches()
        for f in list(self.followers.values()):
            f.close()
        if self.llm_rules is not None:
            self.llm_rules.close()
        self.notifier.close()  # what a program was given and didn't answer for is posted here
        self.outputs.close()
        with self._digests_lock:
            self._digests_running = False
            if self.digests is not None:
                self.digests.stop()  # a digest being made is dropped
        self.hub.close()
        self.speech.close()  # a digest being read aloud: its `say` mustn't outlive the app

    # -- node --------------------------------------------------------------------------------

    def node(self) -> dict[str, Any]:
        """This machine as other programs see it: its name and the URL links point at."""
        n = self.settings.get("node") or {}
        # Not the hostname: it often holds the owner's name, and events carry this to others.
        name = n.get("name") or "wavescribe"
        url = n.get("public_url")
        if not url:
            local = self.host in LOOPBACK_NAMES
            url = f"http://localhost:{self.port}" if local else self._lan_address()
        return {"name": name, "url": url.rstrip("/") if url else None, "id": self.node_id()}

    def _alert_page(self, alert_id: int) -> str:
        """An alert's page on this machine, for the program that shows its notification: on
        localhost, the address serve prints, so the page's settings in the browser carry over."""
        return f"http://localhost:{self.port}/#/alert/{alert_id}"

    def _lan_address(self) -> str | None:
        """Under ``serve --lan``, this machine's private address for the links in what it
        sends, and under ``--host``, the address it listens on (``reachable_urls``): not its
        hostname, which often holds the owner's name and goes wherever the events go. None
        when it has none, or before the lookup of it has answered, which nothing here waits
        for; the public URL, when set, is used instead."""
        found = [
            u
            for u in reachable_urls(self.host, self.port)
            if not (urlsplit(u).hostname or "").endswith(".local")
        ]
        return found[0].rstrip("/") if found else None

    def node_id(self) -> str:
        """This machine's id in the events it sends: random, made once and kept in ui.toml.
        Machines that pass lines on list the ids they passed through (``via``), so a line
        never comes back to one it passed through."""
        return self._node_id

    def _make_node_id(self) -> str:
        nid = (self.settings.get("node") or {}).get("id")
        if isinstance(nid, str) and NODE_ID.fullmatch(nid):
            return nid
        made = secrets.token_hex(6)
        self.settings.update(lambda d: d.setdefault("node", {}).update(id=made))
        return made

    def via(self, station_id: str) -> list[str]:
        """The machines a station's lines passed through before this one, the first that heard
        them first; empty for this machine's own stations."""
        station = next((s for s in self.config.stations if s.id == station_id), None)
        if station is None or not station.remote:
            return []
        follower = self.followers.get(station_id) if station.remote != "push" else None
        if follower is not None:
            return list(follower.upstream)
        return list(self._upstream.get(station_id, ()))

    def set_node(self, name: str | None, public_url: str | None) -> dict[str, Any]:
        if public_url and not re.match(r"^https?://[^\s/]+", public_url):
            raise ChangeError("the public URL starts with http:// or https://")
        self.settings.update(
            lambda d: d.setdefault("node", {}).update(
                name=(name or "").strip()[:60] or None,
                public_url=(public_url or "").strip() or None,
            )
        )
        return self.node()

    def capacity(self) -> dict[str, Any]:
        """How many stations this Mac writes at once, and translates, as measured on this kind
        of Mac (``[[measured_capacity]]`` in the models registry): ``write_max`` and
        ``translate_max``, where more didn't keep up (null where not measured: nothing is
        capped then), or ``write_at_least`` and ``translate_at_least``, where every step tried
        kept up (not measured higher: nothing is capped either); ``measured`` (true when a
        measurement fits this Mac), and what it was measured with (``models``, ``how``). Read,
        never computed: the measurement says it."""
        none = {
            "write_max": None,
            "translate_max": None,
            "write_at_least": None,
            "translate_at_least": None,
            "measured": False,
            "models": [],
            "how": None,
        }
        if not self.registry.measured_capacity:  # the machine isn't asked for nothing
            return none
        from wavescribe.catalog.models import machine

        m = machine()
        mc = self.registry.capacity_for(m.chip, m.memory_gb)
        if mc is None:
            return none
        return {
            "write_max": mc.write_max,
            "translate_max": mc.translate_max,
            "write_at_least": mc.write_at_least,
            "translate_at_least": mc.translate_at_least,
            "measured": True,
            "models": list(mc.models),
            "how": mc.measured or None,
        }

    def home_language_view(self) -> dict[str, Any]:
        """The home's languages for the page (``/api/v1/home-language``): ``state``
        (``unset``: never chosen; ``none``: the original words only; ``set``), ``translate_to``
        and where they were chosen (``source``: ``page``, ``file`` or None); ``following``:
        the names of the stations that name no languages of their own, which a change takes
        along."""
        state, tags, source = home_languages(self.settings.get("home") or {}, self.base.defaults)
        return {
            "state": state,
            "translate_to": list(tags),
            "source": source,
            "following": self._following(),
        }

    def _following(self) -> list[str]:
        """The stations that translate into the home's languages because they name none of
        their own (settings.effective_config), by name, in the order they are listed."""
        ids = self._following_ids()
        return [s.name for s in self.config.stations if s.id in ids]

    def _following_ids(self) -> set[str]:
        """The ids of the stations that name no languages of their own, so follow the home's
        (``follows_home`` in the stations view): page stations saved without ``translate_to``
        and file stations whose entry names none, unless the page gave them their own."""
        overrides = self.settings.get("overrides") or {}
        page = [r for r in self.settings.get("station") or [] if "translate_to" not in r]
        ids = set(self.base.follows_home) | {str(r.get("id")) for r in page}
        return {sid for sid in ids if "translate_to" not in (overrides.get(sid) or {})}

    def home_language(self) -> str | None:
        """The home's main language, which summaries and rule reasons are written in; None
        when none was chosen, or the original words only were: then nothing picks one."""
        tags = self.home_language_view()["translate_to"]
        return tags[0] if tags else None

    def set_home_language(self, body: dict[str, Any]) -> dict[str, Any]:
        """Choose the home's languages (``translate_to``, the main one first; ``[]``: the
        original words only). Stations that name their own don't change; those that name
        none follow, and a digest schedule that waited for a language starts."""
        from wavescribe.digest.request import LANGUAGE_TAG, MAX_LANGUAGE

        tags = body.get("translate_to")
        if (
            not isinstance(tags, list)
            or len(tags) > MAX_HOME_LANGUAGES
            or not all(
                isinstance(t, str) and len(t) <= MAX_LANGUAGE and LANGUAGE_TAG.fullmatch(t)
                for t in tags
            )
        ):
            raise ChangeError(
                'translate_to must be a list of BCP-47 tags, e.g. ["fr", "de"], or [] for the '
                "original words only",
                "bad_language",
                field="translate_to",
            )
        home = {"translate_to": list(dict.fromkeys(tags))} if tags else {"translate": False}
        self.settings.update(lambda d: d.__setitem__("home", home))
        self._reload()
        self._digests_waiting()
        return self.home_language_view()

    # -- stations ----------------------------------------------------------------------------

    def _autostart(self) -> list[str]:
        run = self.settings.get("run") or {}
        return [s for s in run.get("stations", []) if any(x.id == s for x in self.config.stations)]

    def _effective(self, data: dict[str, Any]) -> tuple[StationsConfig, dict[str, str]]:
        """``effective_config`` with the radio stations on the receivers chosen to write them,
        placed where each dongle is now (a loan's centre: ``Keeper.lent``)."""
        return effective_config(self.base, data, self.keeper.bound, self.keeper.lent())

    def _rebind(self) -> None:
        """Put the radio stations on the receivers the keeper chose (``Keeper.bind``)."""
        with self._lock:
            self.config, self.config_errors = self._effective(self.settings.snapshot())
            self._mark_unavailable()
            self._publish_config()

    def _waits(self, sid: str) -> bool:
        """Whether a station is unavailable only because no receiver hears it where they are:
        kept, it starts when one does."""
        try:
            s = self.config.get(sid)
        except (KeyError, ValueError, ConfigError):
            return False
        return bool(s.sdr and s.out_of_reach and self.unavailable.get(sid) == s.out_of_reach)

    def _terms_refusal(
        self, sid: str, *, listen_only: bool = False, carrying_on: bool = False
    ) -> Any:
        """Why starting station ``sid`` waits for the terms of use (terms.py), or None: one on
        a receiver opens it, one not only listened to writes down, and one only listened to
        plays."""
        from wavescribe import terms

        try:
            s = self.config.get(sid)
        except (KeyError, ValueError, ConfigError):
            return None
        only_heard = listen_only or not s.transcribe or sid in self.listen_only
        actions = (["receiver"] if s.sdr is not None else []) + (
            ["listen"] if only_heard else ["station"]
        )
        for action in actions:
            refusal = terms.terms_needed(action, carrying_on=carrying_on, settings=self.settings)
            if refusal is not None:
                return refusal
        return None

    def accept_terms(
        self, version: object, sha256: object, *, via: str, token: str | None = None
    ) -> dict[str, Any]:
        """Record the acceptance of the terms of use (terms.accept), then start the stations
        that were held for it at the start."""
        from wavescribe import terms

        view = terms.accept(self.settings, version, sha256, via=via, token=token)
        held, self._terms_held = self._terms_held, []
        for sid in held:
            try:
                self.start_station(sid)
            except (ChangeError, KeyError, ValueError, ConfigError) as e:
                log.warning("station %s held for the terms didn't start: %s", sid, e)
        return view

    def _startable(self, sid: str) -> bool:
        try:
            s = self.config.get(sid)
        except (KeyError, ValueError, ConfigError):
            return False
        return not s.disabled and sid not in self.unavailable

    def _runtime(self, s: Station) -> Station:
        """The station as the pipeline runs it: without text while its models are missing, or
        while it was started listen-only for this run."""
        off = s.id in self.listen_only or s.id in self.listen_only_run
        return replace(s, transcribe=False) if off else s

    def _mark_unavailable(self) -> None:
        """Why each station that can't start can't, worked out afresh from the config."""
        page = {s.get("id"): s for s in self.settings.get("station") or []}
        overrides = self.settings.get("overrides") or {}
        for s in self.config.stations:
            reason = None
            if s.disabled:
                # Off on the page, or (settings._build) by a region whose class wants a
                # confirmation; the error says which, and what to do.
                by_page = (page.get(s.id) or overrides.get(s.id) or {}).get("disabled")
                reason = SWITCHED_OFF if by_page else UNCONFIRMED
            elif s.out_of_reach:  # its receiver is tuned where it doesn't hear it
                reason = s.out_of_reach
            elif not (s.remote or s.sdr or s.stream or s.stream_hls or s.input):
                reason = NO_SOURCE
            if reason:
                self.unavailable[s.id] = reason
            else:
                self.unavailable.pop(s.id, None)
        for sid, err in self.config_errors.items():
            if any(s.id == sid for s in self.config.stations):
                log.warning("page change to %s not applied: %s", sid, err)

    @property
    def radio(self) -> Any:
        """Radio, its Look around and My setup: scans, the heard catalogue, tuning
        (radio/service.py)."""

        def make() -> Any:
            from wavescribe.radio.service import RadioService

            return RadioService(self)

        return self._part("_radio", make)

    @property
    def views(self) -> Any:
        """Receivers' waterfalls, and free receivers opened while looked at (radio/views.py)."""

        def make() -> Any:
            from wavescribe.radio.views import Views

            return Views(self)

        return self._part("_views", make)

    def _radio_region(self) -> str:
        """The region as RadioService.region has it, without making one."""
        from wavescribe.radio.bandplan import AUTO

        return (self.settings.get("radio") or {}).get("region") or self.base.radio_region or AUTO

    @property
    def marks(self) -> Any:
        """What every receiver's detector saw, kept across looks (radio/marking.py)."""
        with self._marks_lock:
            if getattr(self, "_marks", None) is None:
                from wavescribe.radio.marking import MarkKeeper

                self._marks = MarkKeeper(self, self._radio_region())
            return self._marks

    def marks_made(self) -> MarkKeeper | None:
        """The marks' keeper where something has made it already (``marks``), else None: read
        under the lock that makes it, so one made while the region changes is seen."""
        with self._marks_lock:
            return getattr(self, "_marks", None)

    def keep_finds_pruned(self) -> None:
        """What scans found of private radio and wrote beside the store (the heard list, the
        saved scans) follows what is kept of private radio from now on: at once, without
        carrying into this run what an earlier version or an earlier setting wrote, then with
        each of the store's prunes, as its days pass. Called by serve once its home is where
        it runs, as the store's ``keep_pruned`` is once what is kept is known."""
        self.radio.prune_finds(carry=False)
        if self.store is not None and self.radio.prune_finds not in self.store.pruners:
            self.store.pruners.append(self.radio.prune_finds)

    def _session_for(self, device: Any) -> None:
        """A dongle opened for anything: its session, which watches what it receives, and
        tells the marks what it saw."""
        from wavescribe.radio.receiver import ReceiverSession

        device.session = ReceiverSession(device, region=self._radio_region())
        self.marks.attach(device.session)
        device.session.start(keep_open=False)

    @property
    def ear(self) -> Any:
        """What plays by hand, one at a time: the page's Now playing (radio/ear.py)."""
        with self._ear_lock:
            if getattr(self, "_ear", None) is None:
                from wavescribe.radio.ear import Ear

                self._ear = Ear(self)
            return self._ear

    @property
    def input_test(self) -> threading.Lock:
        """One test of a sound input at a time on this app (web/v1/inputs.py): its sound and
        its words are in memory for that call alone."""
        return self._part("_input_test", threading.Lock)

    @property
    def trials(self) -> Any:
        """Internet addresses heard before anyone keeps them: Hear it (trials.py)."""

        def make() -> Any:
            from wavescribe.trials import Trials

            return Trials(self)

        return self._part("_trials", make)

    @property
    def later(self) -> Any:
        """Stored text translated afterwards, on request (translate/later.py)."""

        def make() -> Any:
            from wavescribe.translate.later import LaterTranslations

            return LaterTranslations(self.pipeline, self.store)

        return self._part("_later", make)

    def translate_later(self, sid: str, body: dict[str, Any]) -> dict[str, Any]:
        """Translate a stretch of a station's stored text now: ``since`` and ``until`` (seconds
        since 1970; the last 24 hours by default) and ``limit`` (lines, 500 at most)."""
        from wavescribe.translate.later import MAX_LINES, LaterRefusal

        station = next((s for s in self.config.stations if s.id == sid), None)
        if station is None:
            raise NotFound(f"no station {sid!r}", "not_found")
        if self.store is None:
            raise ChangeError(no_store("there is nothing to translate"), "no_store")
        when = {}
        for key in ("since", "until"):
            value = body.get(key)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
            ):
                raise ChangeError(f"{key} must be seconds since 1970", "bad_range", field=key)
            when[key] = value
        limit = body.get("limit", MAX_LINES)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ChangeError(f"limit must be 1 to {MAX_LINES} lines", "bad_limit", field="limit")
        try:
            return self.later.start(station, when["since"], when["until"], limit)
        except LaterRefusal as e:
            raise ChangeError.of(e) from e

    def cancel_later(self, job_id: str) -> dict[str, Any]:
        out = self.later.cancel(job_id)
        if out is None:
            raise NotFound(f"no request {job_id!r} to translate later", "not_found")
        return out

    @property
    def live(self) -> Any:
        """Receivers tuned by hand, never transcribed (radio/live.py)."""

        def make() -> Any:
            from wavescribe.radio.live import LiveService

            return LiveService(self)

        return self._part("_live", make)

    def _part(self, attr: str, make: Callable[[], Any]) -> Any:
        """``self.<attr>``, made by ``make`` the first time, once (two made at once, the one
        not kept would go on holding what it opened, unseen)."""
        part = getattr(self, attr, None)
        if part is None:
            with _PARTS:
                part = getattr(self, attr, None)
                if part is None:
                    part = make()
                    setattr(self, attr, part)
        return part

    def running(self) -> set[str]:
        ids = set(self.pipeline.status()["stations"])
        return ids | {sid for sid, f in self.followers.items() if not f.closed}

    def waiting_why(self) -> dict[str, str]:
        """Why each kept radio station that doesn't run waits (station id -> the sentence its
        ``waiting_why`` in ``stations_view`` says, ``Keeper.words``), in the stations' order.
        One waiting for a receiver the person's own scan or hand tuner has (``Keeper.held_by``)
        isn't said: that is something they are doing, not a problem. One waiting for a receiver
        they set aside is: it says so, as the radio view does."""
        from wavescribe.radio.keeper import SET_ASIDE

        running = self.running()
        assigned = self.keeper.assignment()
        why, on = self.keeper.words(assigned), self.keeper.waiting_on(assigned)
        return {
            s.id: why[s.id]
            for s in self.config.stations
            if s.id in why
            and s.id in self.keeper.on
            and s.id not in running
            and not (s.id in on and self.keeper.held_by(on[s.id]) not in (None, SET_ASIDE))
        }

    def stations_view(self) -> list[dict[str, Any]]:
        from wavescribe.radio.bandplan import note_at
        from wavescribe.radio.service import reach_center_mhz
        from wavescribe.radio.writer import Waiting

        page_ids = {s.get("id") for s in self.settings.get("station") or []}
        overrides = self.settings.get("overrides") or {}
        file = {s.id: s for s in self.base.stations}
        running = self.running()
        # As things are now: a scan or the hand tuner may have taken a receiver since the
        # keeper last placed them.
        writing, assigned = self.keeper.writing(self.config), self.keeper.assignment()
        why = self.keeper.words(assigned)  # why each kept station waits, in words
        follows = self._following_ids()  # the home's languages, for want of their own
        waits_on = self.keeper.waiting_on(assigned)  # the receiver each one waits for
        region = self._radio_region()
        out = []
        for s in self.config.stations:
            planned = self.plan.asr.get(s.id)
            out.append(
                {
                    **station_dict(s),
                    "languages": transcribed_languages(s),  # as /api/state says them
                    "remote_token": bool(s.remote_token),
                    "origin": "page" if s.id in page_ids else "file",
                    # Changed here: what the page set that differs from stations.toml.
                    "overridden": _differing(overrides.get(s.id, {}), s, file.get(s.id)),
                    "running": s.id in running,
                    "disabled": s.disabled,
                    "available": s.id not in self.unavailable,
                    "reason": self.unavailable.get(s.id)
                    or self.listen_only.get(s.id)
                    or (
                        _untranslated(self._translator_id(s), self.untranslated[s.id])
                        if s.id in self.untranslated
                        else None
                    ),
                    "listen_only": s.id in self.listen_only,
                    "listen_only_run": s.id in self.listen_only_run,
                    # Translation languages its translator lacks; it runs and translates the rest.
                    "translate_to_missing": self.untranslated.get(s.id, []),
                    "privacy": s.privacy,
                    # Where voice is single sideband: kept, and heard in AM as noise, said so.
                    "note": note_at(s.sdr.freq_hz, region) if s.sdr is not None else None,
                    # Kept stricter after a change of region, until confirmed (radio/service.py).
                    "privacy_region": s.privacy_region,
                    # As /api/state says them: why its receiver doesn't hear it, and where it would.
                    "out_of_reach": None if s.disabled else s.out_of_reach,
                    "reach_center_mhz": reach_center_mhz(s, self.config.stations, running),
                    "error": self.config_errors.get(s.id),
                    "asr_model": planned[0].id if planned else None,
                    "asr_choice": s.asr_model,
                    "transcribe": s.transcribe,
                    "translate": s.translate,
                    "mt_model": self._translator_id(s),
                    "mt_choice": s.mt_model,
                    "language_name": _lang_name(s.language),
                    "kind": source_kind(s),
                    # Its https address plays whatever its certificate: allowed knowingly here.
                    "accept_invalid_certificate": s.accept_invalid_certificate,
                    # Radio: the receiver it was given ("any": whichever hears it), what pins it,
                    # whether it is kept on, the receiver writing it, or why a kept one waits
                    # (radio/writer.py REASONS).
                    "receiver": s.receiver,
                    "pinned": s.pinned,
                    "kept": s.id in self.keeper.on,
                    "written_by": writing.get(s.id),
                    "waiting": (
                        x.reason
                        if s.id in self.keeper.on
                        and s.id not in running
                        and isinstance(x := assigned.get(s.id), Waiting)
                        else None
                    ),
                    "waiting_why": why.get(s.id)
                    if s.id in self.keeper.on and s.id not in running
                    else None,
                    # No languages of its own: it translates into the home's, as they change
                    # (POST translate_to null to follow again; a list, [] included, is its own).
                    "follows_home": s.id in follows,
                    # The receiver it waits for, as the sentence names it and Radio lists it.
                    "waiting_on": waits_on.get(s.id)
                    if s.id in self.keeper.on and s.id not in running
                    else None,
                    **self._input_view(s),
                }
            )
        return out

    def _input_view(self, s: Station) -> dict[str, Any]:
        """A station on a sound input: its ``input`` (sound_input.view), and while it hears
        nothing, why, as its ``reason``."""
        if s.input is None:
            return {}
        live = self.pipeline.status()["stations"].get(s.id, {})
        view = sound_input.view(s.input, live.get("input"), let_out=s.microphone_out)
        why = live.get("error") or live.get("warning")
        return {"input": view, **({"reason": why} if view["state"] else {})}

    def defaults_view(self) -> dict[str, Any]:
        """What an add form fills a new station from: the stations file's language (None when
        it gives none), and the home's translation languages with their ``translate_state``
        (``home_language_view``)."""
        home = self.home_language_view()
        return {
            "language": self.base.defaults.get("language"),
            "translate_to": home["translate_to"],
            "translate_state": home["state"],
        }

    def _translator_id(self, s: Station) -> str | None:
        mt = self.plan.translator_for(s)
        return mt[0].id if mt else None

    def _check_translations(self, *, quiet: bool = False) -> None:
        """Find the translation languages each station's translator lacks, after anything that
        may change them (the station, its translator, the model order, a download). Never
        fatal: alerts run on the station's own words, and the rest is translated."""
        found: dict[str, list[str]] = {}
        for s in self.config.stations:
            mt = self.plan.translator_for(s) if s.translation_targets else None
            if mt is None:
                # None downloaded: said, as a missing speech model is, never left silent (a
                # translator turned off for the run, or another machine's lines, aren't).
                if s.translation_targets and self.translate and not s.remote:
                    found[s.id] = list(s.translation_targets)
                    if not quiet and self.untranslated.get(s.id) != found[s.id]:
                        log.warning("station %s: %s", s.id, _untranslated(None, found[s.id]))
                continue
            key = (mt[0].id, str(mt[1]), s.translation_targets)
            if key not in self._target_checks:  # MADLAD's list is read from its vocabulary
                self._target_checks[key] = unsupported_targets(*mt, s.translation_targets)
            if self._target_checks[key]:
                found[s.id] = self._target_checks[key]
                if not quiet and self.untranslated.get(s.id) != found[s.id]:
                    log.warning("station %s: %s", s.id, _untranslated(mt[0].id, found[s.id]))
        self.untranslated = found

    def add_station(
        self, raw: dict[str, Any], *, start: bool = False, reach: bool = True
    ) -> dict[str, Any]:
        """A station from the page: a stream URL, a feed of another Wavescribe, or a device.
        One its receiver doesn't hear where that is tuned is refused (``_check_draft``): the
        page's route moves the receiver first (``RadioService.add_station``). With ``reach``
        false it is saved all the same: a station on any receiver that none hears now waits,
        kept, and is written once one is there."""
        raw = self.station_entry(raw)
        sid = str(raw["id"])
        self._check_draft(lambda d: d.setdefault("station", []).append(raw), sid, reach=reach)
        self.settings.update(lambda d: d.setdefault("station", []).append(raw))
        self._reload()
        if start:
            self.start_station(sid)
        return next(v for v in self.stations_view() if v["id"] == sid)

    def station_entry(self, raw: dict[str, Any]) -> dict[str, Any]:
        """A station from the page as it is saved: without its empty fields, with an id from its
        name and a name from its id where it lacks one; refused when either is taken."""
        # An empty translate_to is a choice (the original words only); left out, the station
        # follows the home's languages (settings.home_languages).
        raw = {
            k: v
            for k, v in raw.items()
            if v not in (None, "", []) or (k == "translate_to" and v == [])
        }
        if "input" in raw:  # via left out: as the whole guess has it, where it is listed
            raw["input"] = sound_input.said_or_guessed(sound_input.keyed(raw["input"]))
        if "name" not in raw and "input" in raw:  # by what it is: its device's stays here
            raw["name"] = self._input_name(raw["input"])
        raw.setdefault("id", self._free_id(slug(str(raw.get("name") or raw.get("id") or ""))))
        sid = str(raw["id"])
        if any(s.id == sid for s in self.config.stations):
            raise ChangeError(f"there is already a station called {sid!r}")
        raw.setdefault("name", sid)
        self._check_name_free(str(raw["name"]))
        return raw

    def update_station(
        self, sid: str, changes: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """Change a station from the page (``change_station``): the station as it is now."""
        return self.change_station(sid, changes, kinds=kinds)[0]

    def change_station(
        self,
        sid: str,
        changes: dict[str, Any],
        *,
        kinds: Collection[str] | None = None,
        by: str = "page",
    ) -> tuple[dict[str, Any], bool]:
        """Change a station: page stations are edited in place, stations.toml ones get an
        override (``[overrides.<id>]``) and the file stays as it is. ``kinds``: the kinds of
        radio the caller may be given (None: every kind); a change that leaves the station of
        another kind, as it would be made, is refused (``not_given``) and nothing is saved.
        ``acknowledge`` is refused: a tick names no kind, so a kind of radio is confirmed by its
        own call (``confirm_listen``, the radio's ``confirm``), never by a station's change. A
        saved one (an earlier version's) is still read, and kept for its kind at the start.
        ``by``: who changes it (a token's id, or the page), as a microphone's switch undone by
        the change is logged; the answer says so beside the station as it is now."""
        self.config.get(sid)
        page = any(s.get("id") == sid for s in self.settings.get("station") or [])
        self._check_changeable(sid, changes, page)
        if page and "remote" in changes and "remote_token" not in changes:
            stored = next(s for s in self.settings.get("station") or [] if s.get("id") == sid)
            if not same_place(stored.get("remote"), changes["remote"]):
                # The token was given for the other Wavescribe: never sent to a new address.
                changes = {**changes, "remote_token": None}
        if changes.get("name"):
            self._check_name_free(str(changes["name"]), sid)
        changes, undone = self._input_kept(sid, changes)

        def mutate(d: dict[str, Any]) -> None:
            if undone:  # a microphone again: an admin's let-out or cable is undone
                d.get("microphone_out", {}).pop(sid, None)
            if page:
                entry = next(s for s in d["station"] if s.get("id") == sid)
                for k, v in changes.items():
                    if v is None:
                        entry.pop(k, None)
                    else:
                        entry[k] = v
            else:
                over = d.setdefault("overrides", {}).setdefault(sid, {})
                for k, v in changes.items():
                    if v is None:
                        over.pop(k, None)  # back to what stations.toml says
                    else:
                        over[k] = v
                self._drop_unchanged(d, sid, changes)

        try:
            heard = self._check_draft(mutate, sid)
        except ChangeError as e:  # not confirmed: of a kind the caller isn't given, refused as one
            kind = e.extra.get("privacy") if e.code == "acknowledge" else None
            if kind is not None and not kind_given(kinds, str(kind)):
                raise refused_at(None, str(kind)) from None
            raise
        if not kind_given(kinds, heard.privacy):
            raise refused_at(None, heard.privacy)
        if heard.unconfirmed and "disabled" in changes and not changes["disabled"]:
            # Off till confirmed: switching it on is confirming it, and only that asks.
            raise ChangeError(heard.unconfirmed, "acknowledge", privacy=heard.privacy)
        self._check_models(mutate, sid, changes)
        self.settings.update(mutate)
        if undone:
            event(log, "microphone_out", station=sid, out=False, cable=False, by=by)
        if "accept_invalid_certificate" in changes:  # a station opened to what it can't check
            event(
                log,
                "station_certificate",
                level=logging.WARNING,
                station=sid,
                allowed=bool(changes["accept_invalid_certificate"]),
            )
        self._reload()
        return next(v for v in self.stations_view() if v["id"] == sid), undone

    def _check_changeable(self, sid: str, changes: dict[str, Any], page: bool) -> None:
        """Refuse a change of what a station's change can't change: ``acknowledge`` (a tick
        names no kind), a field a station of its source doesn't take."""
        if "acknowledge" in changes:
            raise ChangeError(
                "A station's change confirms no kind of radio: confirm the kind by itself, then "
                "change the station. Nothing was changed."
            )
        unknown = (
            set(changes)
            - OVERRIDE_KEYS
            - ({"remote", "remote_station", "remote_token", "mw_khz"} if page else set())
        )
        if "privacy" in changes and self.config.get(sid).input is None:
            unknown.add("privacy")  # the band's on radio heard here; the sender's on a remote
        if unknown:
            raise ChangeError(f"can't change {', '.join(sorted(unknown))} here")

    def _drop_unchanged(self, d: dict[str, Any], sid: str, keys: Iterable[str]) -> None:
        """Forget the overrides among ``keys`` that leave the station as stations.toml has it
        (a language added on the page and removed again, a form that sends every field): only
        what really differs marks it "changed here". Confirmations are always kept, and a draft
        the station refuses is left for ``_check_draft`` to report."""
        overrides = d.get("overrides", {})
        over = overrides.get(sid)
        if not over:
            return
        config, errors = self._effective(d)
        if sid in errors:
            return
        wanted = config.get(sid)
        for k in [k for k in keys if k in over and k not in KEPT_OVERRIDES]:
            without = {kk: vv for kk, vv in over.items() if kk != k}
            trial = {**d, "overrides": {**overrides, sid: without}}
            if self._effective(trial)[0].get(sid) == wanted:
                over.pop(k)
        if not over:
            overrides.pop(sid)

    def _check_models(
        self, mutate: Callable[[dict[str, Any]], None], sid: str, changes: dict[str, Any]
    ) -> None:
        """Refuse model choices that can't run, before they are saved: transcribing without a
        speech model for the language, or a translator that isn't downloaded."""
        if not {"transcribe", "asr_model", "mt_model"} & set(changes):
            return
        draft = self.settings.snapshot()
        mutate(draft)
        s = self._effective(draft)[0].get(sid)
        if s.remote:
            return
        if s.transcribe and ("transcribe" in changes or changes.get("asr_model")):
            if self.plan.vad is None:
                raise ChangeError(NO_VAD)
            try:
                plan_station(self.registry, s, self.asr_model)
            except ModelError as e:  # a model that can't tell languages: code cannot_detect
                raise ChangeError(
                    f"{s.name} can't be transcribed yet: {e}", getattr(e, "code", None)
                ) from e
        if changes.get("mt_model"):
            try:
                entry, _ = self.registry.installed(str(changes["mt_model"]))
            except ModelError as e:
                raise ChangeError(str(e)) from e
            if entry.capability != "translate":
                raise ChangeError(f"{entry.id} is not a translation model")

    def delete_station(self, sid: str) -> None:
        if not any(s.get("id") == sid for s in self.settings.get("station") or []):
            if not any(s.id == sid for s in self.config.stations):
                raise NotFound(f"no station {sid!r}", "not_found")
            raise ChangeError(
                f"The station {sid!r} comes from the stations file (stations.toml), so it is "
                "removed there: edit that file, or switch the station off here.",
                "from_file",
            )
        self.stop_station(sid)

        def mutate(d: dict[str, Any]) -> None:
            d["station"] = [s for s in d.get("station", []) if s.get("id") != sid]
            d.get("overrides", {}).pop(sid, None)
            d.get("remote_privacy", {}).pop(sid, None)
            d.get("microphone_out", {}).pop(sid, None)
            d.get("pushed_by", {}).pop(sid, None)
            run = d.get("run", {})
            run["stations"] = [s for s in run.get("stations", []) if s != sid]

        self.settings.update(mutate)
        self.pipeline.forget_station(sid)
        self._reload()

    def _forget_gone_switches(self) -> None:
        """A microphone let out whose station is gone as the settings load (removed from the
        stations file by hand) is forgotten, so a new station of that id on that input starts
        kept here; so is one an admin counted as a cable whose station the stations file itself
        says is a microphone (a hand edit that says so counts, the stricter way)."""
        there = {s.id for s in self.config.stations} | set(self.config_errors)
        opened = self.settings.data.get("microphone_out") or {}
        gone = [
            sid
            for sid, entry in opened.items()
            if sid not in there
            or (isinstance(entry, dict) and entry.get("cable") and self._file_says_microphone(sid))
        ]
        if not gone:
            return

        def mutate(d: dict[str, Any]) -> None:
            for sid in gone:
                d.get("microphone_out", {}).pop(sid, None)

        self.settings.update(mutate)
        self.config, self.config_errors = self._effective(self.settings.snapshot())
        event(log, "microphone_out_forgotten", stations=gone)

    def _file_says_microphone(self, sid: str) -> bool:
        """Whether the stations file itself says station ``sid`` is heard through a microphone
        (``via = "microphone"``): the file wins each time it is read, over an admin's cable."""
        said = next((s.input for s in self.base.stations if s.id == sid), None)
        return said is not None and said.via_given and said.via == "microphone"

    def let_microphone_out(
        self, sid: str, out: bool, by: str, *, cable: bool = False
    ) -> dict[str, Any]:
        """Let what a station on a microphone writes down leave this machine (``out``), or keep
        it here again, as the person chose by this call alone: kept in [microphone_out] with
        its input, when and by whom, never with the station, so no other change sets it. With
        ``cable``, an input that sounds like a microphone counts as a cable from then on."""
        station = self.config.get(sid)
        heard_in = station.input
        if heard_in is not None and heard_in.cable_given:  # counted as a cable: may go back
            heard_in = replace(heard_in, cable_given=False)
        if heard_in is None or not heard_in.microphone:
            raise ChangeError(
                f"{station.name} isn't heard through a microphone: what it writes down leaves as "
                "its kind of radio does. Nothing was changed.",
                "not_microphone",
            )
        if cable and self._file_says_microphone(sid):  # dropped as soon as the file is read
            raise ChangeError(sound_input.FILE_SAYS, "file_says_microphone")

        def mutate(d: dict[str, Any]) -> None:
            opened = d.setdefault("microphone_out", {})
            if out:
                given = {"device": heard_in.device, "at": time.time(), "by": by}
                opened[sid] = given | ({"cable": True} if cable else {})
            else:
                opened.pop(sid, None)

        self.settings.update(mutate)
        event(log, "microphone_out", station=sid, out=out, cable=cable, by=by)
        self._reload()
        return next(v for v in self.stations_view() if v["id"] == sid)

    def start_station(self, sid: str, *, listen_only: bool = False) -> None:  # noqa: C901 - each way a start goes (terms, unavailable, paused, held, remote, a receiver's keeper) in turn
        """Start a station in its saved mode, or with ``listen_only`` just for this run: it
        plays and isn't written down until it is stopped or started again without it."""
        station = self.config.get(sid)
        refusal = self._terms_refusal(sid, listen_only=listen_only)
        if refusal is not None:
            raise ChangeError(str(refusal), "terms")
        if sid in self.unavailable and not self._waits(sid):
            why = self.unavailable[sid]
            code = {SWITCHED_OFF: "switched_off", UNCONFIRMED: "unconfirmed"}.get(why)
            extra: dict[str, Any] = {}
            if code == "unconfirmed":  # what to confirm, and where (radio/confirmations.py)
                from wavescribe.radio.confirmations import route, says

                extra = {
                    "kind": station.privacy,
                    "act": "listen",
                    "says": says(station.privacy, "listen"),
                    "confirm": route(station.privacy, "listen"),
                }
            raise ChangeError(why, code, **extra)  # the page offers to switch it on, or confirm
        if station.remote and listen_only:
            raise ChangeError(f"{station.name} is text from another Wavescribe: no audio")
        # The sets of what is on and the run list in ui.toml change under the lock, as
        # stop_station changes them: of a start and a stop at once, the later wins, whole.
        with self._lock:
            paused = self._hold([sid])
            if paused:  # saved now, started on resume
                (self.listen_only_run.add if listen_only else self.listen_only_run.discard)(sid)
                if station.sdr is not None:
                    self.keeper.on.add(sid)
                self._remember_running(sid, True)
        if paused:
            if station.sdr is not None:
                self.keeper.reconcile()  # notes whether resume starts it
            return
        held = (
            station.sdr and getattr(self, "_live", None) and self._live.holds(station.sdr.device.id)
        )
        if held:
            raise ChangeError(held)
        if station.remote:
            if listen_only:
                raise ChangeError(f"{station.name} is text from another Wavescribe: no audio")
            with self._lock:
                self._start_follower(station)
                self._remember_running(sid, True)
            return
        with self._lock:
            (self.listen_only_run.add if listen_only else self.listen_only_run.discard)(sid)
            self.keeper.on.add(sid)  # a stream still on if a page change makes it radio
            runtime = self._runtime(station)
            if station.sdr is not None:
                run = self.pipeline.tuning(sid)
                running = run is not None
                runtime = replace(runtime, sdr=run or station.sdr)  # where it is
            else:
                on = self.pipeline.status()["stations"].get(sid)
                running = on is not None and not on["stopping"]
            # On already: switched to the mode asked. A new source stops it.
            moved = running and self.pipeline.update_station(runtime)
        later: ChangeError | None = None  # refused for now, started by itself: still kept
        try:
            if station.sdr is not None and not running:  # kept: written by a receiver that
                self.keeper.reconcile()  # hears it, or waits
                if sid in self.keeper.failed:
                    why = self.keeper.failed[sid]
                    if getattr(why, "code", None) == "stopping":  # the keeper starts it then
                        raise starts_by_itself(why)
                    raise ChangeError(why)
            elif not running or moved:  # off, or still stopping: started once it has let go
                self.start_after_old_sources_end([sid])
        except ChangeError as e:
            if e.code != "stopping":
                raise
            later = e
        with self._lock:
            if sid in self.keeper.on:  # not if it was stopped meanwhile
                self._remember_running(sid, True)
        if later is not None:  # in the run list first: the next start starts it too
            raise later

    def start_after_old_sources_end(self, sids: list[str]) -> None:
        """Start these switched-on stations once their last runs have let go of their sources
        (after a stop, or a new source: ``Pipeline.update_station``). The wait is outside the
        lock, as the keeper's ``reconcile`` waits, so that a stop or any other request made
        meanwhile is answered at once. Then, under the lock, those still on and not running
        start as they are now; radio is started by the keeper. One whose old source still
        holds on is refused with code ``stopping``, in words that say it starts by itself once
        that source has ended, as the keeper then starts it. None starts once serve is stopping
        (the keeper closed or the pipeline stopped), even during the wait."""
        if not sids:
            return
        self.pipeline.join_sources(sids)
        stopping: StationStopping | None = None
        radio = False
        with self._lock:
            if self.keeper.closed or self.pipeline.stopped:
                return  # serve stopped during the wait: nothing opens now
            by_id = {s.id: s for s in self.config.stations}
            for sid in sids:
                s = by_id.get(sid)
                if s is None or s.disabled or s.remote or sid not in self.keeper.on:
                    continue  # deleted, switched off or stopped meanwhile
                if self._hold([sid]):
                    continue  # paused meanwhile: started on resume
                if s.sdr is not None:
                    radio = True
                    continue
                on = self.pipeline.status()["stations"].get(sid)
                if on is not None and not on["stopping"]:
                    continue  # started meanwhile
                try:
                    self.pipeline.add_station(self._runtime(s), wait_s=0)
                except StationStopping as e:
                    stopping = stopping or e
        if radio:
            self.keeper.reconcile()
        if stopping is not None:  # started on the keeper's thread once its old source has ended
            self.keeper.start_once_let_go(sids)
            raise starts_by_itself(stopping) from stopping

    def stop_station(self, sid: str) -> None:
        set_up = {s.id for s in self.config.stations}
        set_up |= {s.get("id") for s in self.settings.get("station") or []}  # one that broke
        if sid not in set_up and sid not in self.running():
            self.config.get(sid)  # no station by that id: says so, as start does
        # Under the keeper's lock: a reconcile under way (a move, a resume) finishes first,
        # so it can't start the station again after this stops it.
        with self._lock:
            self.listen_only_run.discard(sid)
            self.keeper.on.discard(sid)
            with self._held_lock:
                if self.paused_since is not None and sid in self._held["stations"]:
                    self._held["stations"].remove(sid)  # not started again on resume
            follower = self.followers.pop(sid, None)
            if follower is not None:
                follower.close()
            self.hub.stop_station(sid)
            self._remember_running(sid, False)
        if self.keeper.bound.get(sid) in self.keeper.covering:
            # The receiver sent to cover it may go back now: decided on the keeper's thread,
            # once the station has let go of it, not while this request waits.
            self.keeper.wake(stopped=[sid])
        elif sid in self.keeper.waiting:
            self.keeper.tidy()  # a dongle it waited for isn't tried any more

    # -- pausing -----------------------------------------------------------------------------

    def pause_view(self) -> dict[str, Any]:
        """Whether listening is paused, since when, and the stations resume starts again
        (``resumes``: empty when not paused)."""
        return {
            "paused": self.paused_since is not None,
            "since": self.paused_since,
            "resumes": self.resumes(),
        }

    def resumes(self) -> list[str]:
        """The stations resume starts again, in the order they were held; [] when not paused."""
        with self._held_lock:
            return list(self._held.get("stations", [])) if self.paused_since is not None else []

    def pause(self) -> dict[str, Any]:
        """Stop all listening (POST /api/v1/pause): every station, band watch and remote station,
        the receivers tuned by hand and the receivers' spectrum watches, a scan, and internet
        addresses being heard before they are kept (trials.py). Every receiver is let go; the
        models stay loaded, and the page, history, search and Ask keep working. Nothing of it
        is saved: what was set to run is still what the next serve starts. Pausing again
        changes nothing."""
        with self._pause_lock:
            if self.paused_since is None:
                t0 = time.monotonic()
                self.pipeline.keep_models = True
                # Under the keeper's lock: a reconcile under way finishes first (what it starts
                # is let go below), and none after starts anything.
                with self._lock, self._held_lock:
                    self.paused_since = time.time()
                    self._held = {"stations": [], "monitors": [], "live": []}
                if getattr(self, "_views", None) is not None:  # none opens again till resume
                    self._views.close_all()
                if getattr(self, "_ear", None) is not None:  # nothing plays; none till resume
                    self._ear.pause()
                if getattr(self, "_trials", None) is not None:
                    self._trials.pause()
                self._let_go()
                event(
                    log,
                    "paused",
                    stations=len(self._held["stations"]),
                    ms=round((time.monotonic() - t0) * 1000),
                )
        self.hub.publish("status", self.hub.status())
        return self.pause_view()

    def resume(self, *, room: bool = True) -> dict[str, Any]:
        """Start again what pause stopped, with the page's changes made meanwhile (POST
        /api/v1/resume). Resuming when not paused changes nothing. Without ``room`` (resumed
        from another machine, or below admin), a station on a microphone kept here stays
        stopped."""
        with self._pause_lock:
            if self.paused_since is not None:
                t0 = time.monotonic()
                with self._held_lock:
                    held = self._held
                    self.paused_since, self._held = None, {}
                if not room:
                    kept = {s.id for s in self.config.stations if sound_input.stays_here(s)}
                    held = {**held, "stations": [s for s in held["stations"] if s not in kept]}
                self.pipeline.keep_models = False
                self._take_up(held)
                event(
                    log,
                    "resumed",
                    stations=len(held["stations"]),
                    ms=round((time.monotonic() - t0) * 1000),
                )
        self.hub.publish("status", self.hub.status())
        return self.pause_view()

    def _hold(
        self, stations: Iterable[str] = (), monitor: str | None = None, *, on: bool = True
    ) -> bool:
        """While paused, what would start now waits for resume (``on``; else it no longer
        does). False when not paused: the caller starts or stops it itself."""
        with self._held_lock:
            if self.paused_since is None:
                return False
            for sid in stations:
                if sid not in self._held["stations"]:
                    self._held["stations"].append(sid)
            monitors = self._held["monitors"]
            if monitor is not None and on and monitor not in monitors:
                monitors.append(monitor)
            elif monitor is not None and not on and monitor in monitors:
                monitors.remove(monitor)
            return True

    def hold_for_resume(self, paused: dict[str, Any]) -> bool:
        """What a scan or the hand tuner stopped on a receiver, to start again when it ends
        (``RadioService._pause``): while paused, it waits for resume instead (True)."""
        monitor = paused.get("device") if paused.get("monitor") else None
        return self._hold(paused.get("stations", []), monitor)

    def hold_monitor(self, device_id: str, on: bool) -> bool:
        """A receiver's spectrum watch switched on or off: while paused, from resume on."""
        return self._hold(monitor=device_id, on=on)

    def _let_go(self) -> None:
        from wavescribe.admin import monitor, watched
        from wavescribe.sources import sdr

        radio = getattr(self, "_radio", None)
        if radio is not None:  # what it paused for itself comes back through hold_for_resume
            radio.cancel_scan()
            radio.cancel_look()
            radio.wait_scan(10.0)
            radio.wait_look(10.0)
        live = getattr(self, "_live", None)
        if live is not None:
            for device_id in live.open_ids():
                tuned = live.tuned(device_id)
                carried = live.close(device_id, resume=False) or {}
                self._held["live"].append({"device": device_id, "tune": tuned, "carried": carried})
        for device_id in watched():  # one still opening closes itself once open
            monitor(self, device_id, False, force=True)
            self._hold(monitor=device_id)
        self.keeper.let_go()  # no dongle that can't run is tried while paused
        running = list(self.pipeline.status()["stations"])
        followed = [sid for sid, f in self.followers.items() if not f.closed]
        for sid in followed:
            self.followers.pop(sid).close()
        for sid in running:
            self.hub.stop_station(sid)
        self.pipeline.join_sources(running, 10.0)
        deadline = time.time() + 5
        for d in self.config.devices:
            while not sdr.forget_device(d.serial) and time.time() < deadline:
                time.sleep(0.05)
        self._hold([*running, *followed])

    def _take_up(self, held: dict[str, Any]) -> None:
        from wavescribe.admin import AdminError, monitor

        live = getattr(self, "_live", None)
        for entry in held["live"]:
            try:
                live.tune(entry["device"], entry["tune"])
            except (Refusal, ValueError, OSError) as e:
                log.warning("resume: receiver %s not tuned by hand again: %s", entry["device"], e)
                carried = entry["carried"]
                held["stations"] += [
                    s for s in carried.get("stations", []) if s not in held["stations"]
                ]
                if carried.get("monitor") and entry["device"] not in held["monitors"]:
                    held["monitors"].append(entry["device"])
            else:
                if entry["carried"]:
                    live.carry(entry["device"], entry["carried"])  # back when listening ends
        for device_id in held["monitors"]:
            with contextlib.suppress(AdminError):
                monitor(self, device_id, True)
        here = {s.id for s in self.config.stations}
        for sid in held["stations"]:
            if sid not in here or sid in self.running():
                continue
            if sid in self.unavailable and not self._waits(sid):  # switched off meanwhile
                self.stop_station(sid)
                continue
            try:
                self.start_station(sid, listen_only=sid in self.listen_only_run)
            except (Refusal, ValueError) as e:
                log.warning("resume: %s not started again: %s", sid, e)
        self.keeper.reconcile()  # kept stations a receiver came to meanwhile

    def _remember_running(self, sid: str, on: bool) -> None:
        def mutate(d: dict[str, Any]) -> None:
            run = d.setdefault("run", {})
            ids = [s for s in run.get("stations", []) if s != sid]
            run["stations"] = [*ids, sid] if on else ids

        self.settings.update(mutate)

    def _check_name_free(self, name: str, sid: str | None = None) -> None:
        """Refuse a name another station has (ignoring case and spaces at its ends): alerts, the
        page and the agent tools tell stations apart by name."""
        key = name.strip().casefold()
        if any(s.name.strip().casefold() == key for s in self.config.stations if s.id != sid):
            raise ChangeError(
                f"there is already a station called {name.strip()!r}: give this one another name"
            )

    def _input_kept(self, sid: str, changes: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """``changes`` with its ``input`` as it is saved, and whether that undoes an admin's
        let-out or cable (``_undoes_let_out``)."""
        out = self._input_as_saved(sid, changes)
        return out, self._undoes_let_out(sid, out)

    def _input_as_saved(self, sid: str, changes: dict[str, Any]) -> dict[str, Any]:
        """``changes`` with its ``input`` as it is saved: one that gives ``via`` alone made whole
        from the station's input, by its name and key (how its via is said after it was
        guessed), with nothing else beside it (``input_device``); a whole one with its key kept
        only where it names that input (``sound_input.keyed``)."""
        given = changes.get("input")
        if given is None:
            return changes
        if not isinstance(given, dict) or "device" in given:
            return {**changes, "input": sound_input.keyed(given)}
        now = self.config.get(sid).input
        if now is None:
            raise ChangeError(
                "Only a station on a sound input is heard by cable or microphone. Nothing was "
                "changed.",
                "not_input",
            )
        if set(given) != {"via"}:
            raise ChangeError(
                "A change of a station's input names its device, or gives via alone. Nothing was "
                "changed.",
                "input_device",
            )
        return {**changes, "input": {**now.table(), "via": given["via"]}}

    def _undoes_let_out(self, sid: str, changes: dict[str, Any]) -> bool:
        """Whether a change makes a station's input a microphone while [microphone_out] has it
        let out or counted as a cable by an admin: then that is undone, the stricter way, so
        what it hears is a microphone's again (its sound not kept, its words here until let
        out)."""
        if "input" not in changes or sid not in (self.settings.get("microphone_out") or {}):
            return False
        try:
            return sound_input.parse(changes["input"]).microphone
        except ValueError:
            return False

    def _check_input(self, config: StationsConfig, station: Station, prev: Station | None) -> None:
        """A station's input as a change gives it: one input is one station, and one said to
        be a cable that sounds like a microphone is refused (``microphone_guessed``): only an
        admin's own call counts it as a cable."""
        heard_in = station.input
        if heard_in is None:
            return
        if other := sound_input.taken_by(config.stations, station.id, heard_in.device):
            raise ChangeError(sound_input.taken_says(other), "input_taken")
        changed = prev is None or prev.input is None or prev.input.table() != heard_in.table()
        if changed and sound_input.sounds_like_microphone(heard_in):
            raise ChangeError(sound_input.GUESSED_SAYS, "microphone_guessed")

    def _input_name(self, given: object) -> str | None:
        """A name for a new station on the input ``given``, by what it is (``Microphone``,
        ``Microphone 2``…), never its device's name; None for an input that can't be read,
        which the station's checks refuse."""
        try:
            base = sound_input.default_name(sound_input.parse(given))
        except ValueError:
            return None
        taken = {s.name.strip().casefold() for s in self.config.stations}
        name, n = base, 2
        while name.casefold() in taken:
            name, n = f"{base} {n}", n + 1
        return name

    def _free_id(self, base: str) -> str:
        from wavescribe.config import EAR_ID

        ids = {s.id for s in self.config.stations} | {EAR_ID}
        if base not in ids:
            return base
        n = 2
        while f"{base}-{n}" in ids:
            n += 1
        return f"{base}-{n}"

    def _spell_never(self) -> None:
        """A kind's ``text_days`` of 0 in config/ui.toml, as an earlier version wrote "never",
        written "never" (radio/bandplan.py ``spell_never``): nothing kept changes."""
        from wavescribe.radio.bandplan import spell_never

        if spell_never(self.settings.snapshot()):
            self.settings.update(spell_never)
            log.info(
                'radio rules: text days of 0 in the page\'s settings are written "never" '
                "now, which is what they meant"
            )

    def _spell_retention(self) -> None:
        """An earlier version's ``[retention]`` 0s in config/ui.toml written as what they meant
        (retention.py ``spell``): ``audio_days`` "never", ``text_days`` "keep". Nothing kept
        changes."""
        from wavescribe.retention import spell

        if spell(self.settings.snapshot()):
            self.settings.update(spell)
            log.info(
                'retention: 0 days in the page\'s settings are written "never" (speech '
                'audio) and "keep" (text) now, which is what they meant'
            )

    def _migrate_confirmations(self) -> None:
        """From an earlier version, once: confirmations given per station, or for looking
        around, become the kind's ``listen`` (radio/confirmations.py), and the log names the
        kinds carried over, when there are any (a new home has none, and says nothing)."""
        from wavescribe.radio import confirmations
        from wavescribe.settings import earlier_acknowledgements

        # A stations file's own acknowledgements and policies count as the page's did.
        base, policies = earlier_acknowledgements(self.base), self.base.radio_policies
        draft = self.settings.snapshot()
        if confirmations.migrate(draft, [], policies):
            self.settings.update(lambda d: confirmations.migrate(d, base, policies))
            if carried := confirmations.carried(self.settings.snapshot()):
                log.info(
                    "radio confirmations: from an earlier version, listening is confirmed for "
                    "%s, each confirmed on a station or for looking around then",
                    ", ".join(carried),
                )

    def confirm_listen(self, kind: str, by: str) -> None:
        """The person confirmed, as they did something, that they may listen to ``kind`` where
        they are: kept for the kind (radio/confirmations.py)."""
        from wavescribe.radio import confirmations

        if confirmations.asks(kind, "listen") and not self.policies.now().confirmed(kind, "listen"):
            self.policies.record(self.settings.update, kind, "listen", by)

    def _loaded(self) -> None:
        """What the page settings hold of stations, as each load of them leaves it: their
        confirmations kept by kind, and the switch of a microphone whose station is gone
        forgotten."""
        self._pin_acknowledgements()
        self._forget_gone_switches()

    def _pin_acknowledgements(self) -> None:
        """A reception confirmation saved on a page station or override (``acknowledge``: true,
        sent that way, or the classes an earlier version kept there) is kept for its kind
        instead (radio/confirmations.py), and taken off the station: taking the kind's back then
        switches every such station off."""
        heard = {
            s.id: s.privacy
            for s in self.config.stations
            if s.sdr is not None and s.id not in self.config_errors
        }

        def entries(d: dict[str, Any]) -> list[tuple[Any, dict[str, Any]]]:
            return [(e.get("id"), e) for e in d.get("station", [])] + list(
                d.get("overrides", {}).items()
            )

        saved = [
            (sid, e["acknowledge"])
            for sid, e in entries(self.settings.snapshot())
            if "acknowledge" in e
        ]
        if not saved:
            return
        for sid, ack in saved:
            if ack is True and sid in heard:
                self.confirm_listen(heard[sid], "page")

        def mutate(d: dict[str, Any]) -> None:
            for _, e in entries(d):
                e.pop("acknowledge", None)

        self.settings.update(mutate)

    def _check_draft(
        self, mutate: Callable[[dict[str, Any]], None], sid: str, *, reach: bool = True
    ) -> Station:
        """The station as the change would leave it, or why the change can't be made. A change
        that tunes it where its receiver doesn't hear it is refused with what to do (unless
        ``reach`` is false: the caller moves the receiver): a station its receiver was moved
        away from takes other changes (a name, a language) as before."""
        draft = self.settings.snapshot()
        mutate(draft)
        config, errors = self._effective(draft)
        if sid in errors:
            raise ChangeError.of(errors[sid])
        bad = {k: v for k, v in errors.items() if k.startswith("device:")}
        if bad:
            raise ChangeError(next(iter(bad.values())))
        station = config.get(sid)
        prev = next((s for s in self.config.stations if s.id == sid), None)
        self._check_input(config, station, prev)
        moved = prev is None or not prev.out_of_reach or prev.sdr != station.sdr
        if reach and station.out_of_reach and moved and not station.disabled:
            raise ChangeError(station.out_of_reach, "out_of_reach")
        return station

    def _replan(self, s: Station, prev: Station | None) -> tuple[ModelEntry, Path] | None:
        """Plan one station's models after a change; returns its ASR model, or None when it
        isn't transcribed here (remote, listen only) or has no usable model yet (then it plays
        without text and ``self.listen_only`` says why)."""
        sid = s.id
        if s.remote or not s.transcribe:
            self.plan.asr.pop(sid, None)
            self.plan.mt_station.pop(sid, None)
            self.listen_only.pop(sid, None)
            if self.unavailable.get(sid) and not s.disabled:
                del self.unavailable[sid]  # _mark_unavailable puts back what still applies
            return None
        planned = self.plan.asr.get(sid)
        if (
            planned is None
            or prev is None
            # languages: the model for language "auto" must know each of them
            or (prev.language, prev.languages, prev.asr_model)
            != (s.language, s.languages, s.asr_model)
        ):
            planned = None
            if self.plan.vad is None:
                self.listen_only[sid] = _plays_meanwhile(NO_VAD)
            else:
                try:
                    planned = plan_station(self.registry, s, self.asr_model)
                    self.listen_only.pop(sid, None)
                except ModelError as e:
                    self.listen_only[sid] = _plays_meanwhile(str(e))
            if planned is None:
                self.plan.asr.pop(sid, None)
            else:
                self.plan.asr[sid] = planned
        if s.mt_model and self.translate and not self.mt_model:
            if prev is None or prev.mt_model != s.mt_model or sid not in self.plan.mt_station:
                try:
                    self.plan.mt_station[sid] = self.registry.installed(s.mt_model)
                except ModelError as e:
                    log.warning("station %s keeps the shared translator: %s", sid, e)
                    self.plan.mt_station.pop(sid, None)
        else:
            self.plan.mt_station.pop(sid, None)
        return planned

    def models_changed(self, model_id: str | None = None) -> None:
        """A model was downloaded: use it where it was missing (the speech detector, the
        music gate, the translator, stations waiting for a model for their language)."""
        restarted: list[str] = []
        with self._lock:
            if self.plan.vad is None:
                with contextlib.suppress(ModelError):
                    self.plan.vad = self.registry.resolve("vad")
            if self.plan.gate is None and self.use_gate:
                with contextlib.suppress(ModelError):
                    self.plan.gate = self.registry.resolve("gate")
            if self.plan.mt is None and self.translate:
                with contextlib.suppress(ModelError):
                    mt = (
                        self.registry.installed(self.mt_model)
                        if self.mt_model
                        else self.registry.resolve("translate")
                    )
                    self.pipeline.set_translator(mt)
            elif self._writer_arrived(model_id):
                # The model that writes, downloaded while the run translates with one that only
                # translates (Summary and Ask offered it in place): it takes over, as a restart
                # would choose it, and Summary, Ask and the rules in words have it at once.
                self.pipeline.set_translator(self.registry.resolve("translate"))
            for s in self.config.stations:
                if s.disabled or (s.id not in self.unavailable and s.id not in self.listen_only):
                    continue
                waiting = s.id in self.listen_only
                self.plan.asr.pop(s.id, None)  # plan it afresh
                planned = self._replan(s, None)
                if waiting and planned is not None and s.id in self.running():
                    # It plays already: now with text (unless it was started listen-only).
                    moved = self.pipeline.update_station(self._runtime(s), planned)
                    if moved:  # a new source: started again once the old has let go
                        restarted.append(s.id)
            self._check_translations()
            self._mark_unavailable()
        event(log, "models_changed", model=model_id, waiting=len(self.listen_only))
        self.start_after_old_sources_end(restarted)

    def _writer_arrived(self, model_id: str | None) -> bool:
        """Whether ``model_id``, just downloaded, is the model that writes (an LLM) and now
        first in the translators' order, while this run translates with one that doesn't write
        and wasn't chosen for the whole run (``--translator``)."""
        mt = self.plan.mt
        if not model_id or not self.translate or self.mt_model or mt is None:
            return False
        if backends.writes(mt[0].backend):
            return False
        try:
            first = self.registry.resolve("translate")[0]
        except ModelError:
            return False
        return first.id == model_id and backends.writes(first.backend)

    def models_removed(self, model_id: str) -> None:
        """A model was removed: nothing plans to use it any more. The speech detector, the
        music filter and the translator move to the next installed model in their order, or to
        none; stations that were to use it are planned afresh (another model, or none: then
        they play without text, and say what to download)."""
        with self._lock:
            plan = self.plan

            def gone(item: tuple[ModelEntry, Path] | None) -> bool:
                return item is not None and item[0].id == model_id

            def next_one(capability: str) -> tuple[ModelEntry, Path] | None:
                with contextlib.suppress(ModelError):
                    return self.registry.resolve(capability)
                return None

            if gone(plan.vad):
                plan.vad = next_one("vad")
            if gone(plan.gate):
                plan.gate = next_one("gate") if self.use_gate else None
            if gone(plan.mt):
                mt = None
                if self.translate:
                    with contextlib.suppress(ModelError):
                        mt = (
                            self.registry.installed(self.mt_model)
                            if self.mt_model
                            else self.registry.resolve("translate")
                        )
                self.pipeline.set_translator(mt)
            for sid in [sid for sid, item in plan.mt_station.items() if gone(item)]:
                del plan.mt_station[sid]  # it takes the shared translator
            if plan.recheck is not None:
                plan.recheck.forget()
            for s in self.config.stations:
                if s.remote or not s.transcribe:
                    continue
                if plan.vad is not None and not gone(plan.asr.get(s.id)):
                    continue
                plan.asr.pop(s.id, None)
                self._replan(s, None)
            self._check_translations()
            self._mark_unavailable()
        event(log, "models_changed", model=model_id, removed=True, waiting=len(self.listen_only))

    def _reload(self) -> None:
        """Lay the settings over stations.toml again and apply the difference."""
        self._start_changed(self._apply_settings())

    def _apply_settings(self) -> list[str]:
        """The first half of ``_reload``, under the lock: the settings laid over stations.toml
        again, and what changed in place. Returns the stations to start again on a new source
        once the old one has let go, which ``_start_changed`` does after the lock."""
        restarted: list[str] = []  # a new source: started again once the old has let go
        with self._lock:
            old = {s.id: s for s in self.config.stations}
            self.config, self.config_errors = self._effective(self.settings.snapshot())
            self._loaded()
            apply_radio_policies(self.base, self.settings.snapshot(), self.policies)
            new = {s.id: s for s in self.config.stations}
            running = self.running()
            for sid, s in new.items():
                prev = old.get(sid)
                planned = self._replan(s, prev)
                if prev is not None and prev != s:
                    if s.disabled:
                        self.stop_station(sid) if sid in running else None
                    elif not s.remote:  # without a model for it, it goes on without text
                        # Where a radio station is heard is the keeper's (below): the rest
                        # changes in place, and a stream that became radio stops for it.
                        run = self.pipeline.tuning(sid)
                        if s.sdr is not None and run is None and sid in running:
                            # The keeper waits for it to end, without the lock, then starts it.
                            self.pipeline.remove_station(sid)
                        else:
                            runtime = self._runtime(s)
                            if s.sdr is not None and run is not None:
                                runtime = replace(runtime, sdr=run)
                            if self.pipeline.update_station(runtime, planned):
                                restarted.append(sid)
                    else:
                        follower = self.followers.get(sid)
                        if follower is not None:
                            follower.station = s
            for sid in set(old) - set(new):
                self.plan.asr.pop(sid, None)
                self.plan.mt_station.pop(sid, None)
                self.unavailable.pop(sid, None)
                self.listen_only.pop(sid, None)
            self._check_translations()
            self._mark_unavailable()
            self._publish_config()
            if self.store is not None:
                for sid in set(new) - set(old):
                    self.store.add_station(new[sid])
            self.keeper.on &= set(new)
        return restarted

    def _start_changed(self, restarted: list[str]) -> None:
        """The second half of ``_reload``, never under the lock: the keeper lets go of it while
        what it stopped ends, and ``restarted`` waits for its old sources the same way."""
        self.keeper.reconcile()  # what a moved receiver or a changed station starts or stops
        self.start_after_old_sources_end(restarted)

    def _publish_config(self) -> None:
        """Tell those who hold the stations what they are now."""
        if getattr(self, "hub", None) is None:  # still starting
            return
        self.hub.config = self.config
        self.hub.unavailable = self.unavailable
        if getattr(self, "asker", None) is not None:
            self.asker.stations = {s.id: s for s in self.config.stations}
        if getattr(self, "alerter", None) is not None:
            self.alerter.station_names = {s.id: s.name for s in self.config.stations}

    # -- remote stations ----------------------------------------------------------------------

    def _start_follower(self, station: Station) -> None:
        from wavescribe.remote import MAX_EVENT_AGE_S, SENDER_CLOCK_DRIFT_S, RemoteFollower

        if station.remote == "push":
            return  # pushed to us: nothing to connect to
        if station.id in self.followers and not self.followers[station.id].closed:
            return
        # Catch up from just after the last utterance stored for it, or the last hour when it
        # is new here; never from further back than an utterance may be and still be taken.
        now = time.time()
        since, stored = now - 3600, []
        if self.store is not None:
            last = self.store.last_heard().get(station.id)
            if last is not None:
                since = min(max(last + 0.01, now - MAX_EVENT_AGE_S), now)
                # Times stored from a sender whose clock runs fast are ours, up to this far
                # behind its own: what it replays of these is skipped (RemoteFollower).
                recent = self.store.between(
                    last - SENDER_CLOCK_DRIFT_S, last, station_ids=[station.id]
                )
                stored = [(u["text"], u["duration"]) for u in recent]
        self.followers[station.id] = RemoteFollower(
            station, self._take_followed, since=since, stored=stored, node_id=self.node_id()
        )

    def _take_followed(self, result: Result) -> None:
        # The class first: outputs and viewers on other machines ask the station for it.
        if self._keep_classes({result.station.id: result.station.privacy}):
            self._reload()
        self.pipeline.ingest(result)

    def _keep_classes(
        self,
        said: dict[str, str],
        new: Iterable[dict[str, Any]] = (),
        senders: dict[str, str] | None = None,
    ) -> bool:
        """Keep the privacy class another machine gave its stations (``said``, by our id),
        where it isn't the one they have, and add the stations a push brought (``new``), with
        the push token that made each (``senders``): one write of ui.toml for all. Everything
        that asks whether a station's text may be shown to other machines or sent on reads
        the class from the station. True when ui.toml was written: the config is then laid
        again (``_reload``)."""
        from wavescribe.remote import held_as

        new = list(new)
        with self._lock:
            have = {s.id: s for s in self.config.stations}
            noted = self.settings.get("remote_privacy") or {}
            # Kept when it changes how the station is handled, or what its sender says (a
            # stricter class in the station's config may cover that, until the config changes).
            changed = {
                sid: cls
                for sid, cls in said.items()
                if sid not in have
                or have[sid].privacy != held_as(cls, have[sid])
                or noted.get(sid, cls) != cls
            }
            if not changed and not new:
                return False

            def mutate(d: dict[str, Any]) -> None:
                d.setdefault("station", []).extend(new)
                d.setdefault("remote_privacy", {}).update(changed)
                d.setdefault("pushed_by", {}).update(senders or {})

            self.settings.update(mutate)
        return True

    def remote_status(self) -> dict[str, dict[str, Any]]:
        out = {sid: f.status() for sid, f in list(self.followers.items()) if not f.closed}
        now = time.time()
        for sid, t in list(self._pushed.items()):  # ingest adds to it from other threads
            out[sid] = {
                "connected": now - t < 120,
                "reconnects": 0,
                "pushed": True,
                "last_data_age": round(now - t, 1),
                "in_speech": False,
                "music": False,
                "quiet_s": round(now - t),
                "level": 0,
                "stopping": False,
            }
        return out

    def ingest(self, batch: dict[str, Any], *, sender: str | None = None) -> dict[str, int]:  # noqa: C901 - every refusal a pushed batch can meet, each with its own code
        """Events pushed by another Wavescribe (its output pointed at our /feed/v1/ingest):
        each of its stations becomes a station here, created on first sight.

        A push token reaches only the stations pushing made. An event whose id here belongs to
        any other station is refused, as is one that would take the pushed stations past their
        caps, or whose values don't check out (``read_utterance``). A batch of which nothing is
        kept because another push token made its stations is refused whole, code
        ``other_token``, with the counts. An event marked ``test`` (the sender's Test button)
        is checked the same way, the station's owner and the caps included, and never kept: no
        station, no text. Returns how many events were taken and how many were refused, and
        how many tests passed when there were any.

        ``sender`` is the id of the push token the batch came with. Each station it makes
        keeps it (``[pushed_by]``): only that token writes into it after, whatever name its
        batches give their machine, and gives it a class, and the cap per sender counts the
        stations that token made. A station made before senders were kept takes any token's
        events but never the class they give it, and counts for the machine whose name it
        carries, as without a sender. The class such an event gives holds its own line only
        when it is stricter than the station's: never looser. No ``sender`` (a caller in this
        process, never the feed) is taken at its word."""
        from wavescribe.remote import MAX_NAME_CHARS, BadEvent, read_utterance, to_result

        if not isinstance(batch, dict):
            raise ChangeError("expected a JSON event or batch")
        events = batch.get("events") if batch.get("type") == "batch" else [batch]
        if not isinstance(events, list):
            raise ChangeError("a batch carries an events list")
        machine = batch.get("node")
        name = machine.get("name") if isinstance(machine, dict) else None
        node = slug(name[:MAX_NAME_CHARS] if isinstance(name, str) and name else "remote")
        refused: Counter[str] = Counter()
        me = self.node_id()
        if len(events) > MAX_BATCH_EVENTS:
            refused["too many events in one batch"] = len(events) - MAX_BATCH_EVENTS
        wanted: list[tuple[Heard, str]] = []
        tests = [ev for ev in events[:MAX_BATCH_EVENTS] if isinstance(ev, dict) and ev.get("test")]
        tested = 0
        with self._lock:  # one batch at a time decides which stations exist
            made = {s.id: s.remote_station for s in self.config.stations if s.remote == "push"}
            classes = {s.id: s.privacy for s in self.config.stations if s.remote == "push"}
            saved = {s.get("id") for s in self.settings.get("station") or []}
            others = ({s.id for s in self.config.stations} | saved) - set(made)
            live = {str(t.get("id")) for t in self.settings.get("feed_token") or []}
            senders = {
                s: t for s, t in (self.settings.get("pushed_by") or {}).items() if t in live
            }  # a token deleted before deleting freed its stations owns nothing

            def counted(sid: str) -> bool:  # toward this sender's cap
                if sender is not None and sid in senders:
                    return senders[sid] == sender
                return sid.startswith((f"{node}-", f"{_push_node(node)}-"))

            from_node = sum(counted(sid) for sid in made)
            new: list[dict[str, Any]] = []
            made_now: set[str] = set()  # made by this batch: its sender's
            said: dict[str, str] = {}  # the class each station's latest event gave it
            for ev in events[:MAX_BATCH_EVENTS]:
                if not isinstance(ev, dict) or ev.get("type") != "utterance":
                    continue
                if not ev.get("text"):
                    continue  # nothing was heard
                try:
                    heard = read_utterance(ev)
                except BadEvent as e:
                    refused[str(e)] += 1
                    continue
                if why := heard.refused_by(me):
                    refused[why] += 1  # an echo of what this machine passed on
                    continue
                remote_id = slug(heard.station_id)
                sid = push_id(node, remote_id)
                legacy = f"{node}-{remote_id}"[:PUSH_ID_CHARS]  # cut short, before the hash
                if made.get(legacy) == remote_id:
                    sid = legacy  # made that way earlier: its text stays in one station
                if sid in others or made.get(sid, remote_id) != remote_id:
                    refused["the id belongs to another station here"] += 1
                    continue
                if sender is not None and senders.get(sid, sender) != sender:
                    refused[OTHER_TOKEN] += 1
                    continue
                if sid not in made and (
                    from_node >= MAX_PUSH_STATIONS_PER_NODE or len(made) >= MAX_PUSH_STATIONS
                ):
                    refused["too many pushed stations"] += 1
                    continue
                if ev.get("test"):  # it would have been taken, as a real push is: no more
                    tested += 1
                    continue
                if sid not in made:
                    new.append(
                        {
                            "id": sid,
                            "name": f"{heard.station_name or remote_id} ({node})",
                            "language": heard.station_language or heard.language or "und",
                            "remote": "push",
                            "remote_station": remote_id,
                        }
                    )
                    made[sid] = remote_id
                    made_now.add(sid)
                    from_node += 1
                # The class only from the token that made the station: one made before senders
                # were kept takes any token's events, never the class they give it. Their line
                # keeps a stricter class they give, never a looser one than the station's.
                mine = sender is None or sid in made_now or senders.get(sid) == sender
                if heard.privacy is not None and mine:
                    said[sid] = heard.privacy
                elif heard.privacy and stricter_kind(heard.privacy, classes[sid]) == classes[sid]:
                    heard = replace(heard, privacy=None)  # its words go by the station's class
                self._upstream[sid] = heard.path
                wanted.append((heard, sid))
            unmade = self._unmakeable(new) if new else set()
            if unmade:
                refused["its station can't be made here"] = sum(s in unmade for _, s in wanted)
            kept = [e for e in new if e["id"] not in unmade]
            wrote = self._keep_classes(
                {sid: cls for sid, cls in said.items() if sid not in unmade},
                kept,
                {e["id"]: sender for e in kept} if sender is not None else None,
            )
            restarted = self._apply_settings() if wrote else []  # the next batch sees them
            known = {s.id: s for s in self.config.stations}
        if wrote:  # after the lock: what changed may wait for a source to let go
            try:
                self._start_changed(restarted)
            except ChangeError as e:  # a station laid with it still lets go: the batch stands
                event(log, "push_restart_refused", level=logging.WARNING, error=str(e))
        taken = 0
        for heard, sid in wanted:
            station = known.get(sid)
            if station is None or station.disabled:
                continue
            self._pushed[sid] = time.time()
            self.pipeline.ingest(to_result(heard, station))
            taken += 1
        if refused:
            event(
                log,
                "ingest_refused",
                level=logging.WARNING,
                node=node,
                taken=taken,
                refused=dict(refused),
            )
        counts = {"accepted": taken, "rejected": sum(refused.values())}
        if not wanted and not tested and refused[OTHER_TOKEN]:  # none kept: not the token
            raise ChangeError(
                "Another push token made these stations: nothing from this push was kept. Push "
                "with the token that made them, or delete that token on this machine to free them.",
                "other_token",
                **counts,
            )
        return {**counts, "test": tested} if tests else counts

    def _unmakeable(self, entries: list[dict[str, Any]]) -> set[str]:
        """The ids of the stations a push brought that the config refuses. They are built
        the way the page's stations are, and one that doesn't build must not reach ui.toml."""
        draft = self.settings.snapshot()
        draft.setdefault("station", []).extend(entries)
        _, errors = self._effective(draft)
        return {e["id"] for e in entries if e["id"] in errors}

    # -- retention ---------------------------------------------------------------------------

    def _apply_retention(self, r: dict[str, Any]) -> None:
        """``r`` as config/ui.toml keeps it ("never", "keep" or days) into effect in the store,
        which holds 0 for both words (retention.py ``stored``)."""
        if self.store is None:
            return
        from wavescribe.retention import stored

        days = stored(r)
        self.store.set_retention(
            audio_days=days.get("audio_days"),
            audio_max_gb=days.get("audio_max_gb"),
            text_days=days.get("text_days"),
        )

    def recheck_view(self) -> dict[str, Any]:
        """Whisper's second opinion on lines heard in another language (asr/recheck.py): ``on``,
        ``model``, the installed Whisper that does it for a station written down here (null:
        none, so nothing is re-checked even when on), and since the start ``replaced``,
        ``kept`` and ``skipped`` lines and the re-checks ``waiting`` now."""
        recheck = self.plan.recheck
        model = None
        if recheck is not None:
            for s in self.config.stations:
                planned = self.plan.asr.get(s.id)
                if planned is None or s.remote or not s.transcribe:
                    continue
                found = recheck.whisper_for(s, planned[0])
                if found is not None:
                    model = found[0].id
                    break
        counts = recheck.status() if recheck is not None else {}
        view: dict[str, Any] = {"on": recheck_wanted(self.settings.snapshot()), "model": model}
        view.update({k: counts.get(k, 0) for k in ("waiting", "replaced", "kept", "skipped")})
        return view

    def set_recheck(self, on: bool) -> dict[str, Any]:
        """Switch the re-check on or off, from the next flagged line; saved in config/ui.toml
        (``[asr] recheck = false`` when off). Switched off, a Whisper loaded for it is let go
        like any idle speech model, within some minutes."""

        def mutate(d: dict[str, Any]) -> None:
            asr = d.setdefault("asr", {})
            if on:
                asr.pop("recheck", None)  # the default: nothing to keep
            else:
                asr["recheck"] = False

        self.settings.update(mutate)
        if self.plan.recheck is not None:
            self.plan.recheck.on = on
        event(log, "recheck_switched", on=on)
        return self.recheck_view()

    def set_retention(self, changes: dict[str, Any]) -> dict[str, Any]:
        """How long things are kept, as the page and the API change it: ``audio_days`` days or
        "never", ``text_days`` days or "keep", ``audio_max_gb``; one left out or null stays as
        it is. 0 days is refused with nothing changed (retention.py ``given``)."""
        from wavescribe.retention import audio_on, given

        if self.store is None:
            raise ChangeError(no_store("how long things are kept can't be set"), "no_store")
        clean: dict[str, float | str] = {}
        for key in ("audio_days", "audio_max_gb", "text_days"):
            if key in changes and changes[key] is not None:
                try:
                    clean[key] = given(key, changes[key])
                except ValueError as e:
                    raise ChangeError(str(e)) from None
        if self.store.archive is None and audio_on(clean.get("audio_days", 0)):
            raise ChangeError(self._audio_off() or "recording is off for this run", "audio_off")
        self.settings.update(lambda d: d.setdefault("retention", {}).update(clean))
        self._apply_retention(clean)
        return self.retention_view()

    def retention_view(self) -> dict[str, Any]:
        """How long things are kept (``Store.retention``, written as retention.py ``view``
        does: speech audio days or "never", null when this run records none; text days or
        "keep"), and ``audio_off``: why recording can't be switched on here and how to have it,
        when Wavescribe was started with it off (null: the page switches it)."""
        if self.store is None:
            return {}
        from wavescribe.retention import view

        return {**view(self.store.retention()), "audio_off": self._audio_off()}

    def _audio_off(self) -> str | None:
        option = getattr(self.store, "audio_off", None) if self.store is not None else None
        if option is None or self.store is None or self.store.archive is not None:
            return None
        return (
            f"Recording was switched off when Wavescribe started ({option}), so it can't be "
            f"switched on here: {start_again_without(option)}."
        )

    # -- models ------------------------------------------------------------------------------

    def set_chain(self, capability: str, ids: list[str]) -> None:
        """Put the models of a capability in this order and plan by it: under the lock, as a
        start, a page change or a model arriving plan too; a station whose source changes with
        it starts again once its old one has let go, after the lock
        (``start_after_old_sources_end``)."""
        if not ids:
            raise ChangeError(f"keep at least one {capability} model in the order")
        restarted: list[str] = []
        with self._lock:
            try:
                self.registry.set_chain(capability, ids)
            except ModelError as e:
                raise ChangeError(str(e)) from e
            self.settings.update(lambda d: d.setdefault("models", {}).update({capability: ids}))
            if capability == "asr":
                for s in self.config.stations:
                    if s.remote or s.asr_model or self.asr_model:
                        continue
                    if not s.transcribe:
                        continue
                    try:
                        planned = plan_station(self.registry, s)
                    except ModelError as e:
                        self.listen_only[s.id] = _plays_meanwhile(str(e))
                        self.plan.asr.pop(s.id, None)
                        if self.pipeline.update_station(self._runtime(s)):  # without text
                            restarted.append(s.id)
                        continue
                    self.listen_only.pop(s.id, None)
                    if self.plan.asr.get(s.id, (None,))[0] != planned[0]:
                        self.plan.asr[s.id] = planned
                        if self.pipeline.update_station(self._runtime(s), planned):
                            restarted.append(s.id)
                self._mark_unavailable()
            elif capability == "translate" and self.translate and not self.mt_model:
                try:
                    mt = self.registry.resolve("translate")
                except ModelError as e:
                    raise ChangeError(str(e)) from e
                if self.plan.mt is None or mt[0] != self.plan.mt[0]:
                    self.pipeline.set_translator(mt)
                    self._check_translations()
        self.start_after_old_sources_end(restarted)

    def plan_view(self) -> Plan:
        return self.plan

    def model_users(
        self, model_id: str, *, kinds: Collection[str] | None = None
    ) -> tuple[list[str], bool]:
        """What uses a model right now: the names of the running stations that need it (to be
        written down, re-checked or translated, as ``Pipeline.models_in_use`` says, and the
        stations of other machines translated here), and whether the shared translator has it
        loaded (it stays loaded for questions, rules and summaries). ``kinds``: the kinds of
        radio the caller may be given (None: every kind): the others are "a station", once
        (``words.told_names``)."""
        users, loaded = self._model_users(model_id)
        return told_names(users, kinds), loaded

    def _model_users(self, model_id: str) -> tuple[list[Any], bool]:
        """``model_users``' stations themselves (each with its ``name`` and ``privacy``; one
        the stations file no longer has is its id, of no kind), once each by name."""
        by_id = {s.id: s for s in self.config.stations}
        stations: list[Any] = [
            by_id.get(sid) or SimpleNamespace(name=sid, privacy=None)
            for sid in self.pipeline.models_in_use().get(model_id, [])
        ]
        for follower in list(self.followers.values()):
            s = follower.station
            mt = self.plan.translator_for(s) if s.translation_targets else None
            if not follower.closed and mt is not None and mt[0].id == model_id:
                stations.append(s)
        mt = self.plan.mt
        loaded = mt is not None and mt[0].id == model_id
        loaded = loaded and self.pipeline.status()["models"]["mt"] is not None
        once: dict[str, Any] = {}
        for s in stations:
            once.setdefault(s.name, s)
        return list(once.values()), loaded

    def _removal_refusal(
        self, model_id: str, *, kinds: Collection[str] | None = None
    ) -> ChangeError | None:
        """Why a model can't be removed now (in use, or being downloaded), or None. ``kinds``:
        the kinds of radio the caller may be given (None: every kind): its sentence names
        only stations of those kinds ("a station", once, for the others), and ``stations``
        lists only those."""
        users, translator = self._model_users(model_id)
        if users or translator:
            stations = told_names(users, kinds)
            why = []
            if stations:
                one = len(stations) == 1
                who = stations[0] if one else f"{', '.join(stations[:-1])} and {stations[-1]}"
                them = "that station" if one else "those stations"
                why.append(f"{who} {'uses' if one else 'use'} it right now, so stop {them} first")
            if translator:
                why.append(
                    "the translator has it loaded, so put another model first under "
                    "Translation, or stop Wavescribe first"
                )
            return ChangeError(
                f"{model_id} can't be removed while it is in use: " + "; ".join(why),
                "in_use",
                stations=given_names(users, kinds),
                translator=translator,
            )
        job = self.downloads.status().get(model_id)
        if job is not None and job["state"] in ("running", "stopping"):
            return ChangeError(
                f"{model_id} is being downloaded: stop the download first, then remove it",
                "downloading",
            )
        return None

    def removal_view(
        self, model_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """What removing a model would take off the disk (``size`` bytes freed, ``shared``
        bytes that stay because another entry in the cache has the same files, ``places``), and
        why it can't be removed now (``refusal`` and its ``code``), for the page to ask first.
        ``kinds`` as ``_removal_refusal`` takes it."""
        from wavescribe import modelremove

        entry = self.registry.get(model_id)
        removal = modelremove.plan(self.registry, entry)  # refuses a model of your own
        refused = self._removal_refusal(model_id, kinds=kinds)
        return {
            "model": entry.id,
            "on_disk": removal is not None,
            "size": removal.size if removal else 0,
            "shared": removal.shared if removal else 0,
            "places": [modelremove.where(p) for p in removal.places] if removal else [],
            "refusal": str(refused) if refused else None,
            "code": refused.code if refused else None,
        }

    def remove_model(
        self, model_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """Remove what a model put on this disk (modelremove.py), unless something uses it now
        or it is being downloaded; then nothing plans to use it any more (``models_removed``).
        Returns the bytes freed. ``kinds`` as ``_removal_refusal`` takes it."""
        from wavescribe import modelremove
        from wavescribe.registry import write_credits

        entry = self.registry.get(model_id)
        with self._lock:
            refused = self._removal_refusal(model_id, kinds=kinds)
            if refused is not None:
                raise refused
            removal = modelremove.plan(self.registry, entry)
            if removal is None:
                raise ChangeError(
                    f"{model_id} isn't installed: nothing of it is on this disk", "not_installed"
                )
            freed = modelremove.remove(self.registry, removal)
            self.models_removed(model_id)
        self.downloads.forget(model_id)
        write_credits(self.registry, only_if_there=True)
        event(log, "model_removed", model=model_id, freed=freed)
        return {"model": model_id, "freed": freed}

    # -- alerts ------------------------------------------------------------------------------

    def _alert_raw(self) -> tuple[dict[str, Any], Path | None]:
        """alerts.toml as written. One a person wrote that can't be read is left as it is, and
        the example's rules stand in for it until it is corrected (damaged.py): alerts go on."""
        return build.alert_file(self.alerts_path, stand_in=True)

    def _alert_config(self, page: dict[str, Any] | None = None):  # -> AlertConfig
        raw, path = self._alert_raw()
        laid = page if page is not None else (self.settings.get("alerts") or {})
        return build.alert_rules(raw, path, laid, self.keywords_dir)

    def _make_alerter(self):  # -> Alerter
        return build.open_alerter(
            self._alert_config(),
            store=self.store,
            station_names={s.id: s.name for s in self.config.stations},
            clock=self.clock,
            actions=self.speech,
            muted=self._mutes(),
            policies=self.policies,
        )

    def _mutes(self) -> dict[str, float | None]:
        """The rules muted now, as config/ui.toml keeps them (alerts/mute.py)."""
        from wavescribe.alerts.mute import read_saved

        return read_saved((self.settings.get("alerts") or {}).get("muted"), time.time())

    def _alert_voices(self) -> dict[str, Any]:
        return dict(self.alerter.config.voices) if self.alerter is not None else {}

    def _digest_schedule(self, page: dict[str, Any] | None = None):  # -> Scheduler | None
        """``[digest]`` in alerts.toml, or the page's in its place (``[alerts.digest]`` in
        config/ui.toml): digests on a schedule, spoken in the alerts' voices. Not started.
        ``page``: the page's alert settings to use rather than those saved."""
        from wavescribe.digest.schedule import scheduler
        from wavescribe.web.digest import unavailable

        table, where = self._digest_table(page)
        if self.alerter is None and table is not None:
            log.warning("[digest] in %s: no scheduled digests while alerts are off", where)
        if self.alerter is None or self.hub.digester is None or self.hub.speaker is None:
            return None
        return scheduler(
            table,
            where,
            digester=self.hub.digester,
            speaker=self.hub.speaker,
            voices=self.alerter.config.voices,
            language=self.alerter.config.notify_language,
            exports=self.hub.exports,
            closed=threading.Event(),  # its own: stop() sets it, and close() calls that
            unavailable=lambda: self._digest_unavailable(unavailable),
        )

    def _digest_unavailable(self, unavailable: Any) -> str | None:
        """Why a scheduled summary can't be written now: the terms of use not accepted (an older
        acceptance lets a schedule set up before carry on), or the model's reason."""
        from wavescribe import terms

        if terms.terms_needed("assistant", carrying_on=True, settings=self.settings):
            return "the terms of use aren't accepted yet"
        return unavailable(self.hub)

    def _digest_table(self, page: dict[str, Any] | None = None) -> tuple[Any, str]:
        """The ``[digest]`` table in effect (None: no digests on a schedule) and the file it
        comes from: the page's in place of alerts.toml's, when the page set one."""
        from wavescribe.alerts import merge_page

        raw, path = self._alert_raw()
        page = page if page is not None else (self.settings.get("alerts") or {})
        merged, _rules, _disabled = merge_page(raw, page)
        where = self.settings.path if isinstance(page.get("digest"), dict) else path
        return merged.get("digest"), str(where or "alerts.toml")

    def _page_digest(self) -> dict[str, Any] | None:
        """The page's digest schedule as saved (``off``: switched off), None when it set none."""
        table = (self.settings.get("alerts") or {}).get("digest")
        return table if isinstance(table, dict) else None

    def _check_digest_schedule(self, table: dict[str, Any]):  # -> Schedule
        """A digest schedule from the page, checked as ``[digest]`` is; refusals are coded."""
        from wavescribe.digest.schedule import known, parse_schedule

        assert self.alerter is not None
        schedule = parse_schedule(
            table, None, voices=self.alerter.config.voices, language=self._digest_language()
        )
        assert schedule is not None
        known(schedule.stations, (s.id for s in self.config.stations), None)
        return schedule

    def _digest_language(self) -> str | None:
        """A scheduled digest's language when its table gives none: the notifications', else
        the home's; None when neither was chosen (the schedule then waits for one)."""
        config = self.alerter.config if self.alerter is not None else None
        if config is not None and config.notify_language:
            return config.notify_language
        return self.home_language()

    def _digests_waiting(self) -> None:
        """Start the digest schedule that waited for a language, now that there may be one."""
        if self.digests is not None or getattr(self.digest_error, "code", None) != "no_language":
            return
        with self._digests_lock:
            try:
                new = self._digest_schedule()
            except ConfigError as e:
                self.digest_error = said(e)
                return
            self.digests, self.digest_error = new, None
            if new is not None and self._digests_running:
                new.start()

    def digest_schedule_view(self) -> dict[str, Any]:
        """The digest schedule for the page: what is set and where, whether it runs, when
        the next digest comes, and what it may be set to."""
        from wavescribe.digest.schedule import EVERY
        from wavescribe.web.digest import digest_fields, unavailable

        raw, path = self._alert_raw()
        page = self._page_digest()
        table = page if page is not None else raw.get("digest")
        shown = {k: v for k, v in table.items() if k != "off"} if isinstance(table, dict) else None
        error = self.digest_error
        schedule = self.digests.schedule if self.digests is not None else None
        if schedule is None and shown is not None and self.alerter is not None:
            try:
                schedule = self._check_digest_schedule(shown)
            except ConfigError as e:
                error = error or said(e)
        source = "page" if page is not None else "file" if table is not None else None
        voices = sorted(self.alerter.config.voices) if self.alerter is not None else []
        return {
            "enabled": shown is not None and not (page or {}).get("off"),
            "source": source,
            "file": str(path) if path else None,
            # Whether the alerts file has a [digest] of its own, also while the page's is used:
            # what "use the file's again" would bring back.
            "file_has_schedule": raw.get("digest") is not None,
            "schedule": schedule.table() if schedule is not None else None,
            "running": self.digests is not None,
            "next_at": (
                round(self.digests.schedule.next_delivery(time.time()))
                if self.digests is not None
                else None
            ),
            "alerts": self.alerter is not None,
            **digest_fields(unavailable(self.hub)),
            "error": str(error) if error else None,
            "error_code": getattr(error, "code", None),
            "language": self._digest_language(),
            # A schedule that names no language, while neither the notifications nor the home
            # have one: it doesn't run until one is chosen.
            "needs_language": shown is not None
            and not shown.get("language")
            and self._digest_language() is None,
            "voices": voices,
            "every_minutes_choices": list(EVERY),
        }

    def set_digest_schedule(self, body: dict[str, Any]) -> dict[str, Any]:
        """The page's digest schedule (``every_minutes``, ``stations``, ``language``,
        ``speak``, ``quiet_hours``), checked as ``[digest]`` is, saved in place of alerts.toml's,
        and running at once. ``enabled: false`` switches digests on a schedule off; the rest is
        kept, for the page to show."""
        if self.alerter is None:
            raise ChangeError(alerts_off(DIGESTS_TOO), "alerts_off")
        enabled = body.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ChangeError("enabled must be true or false", "bad_enabled", field="enabled")
        table = {k: v for k, v in body.items() if k != "enabled" and v is not None}
        schedule = self._check_digest_schedule(table)
        # every_minutes always: an empty table would be left out of ui.toml, and the file's
        # schedule would come back in its place.
        stored = {**table, "every_minutes": schedule.every_minutes}
        if not enabled:
            stored["off"] = True
        page = self.settings.get("alerts") or {}
        page["digest"] = stored
        self._reschedule(page)
        return self.digest_schedule_view()

    def reset_digest_schedule(self) -> dict[str, Any]:
        """Forget the page's digest schedule: alerts.toml's ``[digest]``, if any, runs again."""
        if self.alerter is None:
            raise ChangeError(alerts_off(DIGESTS_TOO), "alerts_off")
        page = self.settings.get("alerts") or {}
        page.pop("digest", None)
        self._reschedule(page)
        return self.digest_schedule_view()

    def _reschedule(self, page: dict[str, Any]) -> None:
        """Save the page's alert settings ``page`` and run the digest schedule they make in
        place of the one running; nothing is saved or replaced when it doesn't load."""
        with self._digests_lock:
            new = self._digest_schedule(page)
            self.settings.update(lambda d: d.__setitem__("alerts", page))
            old, self.digests, self.digest_error = self.digests, new, None
            if old is not None:
                old.stop()
            if new is not None and self._digests_running:
                new.start()

    def _llm_rule_list(self) -> list[LlmRule]:
        return list(self.alerter.config.rules.llm_rules) if self.alerter else []

    def _llm_rules_transcript(self, result: Result) -> None:
        if self.llm_rules is not None:
            self.llm_rules.on_transcript(result)

    def change_alerts(self, mutate: Callable[[dict[str, Any]], None]) -> None:
        """Change the page's alert settings (``[alerts]``): validated, saved, applied."""
        if self.alerter is None:
            raise ChangeError(alerts_off())
        draft = self.settings.get("alerts") or {}
        mutate(draft)
        try:
            config = self._alert_config(draft)
        except (ConfigError, ValueError) as e:
            raise ChangeError(str(e)) from e
        self.settings.update(lambda d: d.__setitem__("alerts", draft))
        self.alerter.reconfigure(config)

    def save_rule(self, raw: dict[str, Any]) -> None:
        # What rules_view added for the page isn't the rule's: a rule sent back whole is kept
        # without it. Any other key the rule doesn't take is refused, as in alerts.toml.
        raw = {k: v for k, v in raw.items() if k not in VIEW_KEYS}
        try:
            parse_rule(raw, "page")
        except ValueError as e:
            raise ChangeError(str(e)) from e

        def mutate(a: dict[str, Any]) -> None:
            rules = [r for r in a.get("rule", []) if r.get("id") != raw["id"]]
            a["rule"] = [*rules, raw]

        self.change_alerts(mutate)

    def delete_rule(self, rule_id: str) -> None:
        def mutate(a: dict[str, Any]) -> None:
            a["rule"] = [r for r in a.get("rule", []) if r.get("id") != rule_id]
            (a.get("muted") or {}).pop(rule_id, None)  # a rule of that name later starts unmuted

        self.change_alerts(mutate)
        if self.alerter is not None:
            self.alerter.mute(self._mutes())

    def mute_rule(self, rule_id: str, choice: str | None) -> None:
        """Mute a rule for an hour, until the next morning or until switched back on
        (``choice``, alerts/mute.py), or switch it back on (None). Its alerts are still kept,
        marked muted; nothing of them goes out meanwhile. Kept in config/ui.toml, so a restart
        doesn't end it; mutes that have ended are dropped from the file here."""
        from wavescribe.alerts.mute import mute_until, read_saved, saved

        if self.alerter is None:
            raise ChangeError(alerts_off())
        if rule_id not in {r["id"] for r in self.rules_view()["rules"] if "id" in r}:
            raise NotFound(f"There is no rule called {rule_id!r}.", "not_found")
        now = time.time()
        try:
            until = None if choice is None else mute_until(choice, now)
        except ValueError as e:
            raise ChangeError(str(e)) from e

        def mutate(d: dict[str, Any]) -> None:
            alerts = d.setdefault("alerts", {})
            kept = {k: saved(v) for k, v in read_saved(alerts.get("muted"), now).items()}
            kept.pop(rule_id, None)
            if choice is not None:
                kept[rule_id] = saved(until)
            alerts["muted"] = kept

        self.settings.update(mutate)
        self.alerter.mute(self._mutes())
        event(
            log,
            "rule_muted",
            rule=rule_id,
            choice=choice or "unmuted",
            until=None if until is None else round(until),
        )

    def enable_rule(self, rule_id: str, on: bool) -> None:
        def mutate(a: dict[str, Any]) -> None:
            off = [r for r in a.get("disabled_rules", []) if r != rule_id]
            a["disabled_rules"] = off if on else [*off, rule_id]

        self.change_alerts(mutate)

    def _uncovered_languages(self, config: Any) -> list[dict[str, Any]]:
        """The languages of running stations written down that no keyword rule has words for:
        [{"language", "stations"}] (a station in language "auto" counts with each language it
        is narrowed to, none when it may be any)."""
        if config is None:
            return []
        running = self.running()
        heard: list[tuple[str, str]] = []
        for s in self.config.stations:
            if s.id not in running or not s.transcribe or s.id in self.listen_only:
                continue  # no text now: nothing for a rule to match (or a model to download)
            if s.id in self.listen_only_run:
                continue
            langs = transcribed_languages(s)
            for lang in langs if langs is not None else [s.language]:
                heard.append((s.id, lang))
        return [
            {"language": lang, "stations": sorted(set(ids))}
            for lang, ids in sorted(config.rules.uncovered(heard).items())
        ]

    def rules_view(self) -> dict[str, Any]:
        raw, path = self._alert_raw()
        page = self.settings.get("alerts") or {}
        disabled = set(page.get("disabled_rules", []))
        rules = []
        page_ids = {r.get("id") for r in page.get("rule", [])}
        for r in raw.get("rule", []):
            if r.get("id") not in page_ids:
                rules.append(
                    {
                        **r,
                        "origin": "file",
                        "enabled": r.get("id") not in disabled,
                        "kind": r.get("kind", "keyword"),
                    }
                )
        for r in page.get("rule", []):
            rules.append(
                {
                    **r,
                    "origin": "page",
                    "enabled": r.get("id") not in disabled,
                    "kind": r.get("kind", "keyword"),
                }
            )
        mutes = self._mutes()
        for r in rules:  # muted: for how long; muted_until null with muted: until switched on
            r["muted"] = r.get("id") in mutes
            until = mutes.get(r.get("id"))
            r["muted_until"] = None if until is None else round(until)
        config = self.alerter.config if self.alerter else None
        if config is not None:
            # The languages each rule has words for (None: any language), and the running
            # stations' languages no keyword rule covers: Settings -> Alerts says both.
            for r in rules:
                raw_rule = {k: v for k, v in r.items() if k not in VIEW_KEYS}
                try:  # a switched-off rule isn't loaded: read from what was saved
                    rule = config.rules.get(r["id"]) or parse_rule(raw_rule, r["origin"])
                except ConfigError:
                    continue  # one this version can't read: the page says so already
                if isinstance(rule, (KeywordRule, LlmRule)):
                    r["languages"] = config.rules.languages(rule)
        packs = {}
        if config is not None:
            for lang, p in config.rules.packs.items():
                packs[lang] = {
                    "topics": {k: list(v) for k, v in p.topics.items()},
                    "places": sorted(p.places),
                }
        return {
            "enabled": self.alerter is not None,
            # Why alerts are off on this run and how to have them (null: they are on).
            "alerts_off": None if self.alerter is not None else alerts_off("to have them"),
            "file": str(path) if path else None,
            "rules": rules,
            # The keys each kind of rule takes, so that the page saves an edited rule without
            # one alerts.toml has that this version doesn't (save_rule refuses those).
            "rule_keys": {kind: sorted(keys) for kind, keys in RULE_KEYS.items()},
            "packs": packs,
            "uncovered": self._uncovered_languages(config),
            "delivery": {
                "notify_language": config.notify_language if config else None,
                "sound": config.sound if config else None,  # alerts/sound.py
                "translation_wait_s": config.translation_wait_s if config else None,
                "cooldown_minutes": round(config.cooldown_s / 60, 1) if config else None,
                "remind_minutes": round(config.remind_s / 60, 1) if config else None,
            },
            "actions": {k: list(v) for k, v in (config.actions if config else {}).items()},
            "voices": {
                k: {"voice": v.voice, "intro": v.intro, "fallback": v.fallback}
                for k, v in (config.voices if config else {}).items()
            },
            "installed_voices": sorted(self.alerter._voices or []) if self.alerter else [],
            "llm": self.llm_rules.status() if self.llm_rules else None,
        }

    def try_rules(self, text: str, language: str, station: str | None = None) -> list[dict]:
        """Which rules a sentence would trip (keyword rules only; no alert is raised)."""
        if self.alerter is None:
            return []
        hits = self.alerter.config.rules.evaluate(text, language, (), station)
        return [
            {
                "rule": h.rule_id,
                "severity": h.severity,
                "terms": h.terms,
                "places": h.places,
                "spans": h.spans,
            }
            for h in hits
        ]

    # -- outputs -----------------------------------------------------------------------------

    def _output_configs(self) -> list[OutputConfig]:
        out = []
        for raw in self.settings.get("output") or []:
            try:
                out.append(OutputConfig.from_dict(raw))
            except OutputError as e:
                log.warning("output %s skipped: %s", raw.get("id"), e)
        return out

    def outputs_view(self) -> dict[str, Any]:
        status = self.outputs.status()
        return {
            "outputs": [{**c.public(), "status": status.get(c.id)} for c in self._output_configs()],
            "deliveries": self.outputs.recent()[:50],
            "node": self.node(),
        }

    def save_output(self, raw: dict[str, Any]) -> dict[str, Any]:
        given, raw = set(raw), dict(raw)
        new = not raw.get("id")  # the page sends the id only when it edits one
        raw["id"] = raw.get("id") or slug(str(raw.get("name") or "output"))
        existing = next(
            (o for o in self.settings.get("output") or [] if o.get("id") == raw["id"]), None
        )
        if new and existing is not None:  # it would replace that one, and lose its secrets
            name = existing.get("name") or raw["id"]
            raise ChangeError(
                f"there is already an output called {name!r}: give this one "
                "another name, or edit that one"
            )
        # The page never sees secrets: a masked or missing value keeps the stored one, but only
        # for the server it was given for. Moved to another, it is entered again or dropped.
        if existing is not None:
            moved = not same_place(existing.get("url"), raw.get("url"))
            if raw.get("secret") in (None, True, "•••"):
                raw["secret"] = "" if moved else existing.get("secret", "")
            headers = {
                k: v for k, v in (raw.get("headers") or {}).items() if not (moved and v == "•••")
            }
            raw["headers"] = {
                k: (existing.get("headers", {}).get(k, "") if v == "•••" else v)
                for k, v in headers.items()
            }
            # The page's form has no field for these: what the file says stays. A timeout and a
            # program are a kind's own (a webhook waits seconds for an answer, a mesh node
            # minutes for an acknowledgement): they stay only while the kind does.
            same = existing.get("kind", "webhook") == raw.get("kind", "webhook")
            for key in ("timeout_s", "alert_max_age_hours", "command"):
                if key not in raw and key in existing and (same or key == "alert_max_age_hours"):
                    raw[key] = existing[key]
            kept = str(raw.get("command") or "").strip() or mesh.COMMAND
            if "command" not in given and mesh.command_error(kept):
                raw.pop("command")  # one the file names that is never run: this save mends it
        try:
            config = OutputConfig.from_dict(raw)
        except (OutputError, TypeError, ValueError) as e:
            raise ChangeError(str(e)) from e
        stored = {k: v for k, v in config.to_dict().items() if v not in ("", [], {}, None)}

        def mutate(d: dict[str, Any]) -> None:
            outs = [o for o in d.get("output", []) if o.get("id") != config.id]
            d["output"] = [*outs, stored]

        self.settings.update(mutate)
        self.outputs.configure(self._output_configs())
        return config.public()

    def delete_output(self, output_id: str) -> None:
        self.settings.update(
            lambda d: d.__setitem__(
                "output", [o for o in d.get("output", []) if o.get("id") != output_id]
            )
        )
        self.outputs.configure(self._output_configs())

    def test_output(self, output_id: str) -> dict[str, Any]:
        config = next((c for c in self._output_configs() if c.id == output_id), None)
        if config is None:
            raise ChangeError(f"no output called {output_id!r}")
        return self.outputs.test(config)

    # -- feed tokens -------------------------------------------------------------------------

    def tokens_view(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in t.items() if k != "hash"}
            for t in self.settings.get("feed_token") or []
        ]

    def create_token(
        self, label: str, scopes: list[str], *, all_kept: bool = False, remote: bool = False
    ) -> dict[str, Any]:
        """A token, made by the person (the page, or ``wavescribe token`` with the control key).
        ``all_kept``: on this machine it reads everything kept, radio that stays here included,
        as the page does; elsewhere it reads only what may leave, as any token. ``remote``: a
        control or admin token may also be used from other machines (otherwise only from this
        one, never through a proxy)."""
        scopes = [s for s in dict.fromkeys(scopes) if s in TOKEN_SCOPES] or ["read"]
        token = "wst_" + secrets.token_urlsafe(24)
        entry = {
            "id": secrets.token_hex(4),
            "label": label.strip()[:60] or "token",
            "scopes": scopes,
            "created": round(time.time()),
            "hash": _hash(token),
        }
        if all_kept:
            entry["all_kept"] = True
        if remote and _controls(entry):
            entry["remote"] = True
        self.settings.update(lambda d: d.setdefault("feed_token", []).append(entry))
        return {
            **{k: v for k, v in entry.items() if k != "hash"},
            "token": token,
            "note": TOKEN_NOTE,
        }

    def delete_token(self, token_id: str) -> None:
        """Revoke a token. The stations it made by pushing are freed: they take any push
        token's events after, and no class from them (``ingest``)."""

        def mutate(d: dict[str, Any]) -> None:
            d["feed_token"] = [t for t in d.get("feed_token", []) if t.get("id") != token_id]
            if d.get("pushed_by"):
                d["pushed_by"] = {s: t for s, t in d["pushed_by"].items() if t != token_id}

        self.settings.update(mutate)
        self.hub.revoke(token_id)  # its streams end now, and its unused tickets with them

    def tokens_required(self) -> bool:
        """Whether other machines need a token to read the feed: once a token they could read
        with is made. A control or admin token kept to this machine doesn't count."""
        return any(_reaches(t) for t in self.settings.get("feed_token") or [])

    def check_token(self, token: str | None, scope: str) -> bool:
        return self.token_id(token, scope) is not None

    def token_id(self, token: str | None, scope: str, *, here: bool = True) -> str | None:
        """The id of the feed token ``token`` is, if it grants ``scope`` (``SCOPE_GRANTS``);
        None otherwise. A request from another machine or through a proxy (not ``here``) can't
        use a control or admin token made for this machine only, for any scope."""
        entry = self.token_entry(token)
        if entry is None or scope not in token_grants(entry):
            return None
        if not here and not _reaches(entry):
            return None
        return str(entry["id"])

    def token_entry(self, token: str | None) -> dict[str, Any] | None:
        """The stored entry of ``token`` without its hash, or None for no such token. Never
        with a ``grant``, which names the rights given a request with no token (the page's, a
        reader's: web/v1/table.py), even where a hand-written entry says one."""
        if not token:
            return None
        digest = _hash(token)
        for t in self.settings.get("feed_token") or []:
            if secrets.compare_digest(t.get("hash", ""), digest):
                return {
                    "id": str(t.get("id") or digest[:8]),
                    **{k: v for k, v in t.items() if k not in ("hash", "id", "grant")},
                }
        return None

    def token_reaches(self, token_id: str) -> bool:
        """Whether the token ``token_id`` may be used from other machines (``token_id``)."""
        return any(
            str(t.get("id")) == token_id and _reaches(t)
            for t in self.settings.get("feed_token") or []
        )

    # -- status ------------------------------------------------------------------------------

    def start_sampling(self, interval_s: float = 15.0) -> None:
        """Sample resources in the background (~45 ms of CPU each; 0.3% of a core at 15 s),
        so the status panel can show the last hour, e.g. the power draw on battery; and read
        the Mac's time zone again each minute, so local times follow a change."""
        follow_zone = ZoneFollower()  # local times follow the Mac's time zone (clock.py)

        def loop() -> None:
            while not self.hub._closed.wait(interval_s):
                try:
                    follow_zone()
                except Exception:
                    log.exception("reading the time zone again")
                self.sample()
                if self.config.devices:
                    try:
                        self.radio.adopt_rds_names()
                    except Exception:
                        log.exception("naming FM stations from RDS")

        threading.Thread(target=loop, daemon=True, name="resources").start()

    def sample(self) -> dict[str, Any]:
        from wavescribe.system import ResourceMonitor

        with self._lock:
            if self._monitor is None:
                self._monitor = ResourceMonitor(_data_dir(self.store))
            monitor = self._monitor
        try:
            snap = monitor.snapshot(self.pipeline.child_pids())
        except Exception as e:  # noqa: BLE001 - a sensor must never take the panel down
            return {"error": str(e)[:200]}
        self._last_snapshot = snap
        self._resources.append(
            {
                "t": snap.get("time"),
                "cpu": (snap.get("cpu") or {}).get("total_percent"),
                "process_cpu": (snap.get("process") or {}).get("cpu_percent"),
                "footprint_mb": (snap.get("process") or {}).get("footprint_mb"),
                "memory_used_gb": (snap.get("memory") or {}).get("used_gb"),
                "gpu": (snap.get("gpu") or {}).get("utilization_percent"),
                "watts": (snap.get("power") or {}).get("system_watts"),
                "disk_free_gb": (snap.get("disk") or {}).get("free_gb"),
                "rx_kbps": (snap.get("network") or {}).get("rx_kbps"),
                "tx_kbps": (snap.get("network") or {}).get("tx_kbps"),
            }
        )
        return snap

    def status_view(self) -> dict[str, Any]:
        from wavescribe.system import process_memory

        snap = self._last_snapshot
        if snap is None or time.time() - (snap.get("time") or 0) > 3:
            snap = self.sample()
        # How listening stands, as /api/hello and the page's status say it (WebHub.condition).
        state, problem = self.hub.condition()
        out: dict[str, Any] = {
            "uptime_s": round(time.time() - self.started_at),
            "state": state,
            "problem": problem,
            "node": self.node(),
            "pipeline": self.pipeline.status(),
            "outputs": self.outputs.status(),
            "llm_rules": self.llm_rules.status() if self.llm_rules else None,
            "remote": self.remote_status(),
            # Choices about radio that wait for a confirmation (radio/confirmations.py).
            "radio_waiting": _radio_waiting(),
            "system": snap,
            # Wavescribe's own memory in GB, MLX's share among it, for Health's memory line.
            "memory": process_memory(snap.get("process") or {}),
            "history": list(self._resources),
            # Who shows notifications: "none" while the person has them turned off for the app
            # that took them over (alerts/notify.py), which Health says.
            "notifier": self.notifier.who,
            # Whether the ffmpeg that plays internet stations checks an https certificate by
            # itself (from version 9): false, Health says so; None if it can't be told.
            "certificates": checks_certificates(),
        }
        out["damaged_files"] = damaged.view()  # what couldn't be read as it started
        # Why nothing is kept on this run and how to have it kept (null: the store runs).
        out["store_off"] = (
            None
            if self.store is not None
            else no_store("there's no history, search, replay or Ask")
        )
        if self.store is not None:
            out["store"] = {
                **self.store.stats(),
                "retention": self.retention_view(),
                "cant_keep": self.store.cant_keep(),
            }
        return out


def _known(registry: ModelRegistry, model_id: str) -> bool:
    try:
        registry.get(model_id)
    except ModelError:
        return False
    return True


def _lang_name(tag: str) -> str:
    try:
        return language_name(tag)
    except Exception:  # noqa: BLE001 - a language CLDR can't name is shown by its tag
        return tag


def _data_dir(store: Store | None) -> Path:
    return store.path.parent if store is not None else DATA_DIR


__all__ = ["App", "ChangeError", "replace"]


def _radio_waiting() -> list[dict[str, Any]]:
    from wavescribe.radio.confirmations import lines

    return lines()
