# SPDX-License-Identifier: Apache-2.0
"""The page's radio parts (``wavescribe serve``: Radio, its Look around and My setup): scan
a band on an idle receiver in the background, keep what was found in the catalogue, and turn a
frequency into a station that is transcribed like any other.

Scans need the receiver to themselves (a dongle opens in one process at a time). A receiver
with running stations or a spectrum monitor is refused with what holds it, unless the page asks
to pause them: they stop for the scan and start again after it.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from wavescribe.clock import clock_of
from wavescribe.config import ANY_RECEIVER, ConfigError, hears, radio_policy
from wavescribe.dsp import (
    BAD_MODE,
    MODES,
    OFF_CENTRE_HZ,
    WFM_CHANNEL_HZ,
    check_tunable,
    frequency_hz,
    margin_hz,
)
from wavescribe.log import event
from wavescribe.radio import bandplan, holders, scope
from wavescribe.radio import scan as scanner
from wavescribe.radio.bandplan import (
    AUTO,
    DEFAULT_POLICIES,
    REGIONS,
    Band,
    Tuner,
    assumed_country,
    centre_off,
    check_policies,
    default_region,
    device_gain,
    gain_at,
    kind_given,
    lookup,
    mhz_text,
    one_path,
    policy_view,
    region_band,
    region_bands,
    region_text,
    switch_of,
    takes_hf,
)
from wavescribe.radio.catalog import Catalog
from wavescribe.radio.found import refused_at
from wavescribe.radio.job import Job
from wavescribe.radio.keeper import claiming, lift
from wavescribe.radio.marks import places, reregion_kept, text_days
from wavescribe.radio.words import (
    finds_not_kept,
    given_names,
    joined,
    masked_serial,
    receiver_name,
    sentence,
    them,
    told_names,
)
from wavescribe.ready import mac_app
from wavescribe.refusal import Refusal
from wavescribe.sources.sdr import reach, tuner_for

if TYPE_CHECKING:
    from wavescribe.app import App
    from wavescribe.config import SdrDevice, Station
    from wavescribe.radio.look import Look

log = logging.getLogger(__name__)

HELD_TTL_S = 3.0  # how long a reading of which programs hold the dongles is reused
# How old a reading may be to say which serials dongles share: that changes only as dongles are
# plugged in, and the hub asks at every poll (a reading is a few tens of ms).
SHARED_TTL_S = 60.0
BACK_S = 10.0  # what taking back keep_more removes, counted again at most this often
# Where the hardware guide says how to give each dongle its own serial (guides.py: the packaged
# guide and its heading).
SHARED_GUIDE = "hardware#first-steps-with-the-dongles"
# The country a band plan region is, where it is one (``view``'s ``country``); the others are
# many countries' (the CEPT countries, ITU Regions 1 to 3).
REGION_COUNTRY = {"jp": "JP"}


PAUSED_SCAN = "Listening is paused: resume it to scan."
PAUSED_CHECK = "Listening is paused: resume it to check a receiver."
# What holds a receiver while its setup is checked, as the keeper says it.
CHECK_BY = "a check of its setup"
PAUSED_LOOK = "Listening is paused: resume it to look around."
PLACES_MAX = 200  # places one look checks again, at most
LOOK_AROUND = "look_around"  # a scan's ``band`` for the bands of the groups chosen to look in
FM_STEP_HZ = 100_000  # FM channels apart, where a band plan doesn't say


class RadioError(Refusal):
    """Something the page asked for can't be done; the message says why, and ``code`` (with
    the fields in ``extra``) what the page needs to ask or show (wavescribe/refusal.py)."""


def require_listen(
    freq_hz: float,
    mode: str,
    region: str | None,
    acknowledge: object,
    width_hz: float | None = None,
    error: type[RadioError] = RadioError,
) -> tuple[str, str | None]:
    """Listening at ``freq_hz`` as the page and the API ask for it (``config.radio_policy``): its
    kind of radio and band, or ``error`` with the sentence the page shows, ending "Confirm you
    may listen to it where you are", and the refusal's code, ``acknowledge`` with the kind to
    confirm or ``bad_mode``; ``privacy`` is the kind there either way."""
    try:
        return radio_policy(freq_hz, mode, region, acknowledge, "", width_hz, "Confirm")
    except ConfigError as e:
        band = lookup(freq_hz, region or AUTO, width_hz)
        fields = {"privacy": band.privacy if band else "private", **e.extra}
        raise error(sentence(str(e)), e.code, **fields) from e


def _coded(e: Exception) -> RadioError:
    """A refusal from below as the page is answered: the sentence, with its code if it has one."""
    return RadioError(sentence(str(e)), getattr(e, "code", None), **getattr(e, "extra", {}))


def span_mhz(d: Any, center_hz: int | None = None) -> list[float]:
    """What a receiver tuned as ``d`` takes in, ``[lo, hi]`` in MHz: its centre (or
    ``center_hz``) ± half its sample rate, as every view of a receiver gives it (``span_mhz``).
    A channel is heard a margin inside these edges (``dsp.margin_hz``: 120 kHz for broadcast FM,
    60 kHz for a narrow channel)."""
    c = d.center_hz if center_hz is None else center_hz
    return [round((c - d.sample_rate / 2) / 1e6, 6), round((c + d.sample_rate / 2) / 1e6, 6)]


def spans(app: App, d: Any) -> dict[str, list[float]]:
    """Receiver ``d``'s two windows, as every view of a receiver gives them: ``span_mhz``,
    what it takes in now (lent to Hear it or to be looked at elsewhere, walked by a look, or
    wherever its dongle is open), and ``saved_span_mhz``, what it takes in at its saved place
    (``center_mhz``). The two are the same while it is where it is saved."""
    return {"span_mhz": span_mhz(d, now_center_hz(app, d)), "saved_span_mhz": span_mhz(d)}


def now_center_hz(app: App, d: Any) -> int:
    """Where receiver ``d``'s dongle is tuned now: a loan's centre (radio/ear.py), the window a
    look walks it to (radio/walk.py), else where its dongle is open, else its saved place. A
    sweep with rtl_power has no one place: its saved one is given meanwhile."""
    from wavescribe.sources.sdr import find_device

    ear = getattr(app, "_ear", None)
    loan = ear.loan_of(d.id) if ear is not None else None
    if loan is not None and loan.get("center_mhz") is not None:
        return round(loan["center_mhz"] * 1e6)
    radio = getattr(app, "radio", None)
    look = getattr(radio, "_look_job", None)
    walker = look.walkers.get(d.id) if look is not None and look.running else None
    if walker is not None and walker.at is not None:
        return int(walker.at.center_hz)
    dev = find_device(d.serial)
    if dev is not None and dev.in_use:
        return int(dev.config.center_hz)
    return int(d.center_hz)


@dataclass(frozen=True)
class LookPlan:
    """A look around as it will run: the stretches to sweep (``scope.runs``, within what the
    receiver tunes), the groups looked at and not, and what to call it. Every find is shown,
    whatever its kind: a frequency, not what it carries; one on radio not meant for the public
    stays in memory only (``Catalog``)."""

    runs: tuple[scope.Run, ...]  # lowest first
    looked: tuple[str, ...]  # in the order chosen (``in_order``)
    not_looked: tuple[str, ...]
    what: str

    def rank(self, run: scope.Run) -> int:
        """Where ``run`` comes in the person's order: its first group's place in ``looked``.
        Runs are swept in this order where it costs no time (``Look._first``)."""
        return min(
            (self.looked.index(b.group) for b in run.bands if b.group in self.looked),
            default=len(self.looked),
        )

    def sweep_order(self) -> list[int]:
        """The runs' indices in the person's order, lowest first within a group."""
        return sorted(range(len(self.runs)), key=lambda k: (self.rank(self.runs[k]), k))


def in_order(chosen: Iterable[str], looked: Iterable[str]) -> list[str]:
    """The groups ``looked`` (the band plan's order) in the order chosen: those chosen first, as
    they were chosen, then the rest. Broadcast radio leads the band plan, so with no order
    chosen (the default) radio stations come first."""
    looked = list(looked)
    return list(dict.fromkeys([*(g for g in chosen if g in looked), *looked]))


@dataclass(eq=False)
class ReceiverCheck(Job):
    """A check of one receiver's setup (radio/check.py) as the service runs it: the stations
    it paused, and whether it has let the receiver go (``phase`` "done"; how the check went
    is the check's own ``state``) and started them again."""

    check: Any  # radio.check.Check
    paused: list[str]  # what it paused, as ``busy`` named it then
    phase: str = "checking"
    restored: bool = False
    stopped: dict[str, Any] | None = None  # the same, by id (``stopped``)
    # The stations with these ids (``RadioService.stations_of``); none known: all private.
    stations_of: Callable[[Sequence[str]], list[Any]] = field(default=lambda ids: unknown(ids))

    def view(self, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """The check as its routes give it. ``kinds``: the kinds of radio the caller may be
        given (None: every kind): ``paused`` and the check's own words name only stations of
        those kinds, ``paused`` saying "a station", once, for any others (``told_paused``)."""
        paused = told_paused(self.paused, self.stopped, self.stations_of, kinds)
        return {**self.check.view(kinds=kinds), "paused": paused, "restored": self.restored}

    def holds(self, device_id: str) -> bool:
        return self.running and self.check.subject.id == device_id


class ScanJob(Job):
    """A scan with one receiver (``/radio/scan``; a look around with one: ``look_around``):
    the receiver it holds while it runs, and what ``scan_status`` gives of it besides its
    receiver and phase (``fields``; those starting with ``_`` are kept from the routes)."""

    def __init__(
        self, device: str, fields: dict[str, Any] | None = None, phase: str = "starting"
    ) -> None:
        self.device, self.phase = device, phase
        self.fields: dict[str, Any] = {} if fields is None else fields

    def holds(self, device_id: str) -> bool:
        return self.running and self.device == device_id

    def view(self) -> dict[str, Any]:
        fields = dict(self.fields)  # at once: the scan's thread adds to it meanwhile
        shown = {k: v for k, v in fields.items() if not k.startswith("_")}
        return {"device": self.device, "phase": self.phase, **shown}


def shared_sentence(ids: Sequence[str]) -> str | None:
    """What is said of receivers whose serial another dongle on USB has too (dongles ship
    alike): the rtl tools open a dongle by its serial, taking the first with it that USB lists,
    so either may be opened for the receiver, which one may change when they are plugged in
    again and listed in another order, and the other can't be used. The hub's problem and the
    answer that adds such a receiver say the same. None for none."""
    if not ids:
        return None
    fix = "Give each its own serial (the hardware guide says how), then plug them in again."
    if len(ids) == 1:
        name = receiver_name(ids[0])
        return (
            f"Receiver {name} shares its serial with another receiver on USB, so the two "
            f"can't be told apart: either may be opened for Receiver {name}, and which one "
            "may change when they are plugged in again; the other can't be used. "
            f"{fix}"
        )
    names = joined([receiver_name(i) for i in ids])
    return (
        f"Receivers {names} each share their serial with another receiver on USB, so those "
        "can't be told apart: either dongle with a receiver's serial may be opened for it, "
        "and which one may change when they are plugged in again; the others can't be "
        f"used. {fix}"
    )


class RadioService:
    def __init__(self, app: App, catalog: Catalog | None = None) -> None:
        self.app = app
        self._clock = clock_of(app)
        self.catalog = catalog or Catalog()
        self._lock = threading.Lock()
        self._job: ScanJob | None = None  # the scan that runs or ran last
        self._cancel: threading.Event | None = None
        self._held: tuple[float, dict[str, Any]] | None = None
        # keep_more's sentence per kind, counted at most every BACK_S (the page polls the view)
        self._back: dict[str, tuple[float, str, dict[str, int]]] = {}
        self._back_lock = threading.Lock()  # alone: the view may be read under ``_lock``
        self._look_job: Look | None = None  # a look around over the free receivers
        self.look_fallback = False  # no receiver set to look around was free (roles.py)
        self._checks: dict[str, ReceiverCheck] = {}  # each receiver's last check of its setup

    # -- what the panel shows --------------------------------------------------------------

    def region(self) -> tuple[str, str]:
        page = (self.app.settings.get("radio") or {}).get("region")
        if page:
            return page, "page"
        if self.app.base.radio_region:
            return self.app.base.radio_region, "config"
        return AUTO, assumed_country()[1]  # "zone", "locale" or "none": bandplan.assumed_country

    def receivers(self, *, kinds: Collection[str] | None = None) -> list[dict[str, Any]]:
        """Each receiver as the page lists it. ``kinds``: the kinds of radio the caller may be
        given (None: every kind): its ``stations``, ``busy`` and loan's ``paused`` name only
        stations of those kinds, ``busy`` saying "a station", once, for any others
        (``words.told_names``)."""
        from wavescribe.admin import _monitors
        from wavescribe.radio.keeper import SET_ASIDE
        from wavescribe.radio.roles import colour_order, roles
        from wavescribe.sources.sdr import find_device, trouble_of

        what_for, order = roles(self.app), colour_order(self.app)

        running = set(self.app.running())
        ear = getattr(self.app, "_ear", None)
        # A waiting station under the receiver it waits for, as the stations' ``waiting_on``.
        listed = self.app.keeper.listed_on(running)
        out = []
        for d in self.app.config.devices:
            dev = find_device(d.serial)
            session = dev.session if dev is not None and dev.in_use else None
            state = session.status() if session is not None else None
            on = [s for s in self.app.config.stations if s.sdr and listed.get(s.id) == d.id]
            busy = told_names([s for s in on if s.id in running], kinds)
            if d.id in _monitors:
                busy.append(MONITOR_HOLDER)
            live = getattr(self.app, "_live", None)
            by_hand = live is not None and live.is_open(d.id)
            if by_hand:
                busy.append(LIVE_HOLDER)
            scanning = self.scanning(d.id)
            looking = self._look_holds(d.id)  # a look around sweeps with it
            checking = self.checking(d.id)  # its setup is being checked (radio/check.py)
            watching = any(s.id in running and s.sdr and s.sdr.watch for s in on)
            # What holds it, as one word for the page (``busy`` names it; ``view`` adds another
            # program's hold): a scan or the hand tuner has the dongle to itself, a watch's
            # receiver is watching even with stations of its own beside it.
            code = (
                "scan"
                if scanning or looking
                else "check"
                if checking
                else "live"
                if by_hand
                else "watch"
                if watching
                else "station"
                if any(s.id in running for s in on)
                else "monitor"
                if d.id in _monitors
                else None
            )
            # Set aside for another program: Wavescribe doesn't open it, so it has no trouble
            # of its own to say and nothing runs there.
            aside = self.app.keeper.held_by(d.id) == SET_ASIDE
            out.append(
                {
                    "id": d.id,
                    "serial": d.serial,
                    "gain_db": d.gain_db,
                    # What it is for (radio/roles.py), and the order the page colours it in.
                    **what_for[d.id],
                    "colour_order": order.index(d.id),
                    # ``center_mhz``: its saved place; ``span_mhz``: what it takes in now, a loan
                    # or a walk included; ``saved_span_mhz``: what it takes in at its saved place.
                    "center_mhz": d.center_hz / 1e6,
                    **spans(self.app, d),
                    "busy": busy,
                    "busy_code": code,
                    "scanning": scanning,
                    "looking": looking,
                    "checking": checking,
                    # "set_aside" while the person has set it aside for another program, else None.
                    "state": "set_aside" if aside else None,
                    # Its session while it runs: still learning the floors there, or deaf (why).
                    "session": (
                        {"settling": state["settling"], "deaf": state["deaf"]}
                        if state is not None
                        else None
                    ),
                    # In broadcast FM, nothing heard for a while: {"since": ...} (likely no
                    # antenna).
                    "hears_nothing": state["hears_nothing"] if state is not None else None,
                    # Why it sends nothing now: unplugged, busy (another program), stalled, failed.
                    # Kept until a try sends samples, so a receiver let go doesn't read as fine.
                    "trouble": None if aside else trouble_of(d.serial),
                    # Sent to cover for another receiver: {"for", "back_to_mhz"}; None otherwise.
                    "covering": self.app.keeper.covering_of(d.id),
                    # Lent to Hear it or to be looked at elsewhere: {"was_mhz", "center_mhz",
                    # "paused", "for"} (radio/ear.py); None otherwise.
                    "loan": ear.loan_of(d.id, kinds=kinds) if ear is not None else None,
                    "stations": [
                        {
                            "id": s.id,
                            "name": s.name,
                            "mhz": s.sdr.freq_hz / 1e6,
                            "running": s.id in running,
                            "out_of_reach": None if s.disabled else s.out_of_reach,
                            "reach_center_mhz": reach_center_mhz(
                                s, self.app.config.stations, running
                            ),
                        }
                        for s in on
                        if s.sdr and bandplan.kind_given(kinds, s.privacy)
                    ],
                }
            )
        return out

    def view(
        self, dongles: bool = False, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """The radio view. ``kinds`` as ``receivers`` takes it; ``heard`` holds only what was
        heard of those kinds."""
        from wavescribe.admin import antennas_view
        from wavescribe.radio import confirmations

        region, source = self.region()
        held = self.held_elsewhere()
        # the antennas, and each receiver's tuner and how likely each band is on it
        setup = antennas_view(self.app, region=region)
        by_freq: dict[int, str] = {}
        for s in self.app.config.stations:
            if s.sdr is not None:
                by_freq[s.sdr.freq_hz] = s.id
        heard = []
        entries = [
            e for e in self.catalog.entries() if bandplan.kind_given(kinds, e.get("privacy"))
        ]
        # each find's identification ladder, in words (radio/marking.py)
        ladders = self.app.marks.ladders(entries, kinds=kinds)
        for e, lad in zip(entries, ladders, strict=True):
            # a station made from this frequency, within a channel's width
            sid = next((v for f, v in by_freq.items() if abs(f - e["freq_hz"]) <= 6_000), None)
            heard.append({**e, "station": sid, "ladder": lad})
        return {
            # Not chosen: the list shows the locale's region; the strictest class applies.
            "region": default_region() if region == AUTO else region,
            "region_source": source,
            # Regions are band plans, most of them many countries': only Japan's is one country.
            "country": REGION_COUNTRY.get(region),
            "regions": list(REGIONS),
            "bands": [b.to_dict(self.reaches()) for b in region_bands(region)],
            # Groups to look around in, where the region has a band a receiver tunes
            # (radio/scope.py). Choosing one asks nothing (radio/confirmations.py): ``open`` and
            # ``asks_first`` are retired, kept as they read for the page until it drops them.
            "groups": [
                {
                    "id": o.group.id,
                    "name": o.group.name,
                    "classes": list(o.classes),
                    "open": True,
                    "asks_first": False,
                }
                for o in scope.offered(region)
            ],
            "look_around": self.look_around(),
            "receivers": self._listed(held, setup, kinds=kinds),
            "antenna_kinds": setup["antenna_kinds"],
            "antenna_catalogue": setup["antenna_catalogue"],
            "antennas": setup["antennas"],
            "spurs": self.catalog.spur_info(),
            "heard": heard,
            "scan": self.scan_status(),
            "last_scan": self.last_scan(),
            # In effect, clamped to what was confirmed; ``held``: what the person chose that
            # waits for a confirmation (radio/confirmations.py).
            "policies": {
                k: {
                    **policy_view(v),
                    "default": policy_view(DEFAULT_POLICIES[k]),
                    "changed": sorted(self._policy_changes().get(k, {})),
                    "held": confirmations.held_view(k),
                }
                for k, v in bandplan.POLICIES.items()
            },
            "confirmations": self.confirmations(),
            "defaults": self.app.defaults_view(),
            # mac_app: the app carries its own tools, so one missing there means reinstalling
            "tools": {
                "rtl_power": _which("rtl_power"),
                "rtl_sdr": _which("rtl_sdr"),
                "mac_app": mac_app(),
            },
            **(self.offered_dongles(held) if dongles or not self.app.config.devices else {}),
        }

    def _listed(
        self,
        held: dict[str, Any],
        setup: dict[str, Any],
        *,
        kinds: Collection[str] | None = None,
    ) -> list[dict[str, Any]]:
        """The receivers as the radio view lists them (``receivers``, with each one's antenna,
        tuner and reach, and another program's hold). One set aside is never busy: another
        program holding it is what it was set aside for (``held_elsewhere`` names it)."""
        return [
            {
                **r,
                **setup["receivers"][r["id"]],
                "held_elsewhere": held.get(r["serial"]),
                "busy_code": r["busy_code"]
                or ("other_program" if held.get(r["serial"]) and r["state"] is None else None),
            }
            for r in self.receivers(kinds=kinds)
        ]

    def receiver_row(
        self, device_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any] | None:
        """One receiver as the radio view lists it (``_listed``)."""
        from wavescribe.admin import antennas_view

        rows = self._listed(self.held_elsewhere(), antennas_view(self.app), kinds=kinds)
        return next((r for r in rows if r["id"] == device_id), None)

    def last_scan(self) -> dict[str, Any] | None:
        """The last saved scan. One saved before scans named their receiver gets the id of the
        receiver with its serial, if there still is one."""
        scan = self.catalog.last_scan()
        if scan is not None and not scan.get("device"):
            serial = scan.get("serial")
            scan["device"] = next(
                (d.id for d in self.app.config.devices if d.serial == serial), None
            )
        return scan

    def held_elsewhere(self) -> dict[str, Any]:
        """Dongles another program holds, by serial (radio/holders.py: macOS's USB registry,
        nothing opened); read again at most every few seconds while the page polls."""
        now = self._clock.monotonic()
        if self._held is None or now - self._held[0] > HELD_TTL_S:
            self._held = (now, holders.held_elsewhere())
        return self._held[1]

    def shared_serials(self, *, fresh: bool = False) -> set[str]:
        """The serials more than one dongle on USB has, from the USB registry (nothing opened):
        a reading at most ``SHARED_TTL_S`` old, or ``HELD_TTL_S`` with ``fresh``. Empty
        wherever the registry can't be read."""
        now = self._clock.monotonic()
        if self._held is None or now - self._held[0] > (HELD_TTL_S if fresh else SHARED_TTL_S):
            self._held = (now, holders.held_elsewhere())
        return set(getattr(self._held[1], "shared", ()))  # a stand-in's plain dict: none

    def shared_words(self) -> str | None:
        """The receivers set up whose serial another dongle on USB has too, in a sentence that
        says what to do (the hub's ``problem``, ``shared_sentence``). None while there is none,
        and wherever the USB registry can't be read."""
        if not self.app.config.devices:
            return None
        shared = self.shared_serials()
        return shared_sentence([d.id for d in self.app.config.devices if d.serial in shared])

    def shared_warning(self, device_id: str) -> dict[str, str]:
        """What an answer that adds receiver ``device_id`` carries while another dongle on USB
        has its serial: ``warning``, the same sentence as the hub's problem, and ``guide``, where
        the hardware guide says how to give each its own. Nothing otherwise. The add itself
        succeeds: which dongle opens for it isn't certain, and the person decides."""
        d = next((d for d in self.app.config.devices if d.id == device_id), None)
        if d is None or d.serial not in self.shared_serials(fresh=True):
            return {}
        return {"warning": shared_sentence([device_id]) or "", "guide": SHARED_GUIDE}

    def new_dongles(self) -> list[dict[str, str]]:
        """Dongles on USB that no receiver uses yet (listing them opens none)."""
        from wavescribe.sources.sdr import recent_dongles

        known = {d.serial for d in self.app.config.devices}
        return [d for d in recent_dongles() if d["serial"] not in known]

    def offered_dongles(self, held: dict[str, Any] | None = None) -> dict[str, Any]:
        """The dongles to offer (``dongles``, each with what else holds it) and, beside them,
        ``usb_words`` for when there are none."""
        held = self.held_elsewhere() if held is None else held
        new = self.new_dongles()
        return {
            "dongles": [{**d, "held_elsewhere": held.get(d["serial"])} for d in new],
            **self.usb_words(new, held),
        }

    def usb_words(
        self, dongles: list[dict[str, str]], held: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """What the page says where it offers no dongle: why the listing failed (``listing``,
        only when it did), how many RTL-SDR dongles macOS itself sees on USB (``usb_seen``,
        receivers set up included; None where it can't be told), and what holds those of them
        that neither the listing nor a receiver accounts for (``usb_held``). macOS's count
        comes from the reading of the USB registry ``held_elsewhere`` keeps, never one more."""
        from wavescribe.sources.sdr import last_listing_error

        held = self.held_elsewhere() if held is None else held
        known = {d["serial"] for d in dongles} | {d.serial for d in self.app.config.devices}
        failure = last_listing_error()
        return {
            **({"listing": failure} if failure else {}),
            "usb_seen": getattr(held, "seen", None),  # a stand-in's plain dict: unknown
            "usb_held": [why for serial, why in held.items() if serial not in known],
        }

    # -- what is kept of each class of radio (the user decides; docs/RADIO.md) --------------

    def _policy_changes(self) -> dict[str, dict[str, Any]]:
        """The file's [radio.policy] with the page's over it: what differs from the defaults."""
        out: dict[str, dict[str, Any]] = {}
        page = (self.app.settings.get("radio") or {}).get("policy") or {}
        for layer in (self.app.base.radio_policies, page):
            for cls, changes in layer.items():
                out.setdefault(cls, {}).update(changes)
        return out

    def set_policy(self, cls: str, changes: dict[str, Any], *, online: bool = False) -> None:
        """Change what is kept of a kind of radio. Keeping more than its default, or letting it
        leave this Mac, is refused (code ``unconfirmed``, with the ``act``, the sentence and the
        route that confirms it) until the person has confirmed it for the kind: the page asks
        then, once (radio/confirmations.py). Changing a kind's time answers what was held.
        ``online``: the call is the switch for whether this kind of radio may go to a model
        online (outside/manage.py), which no other change of what is kept makes."""
        from wavescribe.radio import confirmations
        from wavescribe.settings import apply_radio_policies

        if "online" in changes and not online:
            raise RadioError(
                "whether a kind of radio may go to a model online is its own switch: "
                f"POST /api/v1/online/{cls}",
                "own_switch",
            )
        try:
            changes = check_policies({cls: changes}, "radio rules")[cls]
        except ValueError as e:
            raise RadioError(str(e)) from e
        if cls == "digital" and changes.get("audio") is True:  # its days: its finds
            from wavescribe.radio.offers import NOTHING_TO_KEEP

            raise RadioError(NOTHING_TO_KEEP, "nothing_to_keep")
        for act in confirmations.wanted(cls, changes):
            if not confirmations.confirmed(cls, act):
                e = confirmations.Unconfirmed(cls, act)
                raise RadioError(str(e), e.code, **e.extra)

        def mutate(d: dict[str, Any]) -> None:
            d.setdefault("radio", {}).setdefault("policy", {}).setdefault(cls, {}).update(changes)

        self.app.settings.update(mutate)
        if "text_days" in changes:
            self.app.policies.drop_held(self.app.settings.update, cls)
        apply_radio_policies(self.app.base, self.app.settings.snapshot(), self.app.policies)
        self._prune_soon()

    def _prune_soon(self) -> None:
        """A shorter time for a class takes effect within a minute, not at the next scheduled
        prune; what scans found of private radio, at once. What a take-back would remove is
        counted again."""
        with self._back_lock:
            self._back.clear()
        self.prune_finds()
        if self.app.store is not None:
            self.app.store.prune_soon()

    def prune_finds(self, *, carry: bool = True) -> None:
        """What scans found of private radio, as long as its text is kept, and of digital
        radio, as long as its finds' frequencies and times are (``Catalog.prune``): the store's
        own retention where they are kept like a station's words. ``carry``: what is no longer
        kept stays in memory for this run (False at start: it is just gone)."""
        days = text_days(getattr(self.app, "store", None))
        if not carry:  # at start: what an earlier region, or version, filed under another kind
            self.catalog.reregion(self.region()[0], carry=False)
        for kind in ("private", "digital"):
            try:
                self.catalog.prune(days.get(kind, 0), self.region()[0], carry=carry, kind=kind)
            except Exception:  # a full disk: tried again at the next prune
                log.exception("%s finds not pruned", kind)

    def reset_policies(self) -> None:
        """Back to the defaults (and the stations file's [radio.policy], if it has one)."""
        from wavescribe.settings import apply_radio_policies

        self.app.settings.update(lambda d: (d.get("radio") or {}).pop("policy", None))
        self.app.policies.drop_held(self.app.settings.update)  # answered: back to the defaults
        apply_radio_policies(self.app.base, self.app.settings.snapshot(), self.app.policies)
        self._prune_soon()

    def set_region(self, region: str | None) -> dict[str, Any]:
        """Choose the band plan. A station the new region would put in a less strict class
        keeps the one it has (``privacy_floor``) until the user confirms the new class on the
        page, with the same acknowledgement as tuning it: a region alone never loosens. What was
        found takes the stricter kind the new plan gives its place, and goes where that kind's
        finds aren't kept: how many places went (``finds_not_kept``) and what that did, in a
        sentence (``says``, ``words.finds_not_kept``; None when none went)."""
        if region is not None and region not in REGIONS:
            raise RadioError(f"There is no region {region!r}: choose {', '.join(REGIONS)}.")
        from wavescribe.config import ConfigError, radio_policy

        floors = {}
        for s in self.app.config.stations:
            if s.sdr is None:
                continue
            try:
                hz, width = s.sdr.policed(region)  # a watch: its strictest channel
                new, _ = radio_policy(hz, s.sdr.mode, region, True, s.id, width)
            except ConfigError:
                continue
            if s.privacy != new and bandplan.stricter_kind(s.privacy, new) == s.privacy:
                floors[s.id] = s.privacy
        page = {e.get("id") for e in self.app.settings.get("station") or []}
        was = self.region()[0]

        def mutate(d: dict[str, Any]) -> None:
            radio = d.setdefault("radio", {})
            if region:
                radio["region"] = region
            else:
                radio.pop("region", None)
            for sid, cls in floors.items():
                if sid in page:
                    entry = next(e for e in d["station"] if e.get("id") == sid)
                else:
                    entry = d.setdefault("overrides", {}).setdefault(sid, {})
                entry["privacy_floor"] = cls

        self.app.settings.update(mutate)
        self.app._reload()
        # What was found takes the new kinds: the heard list, and the marks, read by their
        # keeper or still only kept.
        region_now = self.region()[0]
        went = self.catalog.reregion(region_now)
        if (marks := self.app.marks_made()) is not None:
            went |= marks.set_region(region_now)
        else:
            store = getattr(self.app, "store", None)
            went |= reregion_kept(store, was, region_now, self._clock())
        gone = places(went)  # as Found counts places
        if gone:
            event(log, "region_finds_not_kept", region=region_now, finds=gone)
        return {"finds_not_kept": gone, "says": finds_not_kept(went)}

    # -- what the person confirmed for each kind (radio/confirmations.py) ------------------------

    def confirmations(self) -> dict[str, Any]:
        """The confirmations (``confirmations.view``), each given one with what taking it back
        does now (``taking_back``) and the number its DELETE would answer as ``count``
        (``taking_back_count``), both from ``_taking_back``; None where it isn't given."""
        from wavescribe.radio import confirmations

        view = confirmations.view()
        for kind, entry in view["kinds"].items():
            back = {
                act: None if given is None else self._taking_back(kind, act)
                for act, given in entry["acts"].items()
            }
            entry["taking_back"] = {act: b and b[0] for act, b in back.items()}
            entry["taking_back_count"] = {act: b and b[1] for act, b in back.items()}
        return view

    def _taking_back(
        self, kind: str, act: str, *, fresh: bool = False
    ) -> tuple[str, int, dict[str, int]]:
        """What taking back ``act`` on ``kind`` would do now: its sentence
        (``confirmations.taking_back``), how many it stops or removes (``count``: the stations
        and watches switched off for ``listen``; for ``keep_more``, all it removes, so 0 exactly
        when its sentence says it removes nothing; none for ``send_out``) and, for
        ``keep_more``, what it removes (``Store.taken_back``). ``fresh``: counted now, not from
        the last BACK_S."""
        from wavescribe.radio import confirmations

        if act == "listen":
            of_kind = [
                st for st in self.app.config.stations if st.sdr is not None and st.privacy == kind
            ]
            watches = sum(1 for st in of_kind if st.sdr.watch is not None)
            said = confirmations.taking_back(
                kind, act, stations=len(of_kind) - watches, watches=watches
            )
            return said, len(of_kind), {}
        if act != "keep_more":
            return confirmations.taking_back(kind, act), 0, {}
        now = self._clock.monotonic()
        with self._back_lock:
            hit = self._back.get(kind)
        if hit is not None and not fresh and now - hit[0] < BACK_S:
            _, said, removes = hit
        else:
            store = getattr(self.app, "store", None)
            removes = (
                {}
                if store is None
                else store.taken_back(
                    kind, before=confirmations.back_before(kind, store.prune_now())
                )
            )
            said = confirmations.taking_back(kind, act, removes=removes)
            with self._back_lock:
                self._back[kind] = (now, said, removes)
        return said, sum(removes.values()), removes

    def confirm(self, kind: str, act: str, by: str) -> dict[str, Any]:
        """The person confirms ``act`` on ``kind`` (``by``: page, cli, token <id>), their own
        act each time: kept, and put into effect at once (what they chose to keep or send out
        that waited, the stations of that kind that waited). The answer is the confirmations,
        with ``given``: false when it was given already."""

        self._check_kind_act(kind, act)
        try:
            given = self.app.policies.record(self.app.settings.update, kind, act, by)
        except Refusal as e:
            raise RadioError(str(e), e.code, **e.extra) from e
        self.app._reload()  # the stations, the policies and what leaves, as confirmed now
        with self._back_lock:
            self._back.pop(kind, None)
        return {**self.confirmations(), "given": given}

    def withdraw_confirmation(self, kind: str, act: str, by: str) -> dict[str, Any]:
        """Take a confirmation back, as easily as it was given, and say what that stopped:
        ``listen``: the stations of that kind (switched off until confirmed again), and the ear
        or a hand-tuned receiver playing it; ``keep_more``: its words back to the default days
        and all its sound, removed within a minute (``removes``); ``send_out``: it no longer
        leaves this Mac, its alerts included (amateur radio's still leave, without the words).
        The answer is the confirmations, with
        ``withdrawn`` (false: it wasn't given), ``stopped``, and ``taking_back`` and ``count``
        as counted just before (``_taking_back``; None and 0 when nothing was withdrawn)."""
        from wavescribe.radio import confirmations

        self._check_kind_act(kind, act)
        running = set(self.app.running())
        of_kind = [
            s.id
            for s in self.app.config.stations
            if s.sdr is not None and s.privacy == kind and s.id in running
        ]
        given = confirmations.CONFIRMED.get(kind, {}).get(act) is not None
        said, count, removes = self._taking_back(kind, act, fresh=True) if given else (None, 0, {})
        try:
            withdrawn = self.app.policies.withdraw(self.app.settings.update, kind, act, by)
        except Refusal as e:
            raise RadioError(str(e), e.code, **e.extra) from e
        stopped: dict[str, Any] = {}
        if withdrawn and act == "listen":
            stopped = {"stations": of_kind, **self._stop_hearing(kind)}
        elif withdrawn and act == "keep_more":
            stopped = {"sound": True, "removes": removes}
        elif withdrawn:
            stopped = {"leaving": True}
        if withdrawn:
            self.app._reload()
            if act == "keep_more":
                # in effect now, spelled as the page and the API write it
                stopped["text_days"] = bandplan.days_out(bandplan.POLICIES[kind].text_days)
                self._drop_sound(kind)
            self._prune_soon()
        assistant = getattr(self.app, "assistant", None)
        if withdrawn and act == "send_out" and assistant is not None:
            assistant.changed()  # its online gate narrows: a prompt made before isn't sent
        return {
            **self.confirmations(),
            "withdrawn": withdrawn,
            "stopped": stopped,
            "taking_back": said if withdrawn else None,
            "count": count if withdrawn else 0,
        }

    def _drop_sound(self, kind: str) -> None:
        """All the sound kept of ``kind``, removed in the background (``Store.drop_sound``):
        keeping more of it was taken back, and what was kept goes, within a minute, as the
        take-back says. Turning its sound off under What's kept keeps it instead."""
        store = getattr(self.app, "store", None)
        if store is None or bandplan.POLICIES[kind].audio:
            return

        def run() -> None:
            try:
                store.drop_sound(kind)
            except Exception:  # a closed store: its files go with their lines' days
                log.exception("%s sound not removed", kind)

        threading.Thread(target=run, daemon=True, name=f"drop-sound-{kind}").start()

    def _stop_hearing(self, kind: str) -> dict[str, Any]:
        """The ear and the hand-tuned receivers playing radio of ``kind``, stopped; first, every
        scan's channels of it left out, so none stops on one after (``scans``: the receivers
        whose scans go on with their other channels; ``scans_stopped``: those with none left,
        which stopped and stay where they are)."""
        out: dict[str, Any] = {"ear": False, "tuned": [], "scans": [], "scans_stopped": []}
        ear = getattr(self.app, "_ear", None)
        live = getattr(self.app, "_live", None)
        left = ear.leave_out(kind) if ear is not None else None
        if left is not None:
            out["scans" if left[1] else "scans_stopped"].append(left[0])
        if live is not None:
            narrowed, stopped = live.leave_out(kind)
            out["scans"] += narrowed
            out["scans_stopped"] += stopped
        now = ear.view() if ear is not None else None
        if now is not None and now.get("stopped") is None and now.get("privacy") == kind:
            ear.stop()
            out["ear"] = True
        if live is not None:
            for device_id in list(live._rx):
                try:
                    tuned = live.state(device_id)
                except Exception:  # noqa: BLE001 - a receiver closed meanwhile
                    continue
                if (tuned or {}).get("privacy") == kind:
                    live.close(device_id)
                    out["tuned"].append(device_id)
        gone = set(out["tuned"]) | ({left[0]} if out["ear"] and left is not None else set())
        for key in ("scans", "scans_stopped"):  # stopped whole, they are said as such
            out[key] = [d for d in out[key] if d not in gone]
        return out

    @staticmethod
    def _check_kind_act(kind: str, act: str) -> None:
        from wavescribe.radio import confirmations

        if act not in confirmations.ACTS:
            raise RadioError(
                f"There is no confirmation {act!r}: the confirmations are "
                f"{', '.join(confirmations.ACTS)}.",
                "not_found",
            )
        if kind not in confirmations.NAMES:
            raise RadioError(
                f"There is no kind of radio {kind!r} that asks: the kinds are "
                f"{', '.join(confirmations.NAMES)}.",
                "not_found",
            )
        if kind == "digital" and act == "keep_more":
            from wavescribe.radio.offers import NOTHING_TO_KEEP

            raise RadioError(NOTHING_TO_KEEP, "nothing_to_keep")
        if not confirmations.asks(kind, act):
            raise RadioError(
                f"{act.replace('_', ' ').capitalize()} on "
                f"{confirmations.NAMES[kind]} asks "
                "nothing.",
                "bad_request",
            )

    # -- where to look around (radio/scope.py) ----------------------------------------------

    def _look_choice(self) -> list[str] | None:
        """The groups chosen to look around in (None: never chosen), from
        ``[radio.look_around]``."""
        raw = (self.app.settings.get("radio") or {}).get("look_around") or {}
        groups = raw.get("groups")
        return list(groups) if isinstance(groups, list) and groups else None

    def look_around(self) -> dict[str, Any]:
        """Where a look around looks (the radio view's ``look_around``): the groups chosen
        (null until chosen), the default (the groups of radio meant for everyone), the groups it
        looks at and those it doesn't, and ``refused``:
        why the choice can't be used now (a region changed since it was made), or null."""
        region, _ = self.region()
        chosen = self._look_choice()
        default = scope.default_groups(region)
        groups = chosen or default
        refusal = look_refusal(groups, region)
        free = [d.id for d in self.free_for_look()]
        estimate: tuple[float, str] | None = None
        if refusal is None:
            sc = scope.scope(groups, region)
            looked, not_looked = in_order(groups, sc.looked), list(sc.not_looked)
            with contextlib.suppress(RadioError):
                estimate = self.look_estimate(self._look_plan(region), len(free))
        else:
            looked, not_looked = [], [o.group.id for o in scope.offered(region)]
        names = {g.id: g.name for g in bandplan.groups()}
        return {
            "groups": chosen,
            "default": default,
            "confirmed": [],  # retired: choosing where to look asks nothing
            # Asked once: until a choice is kept the page asks where to look; then it says where
            # it looks, and "change" asks again.
            "ask": chosen is None,
            "looking_in": "Looking in: " + joined([names.get(g, g) for g in groups]),
            "looked": looked,
            "not_looked": not_looked,
            "refused": None
            if refusal is None
            else {"error": str(refusal), "code": refusal.code, **refusal.extra},
            # The receivers a look around would take now, and how long it would take on them:
            # about that, or at most that while FM is to be named and none of it was heard yet.
            # ``set_aside``: those it skips, set aside for another program.
            "free": free,
            "set_aside": self.set_aside_ids(),
            "estimate_s": estimate and estimate[0],
            "estimate_kind": estimate and estimate[1],
        }

    def set_look_around(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Choose where to look around (``POST /api/v1/radio/look_around``): ``groups``. A
        sweep asks no confirmation, whatever the kind of radio: it finds where signals are,
        never what they carry (radio/confirmations.py). A group that isn't one is refused
        (``unknown_group``), and so is one the region doesn't offer (``not_offered``). The
        answer is the radio view."""
        groups = raw.get("groups")
        if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
            raise RadioError(
                "Say where to look around as a list of groups of bands, such as "
                '["broadcast", "amateur"].',
                "bad_groups",
            )
        groups = list(dict.fromkeys(groups))
        if not groups:
            raise RadioError("Choose at least one group of bands to look around in.", "no_groups")
        region, _ = self.region()
        refusal = look_refusal(groups, region)
        if refusal is not None:
            raise refusal
        # Kept in the order given (the order they were chosen in): a look sweeps them so.
        self.app.settings.update(lambda d: _look_table(d).update(groups=groups))
        return self.view()

    def _look_plan(self, region: str, d: Any = None, tuner: Any = None) -> LookPlan:
        """A look around as it will run (with receiver ``d``, or with every free one): the
        choice kept (or the default), checked again now, since the region may have changed
        since it was made; refused as choosing it would be, before anything runs. The runs are
        clamped to what the tuner reaches, as a scan of everything is."""
        groups = self._look_choice() or scope.default_groups(region)
        refusal = look_refusal(groups, region)
        if refusal is not None:
            raise RadioError(f"Look around can't start. {refusal}", refusal.code, **refusal.extra)
        sc = scope.scope(groups, region)
        runs = tuple(runs_within(sc.bands, region, tuner))
        names = {g.id: g.name for g in bandplan.groups()}
        if not runs:
            who = f"Receiver {receiver_name(d.id)} doesn't" if d is not None else "No receiver can"
            raise RadioError(
                f"{who} tune any band of {', '.join(names[g] for g in sc.looked)}.", "out_of_band"
            )
        swept = {b.id for r in runs for b in r.bands}
        looked = tuple(
            g
            for g in in_order(groups, sc.looked)
            if any(b.group == g and b.id in swept for b in sc.bands)
        )
        not_looked = tuple(o.group.id for o in scope.offered(region) if o.group.id not in looked)
        what = "Look around: " + ", ".join(names[g] for g in looked)
        return LookPlan(runs, looked, not_looked, what)

    # -- scanning ---------------------------------------------------------------------------

    def _device(self, device_id: str) -> Any:
        d = next((x for x in self.app.config.devices if x.id == device_id), None)
        if d is None:
            raise RadioError(f"There is no receiver {device_id!r}.", "no_receiver")
        return d

    def start_scan(
        self, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """Start a scan. ``kinds``: as ``receivers`` takes it, for what its refusal and its
        answer name as running there."""
        from wavescribe import terms

        # Never on a home where the terms of use were never accepted, however it is asked: the
        # last guard. A new start waits for them as they are now at its route (``gate``).
        terms.check("receiver", carrying_on=True)
        if self.app.paused_since is not None:
            raise RadioError(PAUSED_SCAN, "paused")
        d = self._device(str(raw.get("device") or ""))
        self._refuse_busy(d, raw, kinds=kinds)  # at once; again once claimed, which holds
        region, _ = self.region()
        band = raw.get("band")
        tuner = tuner_for(d.serial)
        plan = self._look_plan(region, d, tuner) if band == LOOK_AROUND else None
        swept: tuple[int, int] | None = None
        try:
            if plan is not None:
                start, stop, what = plan.runs[0].lo_hz, plan.runs[-1].hi_hz, plan.what
            elif band == "all":
                start, stop = scanner.SWEEP_LIMITS_HZ
                if tuner is not None:  # its own range, within what a sweep may cover
                    start, stop = max(start, tuner.span[0]), min(stop, tuner.span[1])
                # From 24 MHz up: shortwave is scanned by its bands, at their resolution.
                what = f"{mhz_text(start / 1e6)} to {mhz_text(stop / 1e6)} MHz"
            elif band:
                own = reach(d.serial)  # medium wave and shortwave too, with an upconverter
                start, stop = scanner.band_range(str(band), region, own)
                swept = scanner.band_sweep(str(band), region, own)  # its edge channels whole
                what = region_band(str(band), region).name  # band_range found it
            else:
                start = frequency_hz(raw["start_mhz"])
                stop = frequency_hz(raw["stop_mhz"])
                for hz in (start, stop):
                    try:
                        check_tunable(hz, reach(d.serial))
                    except ValueError as e:
                        raise scanner.NotReached(str(e)) from e
                what = f"{mhz_text(start / 1e6)} to {mhz_text(stop / 1e6)} MHz"
        except scanner.NotReached as e:  # the receiver's tuner doesn't go there
            raise RadioError(sentence(f"what to scan: {e}"), "not_reached") from e
        except (KeyError, TypeError, ValueError, scanner.ScanError) as e:
            raise RadioError(sentence(f"what to scan: {e}")) from e
        # Given, as given; else its own, capped through its upconverter (``bandplan.gain_at``).
        own = gain_at(d.gain_db, start, stop, d.hf_gain_db, switch_of(d.serial))[0]
        gain = float(raw.get("gain_db") or own)
        rds = bool(raw.get("rds", True))
        watch_s = max(0.0, min(3600.0, float(raw.get("watch_minutes") or 0) * 60))
        learn = bool(raw.get("learn_spurs"))
        if plan is not None:  # one pass over each run, never a watch; spurs are learnt alone
            watch_s, learn = 0.0, False
        with self._lock:
            if self._job is not None and self._job.running:
                other = receiver_name(self._job.device)
                raise RadioError(
                    f"Receiver {other} is already scanning: one scan runs at a "
                    "time. Wait for it, or stop it.",
                    "scanning",
                )
            # Claimed first: no kept station starts there between this look at what runs there
            # and the scan.
            with claiming(self.app, d.id, "a scan"):
                rx = self._refuse_busy(d, raw, kinds=kinds)
                paused = self._pause(d, rx, take_live=True) if rx["busy"] else None
                cancel = threading.Event()
                self._cancel = cancel
                # The receiver by its id, and its dongle by the serial's last digits only:
                # the job's words can be pasted anywhere (the full serial is in ``receivers``).
                self._job = job = ScanJob(
                    d.id,
                    {
                        "serial": masked_serial(d.serial),
                        "band": band,
                        "what": what,
                        "start_mhz": start / 1e6,
                        "stop_mhz": stop / 1e6,
                        "gain_db": gain,
                        "done": 0,
                        "total": 1,
                        "started": self._clock(),
                        "signals": [],
                        "spectrum": None,
                        "error": None,
                        "watch_s": watch_s,
                        "learn_spurs": learn,
                        "paused": rx["busy"] if paused else [],
                        # What it paused, by id (``_pause``), for whoever reads the scan after.
                        "_paused": stopped(paused, rx["busy"]),
                        "_swept": swept,  # the range its sweep covers (``scanner.scan``)
                        # Where a look around looks, and the stretches it sweeps, lowest first.
                        "look_around": None
                        if plan is None
                        else {
                            "looked": list(plan.looked),
                            "not_looked": list(plan.not_looked),
                            "runs": [
                                {
                                    "lo_mhz": r.lo_hz / 1e6,
                                    "hi_mhz": r.hi_hz / 1e6,
                                    "bands": [b.id for b in r.bands],
                                }
                                for r in plan.runs
                            ],
                        },
                    },
                )
        lift(self.app, d.id)  # the person's use of it: a cover they moved it off may be asked again
        args = (
            d.serial,
            start,
            stop,
            region,
            gain,
            d.ppm,
            rds,
            watch_s,
            learn,
            cancel,
            paused,
            plan,
        )
        job.start_thread(self._run, *args, name="radio-scan")
        return self.scan_status(kinds=kinds)  # type: ignore[return-value]

    def _refuse_busy(
        self, d: Any, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """The receiver as ``receivers`` lists it, unless it runs something a scan would stop
        and ``pause`` wasn't asked for, or a look around sweeps with it, or it is set aside,
        or being checked. The refusal names what runs as ``receivers(kinds=kinds)`` does."""
        self.refuse_aside(d.id)
        if self.checking(d.id):
            raise RadioError(
                f"Receiver {receiver_name(d.id)} is being checked: wait for the "
                "check, or stop it, or scan with another receiver.",
                "checking",
            )
        if self.holding(d.id) is not None:
            raise RadioError(
                f"Receiver {receiver_name(d.id)} is looking around: wait for the "
                "look, or stop it, or scan with another receiver.",
                "looking",
            )
        rx = next(r for r in self.receivers() if r["id"] == d.id)
        if rx["busy"] and not raw.get("pause"):
            told = next(r for r in self.receivers(kinds=kinds) if r["id"] == d.id)["busy"]
            raise RadioError(
                f"Receiver {receiver_name(d.id)} is running {joined(told)}. Pause "
                f"{them(told)} for the scan, or scan with another receiver.",
                "busy",
                holders=told,
            )
        return rx

    def _pause(self, d: Any, rx: dict[str, Any], *, take_live: bool = False) -> dict[str, Any]:
        """Stop what holds a receiver, for a scan; ``_resume`` starts it again. ``take_live``
        also ends listening by hand on it, and what that had paused waits for the scan."""
        from wavescribe.admin import _monitors, monitor
        from wavescribe.sources import sdr

        carried: dict[str, Any] = {}
        live = getattr(self.app, "_live", None)
        if take_live and live is not None and live.is_open(d.id):
            carried = live.close(d.id, resume=False) or {}
            rx = next(r for r in self.receivers() if r["id"] == d.id)
        stations = [s["id"] for s in rx["stations"] if s["running"]]
        watching = d.id in _monitors
        for sid in stations:
            self.app.pipeline.remove_station(sid, wait=10)
        if watching:
            monitor(self.app, d.id, False)
        deadline = self._clock() + 5
        while not sdr.forget_device(d.serial) and self._clock() < deadline:
            self._clock.sleep(0.1)
        return {
            "device": d.id,
            "stations": sorted({*stations, *carried.get("stations", [])}),
            "monitor": watching or bool(carried.get("monitor")),
        }

    def _resume(self, paused: dict[str, Any] | None) -> None:
        """A scan or the hand tuner let a receiver go: what it paused starts again, and any
        kept station that waited for the receiver meanwhile."""
        from wavescribe.admin import AdminError, monitor

        if self.app.keeper.closed:  # the app ends: nothing starts again
            return
        if paused and self.app.hold_for_resume(paused):  # paused: they wait for resume
            return
        here = {s.id for s in self.app.config.stations}
        for sid in (paused or {}).get("stations", []):
            if sid in here and sid in self.app.unavailable and not self.app._waits(sid):
                self.app.stop_station(sid)  # switched off meanwhile: it stays off
        # The rest are kept: started where a receiver hears them, as they ran (listen-only
        # stays so), and with them what the receiver comes back to (radio/keeper.py).
        self.app.keeper.reconcile()
        if paused and paused["monitor"]:
            with contextlib.suppress(AdminError):
                monitor(self.app, paused["device"], True)

    def _run(
        self,
        serial: str,
        start: int,
        stop: int,
        region: str,
        gain: float,
        ppm: int,
        rds: bool,
        watch_s: float,
        learn: bool,
        cancel: threading.Event,
        paused: dict[str, Any] | None = None,
        plan: LookPlan | None = None,
    ) -> None:
        job = self._job
        assert job is not None

        def progress(p: scanner.Progress) -> None:
            job.fields.update(done=p.done, total=p.total, note=p.note)
            if p.signals:
                job.fields["signals"] = [s.to_dict() for s in p.signals]
            if p.phase != "done":  # the sweep's own isn't the job's: once what it found is kept
                job.phase = p.phase

        try:
            if plan is not None:
                self._look(serial, plan, region, gain, ppm, rds, cancel, progress)
                return
            if learn:
                sw, freqs = scanner.learn_spurs(
                    serial, start, stop, gain_db=gain, ppm=ppm, on_progress=progress, cancel=cancel
                )
                self.catalog.save_spurs(serial, freqs, start, stop)
                job.fields.update(
                    spurs=len(freqs),
                    spectrum=sw.downsampled(),
                    seconds=round(self._clock() - job.fields["started"]),
                )
                job.phase = "done"  # once what it says is there
                return
            sw, signals = scanner.scan(
                serial,
                start,
                stop,
                region,
                gain_db=gain,
                ppm=ppm,
                rds=rds,
                watch_s=watch_s,
                spurs=self.catalog.spurs(serial),
                on_progress=progress,
                cancel=cancel,
                sweep_range=job.fields.get("_swept"),
            )
            self.catalog.record(
                signals,
                serial=serial,
                start_hz=start,
                stop_hz=stop,
                sweep=sw,
                device=job.device,
                what=job.fields["what"],
                region=region,
            )
            if self.app.store is not None:
                self.app.store.achievements.scan_named(signals)
            if job.fields["band"] not in (None, "all"):  # a band's sweep: its finds are marks
                self._marks_from([(sw, signals, start, stop)])
            job.fields.update(
                signals=[s.to_dict() for s in signals],
                spectrum=sw.downsampled(),
                seconds=round(self._clock() - job.fields["started"]),
            )
            job.phase = "done"
        except scanner.Cancelled:
            job.fields["error"], job.phase = "cancelled", "error"
        except Exception as e:  # noqa: BLE001 - the scan runs in its own thread: whatever stops it is the job's error
            job.fields["error"], job.phase = str(e), "error"
        finally:
            self._resume(paused)

    def _look(
        self,
        serial: str,
        plan: LookPlan,
        region: str,
        gain: float,
        ppm: int,
        rds: bool,
        cancel: threading.Event,
        progress: Callable[[scanner.Progress], None],
    ) -> None:
        """``_run`` for a look around: every run swept, what it found kept as a scan's is, and
        each run's spectrum saved as a scan of its own."""
        job = self._job
        assert job is not None
        order = plan.sweep_order()  # swept in the person's order, then kept lowest first
        spectra: list[dict[str, Any] | None] = [None] * len(plan.runs)

        def shown(p: scanner.Progress) -> None:  # each run's picture as soon as it is swept
            if p.spectrum is not None and p.run is not None:
                spectra[order[p.run]] = p.spectrum
                job.fields["spectra"] = list(spectra)
            progress(p)

        swept = scanner.scan_runs(
            serial,
            [plan.runs[k] for k in order],
            region,
            gain_db=gain,
            ppm=ppm,
            rds=rds,
            spurs=self.catalog.spurs(serial),
            on_progress=shown,
            cancel=cancel,
        )
        parts = [part for _, part in sorted(zip(order, swept, strict=True), key=lambda x: x[0])]
        signals = sorted((s for _, found in parts for s in found), key=lambda s: s.freq_hz)
        now = self._clock()
        self.catalog.record(
            signals,
            serial=serial,
            start_hz=plan.runs[0].lo_hz,
            stop_hz=plan.runs[-1].hi_hz,
            now=now,
            device=job.device,
            what=job.fields["what"],
            ranges=[(r.start_hz, r.stop_hz) for r in plan.runs],
        )
        for k, (sw, found) in enumerate(parts):
            self.catalog.save_scan(
                now, serial, sw, found, job.device, job.fields["what"], part=k, region=region
            )
        if self.app.store is not None:
            self.app.store.achievements.scan_named(signals)
        self._marks_from(
            [
                (sw, found, r.start_hz, r.stop_hz)
                for (sw, found), r in zip(parts, plan.runs, strict=True)
            ],
            t=now,
        )
        job.fields.update(
            signals=[s.to_dict() for s in signals],
            spectrum=None,
            spectra=[sw.downsampled() for sw, _ in parts],
            seconds=round(self._clock() - job.fields["started"]),
        )
        job.phase = "done"

    def _marks_from(
        self,
        parts: Sequence[tuple[Any, Sequence[Any], int, int]],
        *,
        keep: Callable[[Any], bool] | None = None,
        t: float | None = None,
    ) -> None:
        """A sweep's finds, each stretch's (its sweep, its signals, its edges), as marks
        (``MarkKeeper.swept``). Marks are drawn, never needed: the scan is done all the same."""
        try:
            for sw, found, lo, hi in parts:
                self.app.marks.swept(sw, found, lo, hi, keep=keep, t=t)
        except Exception:
            log.exception("a sweep's finds not marked")

    # -- one look around over every free receiver (radio/look.py) ----------------------------

    def free_for_look(self, claimed: str | None = None, *, prefer: bool = True) -> list[Any]:
        """The receivers a look around may take now, in config order: plugged in and running
        nothing: writing no station, not covering for another, no spectrum watch, not tuned by
        hand, not under the ear, not held by a scan, a look or another program, with no
        trouble; none while listening is paused. ``claimed``: a receiver the look has just
        claimed to take it, counted as free of that claim. ``prefer``: only those set to look
        around (radio/roles.py) while one of them is free or held by the look; with none, every
        free one, and ``look_fallback`` says so."""
        from wavescribe.radio.look import BY
        from wavescribe.radio.roles import prefer_for_look

        if self.app.paused_since is not None:
            return []
        busy = self.busy(claimed)
        rs = {r.id: r for r in self.app.keeper.receivers(self.app.config)}
        out = [
            d
            for d in self.app.config.devices
            if d.id in rs and rs[d.id].connected and d.id not in busy
        ]
        if not prefer:
            return out
        held = {i for i, r in rs.items() if r.held_by == BY}
        out, self.look_fallback = prefer_for_look(self.app, out, held)
        return out

    def looked_with(self) -> frozenset[str]:
        """The receivers a look around's walk carries, and those lent to be looked at
        (radio/ear.py ``look_there``): writing nothing, a probe may listen on them."""
        from wavescribe.radio.ear import LOOK_BY

        if self.app.paused_since is not None:
            return frozenset()
        look = self._look_job
        out = set(look.walkers) if look is not None and look.running else set()
        ear = getattr(self.app, "_ear", None)
        if ear is not None:
            out |= {d.id for d in self.app.config.devices if ear.lent_to(d.id) == LOOK_BY}
        return frozenset(out)

    def busy(
        self, claimed: str | None = None, *, kinds: Collection[str] | None = None
    ) -> dict[str, tuple[str, str]]:
        """Why each plugged-in receiver isn't free (``free_for_look``): a code (``paused``,
        ``held``, ``writing``, ``covering``, ``spectrum``, ``tuned``, ``ear``, ``trouble``,
        ``elsewhere``) and the rest of a sentence after its name ("is writing Valley Talk", "is
        held by a look around"…). Receivers free, and those not plugged in, aren't in it.
        ``claimed``: as ``free_for_look``'s. ``kinds``: what it writes is named as
        ``words.told_names`` names it for a caller given those kinds."""
        from wavescribe.admin import _monitors
        from wavescribe.radio.look import BY
        from wavescribe.sources.sdr import trouble_of

        keeper, config = self.app.keeper, self.app.config
        writing: dict[str, list[Any]] = {}
        by_id = {s.id: s for s in config.stations}
        for sid, rid in keeper.writing(config).items():
            writing.setdefault(rid, []).append(
                by_id.get(sid) or SimpleNamespace(name=sid, privacy=None)
            )
        writes = {rid: told_names(ss, kinds) for rid, ss in writing.items()}
        rs = {r.id: r for r in keeper.receivers(config)}
        elsewhere = self.held_elsewhere()
        live, ear = getattr(self.app, "_live", None), getattr(self.app, "_ear", None)
        heard = ear._receiver() if ear is not None and ear.playing() else None
        paused = self.app.paused_since is not None
        out: dict[str, tuple[str, str]] = {}
        for d in config.devices:
            r = rs.get(d.id)
            if r is None or not r.connected:
                continue
            covering = keeper.covering_of(d.id)
            why = (
                ("paused", "waits while listening is paused")
                if paused
                else ("held", f"is held by {r.held_by}")
                if r.held_by is not None and not (d.id == claimed and r.held_by == BY)
                else ("writing", f"is writing {joined(writes[d.id])}")
                if d.id in writes
                else ("covering", f"is writing for receiver {receiver_name(covering['for'])}")
                if covering is not None and covering.get("for")
                else ("covering", "is writing for another receiver")
                if covering is not None
                else ("spectrum", "is showing its spectrum")
                if d.id in _monitors
                else ("tuned", "is tuned by hand")
                if live is not None and live.is_open(d.id)
                else ("ear", "is playing what you listen to")
                if d.id == heard
                else ("trouble", "isn't working right now")
                if trouble_of(d.serial) is not None
                else ("elsewhere", "is in use by another program")
                if d.serial in elsewhere
                else None
            )
            if why is not None:
                out[d.id] = why
        return out

    def reaches(self) -> dict[str, Tuner]:
        """Each receiver here, by id, with its tuner's reach (``Band.to_dict``)."""
        return {d.id: reach(d.serial) for d in self.app.config.devices}

    def tunes(self, device_id: str) -> tuple[tuple[int, int], ...]:
        """Where a receiver's tuner can be set: its own tuner's ranges once the dongle has said
        which it has (as ``Keeper.receivers``)."""
        return reach(self._device(device_id).serial).ranges

    def waiting_stations(self) -> set[str]:
        """The kept stations waiting now for a receiver that can't run or that something
        holds."""
        from wavescribe.radio.writer import HELD, UNPLUGGED

        keeper = self.app.keeper
        return {
            sid
            for sid, why in dict(keeper.waiting).items()
            if why in (HELD, UNPLUGGED) and sid in keeper.on
        }

    def station_names(self, ids: Sequence[str]) -> list[str]:
        names = {s.id: s.name for s in self.app.config.stations}
        return [names.get(i, i) for i in ids]

    def stations_of(self, ids: Sequence[str]) -> list[Any]:
        """The stations with these ids, each with its ``id``, ``name`` and ``privacy``: one
        no longer there by its id, of no kind known (``privacy`` None)."""
        by_id = {s.id: s for s in self.app.config.stations}
        return [by_id.get(i) or unknown([i])[0] for i in ids]

    def look_estimate(
        self, plan: LookPlan, receivers: int, rds: bool = True
    ) -> tuple[float, str] | None:
        """How long a look around takes on this many free receivers, in seconds, and what kind
        of estimate that is: each run's sweep (``scan.run_seconds``), and naming the FM
        stations the heard list knows in it, shared out as the look shares them
        (``look.schedule``): ``about``. Where FM is to be named and none of it was heard yet,
        how many stations there are isn't known before a first sweep: naming is counted as if
        every stretch of its FM band a dongle takes in at once held stations, the most it can
        take: ``at_most``. None when no receiver is free."""
        from wavescribe.radio.look import schedule

        if receivers <= 0:
            return None
        seconds, kind = [], "about"
        for r in plan.runs:
            naming, most = self.naming_guess(r) if rds else (0.0, False)
            kind = "at_most" if most else kind
            seconds.append(scanner.run_seconds(r) + naming)
        return round(schedule(seconds, receivers), 1), kind

    def naming_guess(self, r: Any) -> tuple[float, bool]:
        """How long naming the FM stations of run ``r`` from their RDS should take, before its
        sweep has found them: those the heard list knows in it, else as if every channel of its
        FM band held one (the most it can take: True). Nothing for a run without FM."""
        if not any(b.mode == "wfm" for b in r.bands):
            return 0.0, False
        mine = [
            int(e["freq_hz"])
            for e in self.catalog.entries()
            if e.get("mode") == "wfm"
            and e.get("privacy") == "broadcast"
            and r.start_hz <= int(e["freq_hz"]) <= r.stop_hz
        ]
        if mine:
            return scanner.naming_seconds(mine), False
        every = [
            f
            for b in r.bands
            if b.mode == "wfm"
            for f in range(
                max(b.start_hz, r.start_hz),
                min(b.stop_hz, r.stop_hz) + 1,
                int(b.step_hz or FM_STEP_HZ),
            )
        ]
        return scanner.naming_seconds(every), True

    def start_look(
        self, raw: dict[str, Any], *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """``POST /api/v1/radio/look``: look around with every free receiver
        (radio/look.py). ``groups`` (optional) chooses where first, as
        ``POST /api/v1/radio/look_around`` does, and is refused the same way; ``rds``
        (default true) names FM stations; ``walk`` (default false) walks the receivers' own
        sessions over what was swept afterwards (radio/walk.py). ``receivers`` (optional): only
        these look, whatever their role (a receiver's own "look around with this one alone");
        refused with code
        ``bad_receiver`` when one isn't known, and ``no_receiver`` (saying why) when none of
        them is free. Refused while listening is paused, while a look runs, and when no
        receiver is free (``set_aside`` when one set aside would have been), and on a home where
        the terms of use were never accepted (``terms``, as ``start_scan``). ``kinds``: what
        its refusal says a receiver writes, as ``busy`` takes them."""
        from wavescribe import terms
        from wavescribe.radio.look import Look

        terms.check("receiver", carrying_on=True)

        if self.app.paused_since is not None:
            raise RadioError(PAUSED_LOOK, "paused")
        only = self._chosen(raw.get("receivers"))
        places = self._places(raw.get("places"))
        if raw.get("groups") is not None and places is None:
            self.set_look_around({"groups": raw["groups"]})
        region, _ = self.region()
        rds = bool(raw.get("rds", True))
        with self._lock:
            if self._look_job is not None and self._look_job.running:
                raise RadioError(
                    "A look around is under way: one at a time. Wait for it, or stop it.", "looking"
                )
            plan = self._look_plan(region)
            free = self.free_for_look(prefer=only is None)
            if only is not None:  # the person chose: their role doesn't matter
                free = [d for d in free if d.id in only]
                if not free:
                    busy = self.busy(kinds=kinds)
                    why = (
                        "; ".join(
                            f"receiver {receiver_name(i)} {busy[i][1]}" for i in only if i in busy
                        )
                        or "none is plugged in"
                    )
                    raise RadioError(
                        f"No receiver you chose is free to look around: {why}.",
                        "no_receiver",
                        receivers=only,
                    )
            if not free and (aside := self.set_aside_ids()):
                names = [receiver_name(i) for i in aside]
                said = (
                    f"receiver {names[0]} is"
                    if len(names) == 1
                    else f"receivers {joined(names)} are"
                )
                rest = (
                    "."
                    if len(aside) == len(self.app.config.devices)
                    else ", and each other one writes a station, covers for another, is tuned by "
                    "hand or played, or another program or a scan has it."
                )
                raise RadioError(
                    f"No receiver is free to look around: {said} set aside for "
                    f"another program{rest}",
                    "set_aside",
                    receivers=aside,
                )
            if not free:
                raise RadioError(
                    "No receiver is free to look around: each one writes a station, "
                    "covers for another, is tuned by hand or played, or another "
                    "program or a scan has it.",
                    "no_receiver",
                )
            tunes = {
                d.id: self.tunes(d.id)
                for d in self.app.config.devices
                if only is None or d.id in only
            }
            look = Look(
                self,
                plan,
                region,
                rds=rds,
                tunes=tunes,
                only=only,
                walk=bool(raw.get("walk", False)),
                places=places,
                estimate=None if places is not None else self.look_estimate(plan, len(free), rds),
            )
            if only is None and self.look_fallback:  # no receiver set to look around was free
                which = "receiver" if len(free) == 1 else "receivers"
                names = joined([receiver_name(d.id) for d in free])
                look.fallback = (
                    f"No receiver set to look around is free: it looks with {which} {names}."
                )
            self._look_job = look
        look.start(free)
        return look.view()

    def check_places(
        self, places: list[dict[str, Any]], receivers: list[str] | None = None
    ) -> dict[str, Any]:
        """Check given places again: a look with no sweep, a walk over only the windows that
        hold them (radio/walk.py ``at_places``), each place answered in the look's
        ``walk.places``: ``seen`` there on this visit or not, its ladder's ``rung`` and what it
        ``waits`` on. ``places``: ``{"mhz", "width_khz"?}`` each; ``receivers`` as
        ``start_look``'s. Refused as ``start_look`` is, and with ``bad_places``."""
        body: dict[str, Any] = {"places": places, "rds": False}
        if receivers is not None:
            body["receivers"] = receivers
        return self.start_look(body)

    def _places(self, raw: Any) -> list[tuple[int, int]] | None:
        """``places`` of ``POST /radio/look``: (frequency, width) in Hz each, or None."""
        if raw is None:
            return None
        bad = RadioError(
            'Give the places as [{"mhz": 145.5, "width_khz": 12.5}, …], 1 to '
            f"{PLACES_MAX} of them.",
            "bad_places",
        )
        if not isinstance(raw, list) or not 0 < len(raw) <= PLACES_MAX:
            raise bad
        out = []
        for p in raw:
            try:
                f = frequency_hz(p["mhz"])
                width = round(float(p.get("width_khz") or 0) * 1000)
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                raise bad from e
            if width < 0:
                raise bad
            out.append((f, width))
        return list(dict.fromkeys(out))

    def _chosen(self, raw: Any) -> list[str] | None:
        """``receivers`` of ``POST /radio/look``: the ids, each known, or None for any."""
        if raw is None:
            return None
        known = [d.id for d in self.app.config.devices]
        ids = [str(x).strip().lower() for x in raw] if isinstance(raw, list) else None
        if not ids:
            raise RadioError('Name the receivers to look around with, e.g. ["a"].', "bad_receiver")
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise RadioError(
                f"There is no receiver {unknown[0]!r}.", "bad_receiver", receiver=unknown[0]
            )
        return list(dict.fromkeys(ids))

    def close(self, timeout: float = 10.0) -> None:
        """Serve ends: a scan with one receiver (``/radio/scan``) and a look around stop, the
        rtl tools they started end with them (each is killed when its scan sees the cancel;
        one still running after ``timeout`` is terminated, then killed), and their receivers
        are free. Nothing is resumed: the keeper is closed by then."""
        self.cancel_scan()
        self.cancel_look()
        for run in list(self._checks.values()):
            run.check.cancel.set()
        self.wait_scan(timeout)
        self.wait_look(timeout)
        for run in list(self._checks.values()):
            run.wait(timeout)
        if scanner.stop_all():  # one didn't end in time: stopped now, its scan ends at once
            self.wait_scan(2.0)
            self.wait_look(2.0)

    def look_status(self, *, kinds: Collection[str] | None = None) -> dict[str, Any] | None:
        """The look around that runs or ran last; ``kinds`` as ``Look.view`` takes it."""
        return self._look_job.view(kinds=kinds) if self._look_job is not None else None

    def look_view(self, *, kinds: Collection[str] | None = None) -> dict[str, Any] | None:
        """``look_status`` as ``GET /radio/look`` gives it: each signal with its ``short``, the
        few words a label shows after its frequency (radio/marking.py ``shorts``)."""
        look = self.look_status(kinds=kinds)
        if look is not None and look.get("signals"):
            shorts = self.app.marks.shorts(look["signals"], kinds=kinds)
            look["signals"] = [
                {**s, "short": x} for s, x in zip(look["signals"], shorts, strict=True)
            ]
        return look

    def cancel_look(self) -> None:
        if self._look_job is not None:
            self._look_job.cancel()

    def wait_look(self, timeout: float) -> None:
        if self._look_job is not None:
            self._look_job.wait(timeout)

    def holding(self, device_id: str) -> str | None:
        """What of the radio service holds a receiver, for the keeper (``Keeper.held_by``): a
        look around, a check of its setup, or None."""
        from wavescribe.radio.look import BY

        if self._look_holds(device_id):
            return BY
        return CHECK_BY if self.checking(device_id) else None

    def _look_holds(self, device_id: str) -> bool:
        look = self._look_job
        return look is not None and look.holds(device_id)

    def looking(self, device_id: str) -> tuple[str | None, Any]:
        """What a look around does with receiver ``device_id`` now ("sweeping", "naming" or
        None), and while it names, the picture of its IQ (``receiver.IqLines``)."""
        look = self._look_job
        return look.looking(device_id) if look is not None else (None, None)

    def look_receivers(self) -> list[str]:
        """The receivers a look around holds that it may give up now (none while it gives one
        up already)."""
        look = self._look_job
        return look.held() if look is not None else []

    def give_up(self, device_id: str, stations: list[str]) -> bool:
        """The keeper, under its lock: let a receiver a look around holds go for the kept
        ``stations`` (``Look.give_up``)."""
        look = self._look_job
        return look.give_up(device_id, stations) if look is not None else False

    def set_aside(self, device_id: str) -> list[str]:
        """Receiver ``device_id`` is set aside: a look around sweeping with it hands its stretch
        on and lets it go (``Look.set_aside``), and a scan or a check of its setup with it is
        cancelled. What it ended: ``look``, ``scan``, ``check``."""
        look, out = self._look_job, []
        if look is not None and look.set_aside(device_id):
            out.append("look")
        if self.scanning(device_id):
            self.cancel_scan()
            out.append("scan")
        if self.checking(device_id):
            self.cancel_check(device_id)  # what it paused waits: the receiver is set aside
            out.append("check")
        return out

    def set_aside_ids(self) -> list[str]:
        """The receivers set aside for another program, in config order."""
        from wavescribe.radio.keeper import SET_ASIDE

        keeper = self.app.keeper
        return [d.id for d in self.app.config.devices if keeper.held_by(d.id) == SET_ASIDE]

    def refuse_aside(self, device_id: str) -> None:
        """RadioError ``set_aside`` if receiver ``device_id`` is set aside."""
        from wavescribe.radio.keeper import SET_ASIDE
        from wavescribe.sources.sdr import aside_words

        if self.app.keeper.held_by(device_id) == SET_ASIDE:
            raise RadioError(
                f"{aside_words(receiver_name(device_id))} Use it again first.",
                "set_aside",
                receiver=device_id,
            )

    def keep_finds(
        self, d: Any, plan: LookPlan, k: int, run: Any, sw: Any, found: list[Any], now: float
    ) -> None:
        """A look's run swept by receiver ``d``: what it found, kept as a scan's is (the heard
        list, judged missing only inside the run; a saved scan, part ``k``) and marked."""
        self.catalog.record(
            found,
            serial=d.serial,
            start_hz=run.lo_hz,
            stop_hz=run.hi_hz,
            now=now,
            device=d.id,
            what=plan.what,
            ranges=[(run.start_hz, run.stop_hz)],
        )
        self.catalog.save_scan(
            now, d.serial, sw, found, d.id, plan.what, part=k, region=self.region()[0]
        )
        self._marks_from([(sw, found, run.start_hz, run.stop_hz)], t=now)

    def scan_status(self, *, kinds: Collection[str] | None = None) -> dict[str, Any] | None:
        """The scan that runs or ran last. ``kinds`` as ``receivers`` takes it: what it paused
        (``paused``) names only stations of those kinds, and "a station", once, for any
        others."""
        scan = self._job
        if scan is None:
            return None
        job = scan.view()
        if job.get("paused"):
            job["paused"] = told_paused(
                job["paused"], scan.fields.get("_paused"), self.stations_of, kinds
            )
        return job

    def scanning(self, device_id: str) -> bool:
        """Whether a scan holds receiver ``device_id`` now."""
        job = self._job
        return job is not None and job.holds(device_id)

    def scan_running(self) -> bool:
        """Whether a scan runs now, with whichever receiver."""
        job = self._job
        return job is not None and job.running

    def cancel_scan(self) -> None:
        if self._cancel is not None:
            self._cancel.set()

    def wait_scan(self, timeout: float) -> None:
        """Wait up to ``timeout`` seconds for a scan to end, and its receiver to be let go."""
        job = self._job
        if job is not None:
            job.wait(timeout)

    # -- checking a receiver's setup (radio/check.py) ------------------------------------------

    def checking(self, device_id: str) -> bool:
        """Whether a check holds the receiver now (until it lets it go, before what it paused
        starts again)."""
        run = self._checks.get(device_id)
        return run is not None and run.holds(device_id)

    def check_view(self, device_id: str, *, kinds: Collection[str] | None = None) -> dict[str, Any]:
        """``GET …/receivers/<id>/check``: its last check (None before the first), and what a
        check would do now (``before``): the stations it stops for a while, about how long it
        takes, and why it can't run now (``refusal``), if it can't. ``kinds`` as
        ``ReceiverCheck.view`` and ``receivers`` take it."""
        from wavescribe.radio.check import estimate_s

        d = self._device(device_id)
        run = self._checks.get(d.id)
        try:
            self._refuse_check(d)
            refusal = None
        except RadioError as e:
            refusal = {"code": e.code, "error": str(e)}
        rx = next(r for r in self.receivers(kinds=kinds) if r["id"] == d.id)
        region, _ = self.region()
        return {
            "check": run.view(kinds=kinds) if run is not None else None,
            "before": {
                "pauses": [] if self.checking(d.id) else rx["busy"],
                "seconds": round(estimate_s(region)),
                "refusal": refusal,
            },
        }

    def _refuse_check(self, d: Any) -> None:
        """Why receiver ``d`` can't be checked now: listening is paused, or the person is using
        it (a look around, the ear, the hand tuner, a scan). Stations, the spectrum monitor and
        a waterfall are no reason: the check stops them and starts them again. Another program
        holding the dongle isn't one either: the check finds it (its ``open`` step)."""
        name = receiver_name(d.id)
        if self.app.paused_since is not None:
            raise RadioError(PAUSED_CHECK, "paused")
        self.refuse_aside(d.id)  # set aside for another program: Wavescribe doesn't open it
        if self._look_holds(d.id):
            raise RadioError(
                f"Receiver {name} is looking around: wait for the look, or stop "
                "it, then check the receiver.",
                "looking",
            )
        if self.scanning(d.id):
            raise RadioError(
                f"Receiver {name} is scanning: wait for the scan, or stop it, then "
                "check the receiver.",
                "scanning",
            )
        ear = getattr(self.app, "_ear", None)
        if ear is not None and ear.playing() and (ear.view() or {}).get("receiver") == d.id:
            raise RadioError(
                f"Receiver {name} plays what you are hearing: stop listening, then "
                "check the receiver.",
                "hearing",
            )
        live = getattr(self.app, "_live", None)
        if live is not None and live.is_open(d.id):
            raise RadioError(
                f"Receiver {name} is tuned by hand: stop listening, then check the receiver.",
                "live",
            )

    def start_check(
        self, device_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """``POST …/receivers/<id>/check``: check the receiver's setup in the background. What
        runs on it stops for the check and starts again after it; it asks nothing. While one
        runs on that receiver, its answer is that one. ``kinds`` as ``check_view`` takes it."""
        from wavescribe.radio.check import Check

        d = self._device(device_id)
        with self._lock:
            run = self._checks.get(d.id)
            if run is not None and run.running:
                return {"check": run.view(kinds=kinds)}
            self._refuse_check(d)  # at once; again once claimed, which is what holds
            with claiming(self.app, d.id, CHECK_BY):
                self._refuse_check(d)
                rx = next(r for r in self.receivers() if r["id"] == d.id)
                subject = self._check_subject(d, rx)
                paused = self._pause(d, rx) if rx["busy"] else None
                run = ReceiverCheck(
                    Check(subject),
                    list(rx["busy"]) if paused else [],
                    stopped=stopped(paused, rx["busy"]),
                    stations_of=self.stations_of,
                )
                self._checks[d.id] = run  # before the claim ends: the keeper sees it held
        run.start_thread(self._check, run, paused, name="radio-check")
        return {"check": run.view(kinds=kinds)}

    def cancel_check(
        self, device_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """``DELETE …/receivers/<id>/check``: stop it; what it paused starts again. ``kinds``
        as ``check_view`` takes it."""
        d = self._device(device_id)
        run = self._checks.get(d.id)
        if run is not None and run.running:
            run.check.cancel.set()
        return {"check": run.view(kinds=kinds) if run is not None else None}

    def _check(self, run: ReceiverCheck, paused: dict[str, Any] | None) -> None:
        try:
            run.check.run()
        finally:
            run.phase = "done"  # first: the keeper starts nothing on a receiver still held
            try:
                self._resume(paused)
            finally:
                run.restored = True

    def _check_subject(self, d: Any, rx: dict[str, Any]) -> Any:
        """What a check needs to know of receiver ``d``: its antenna as the person said it and
        who else it feeds, the stations kept on it, its learnt lines, how the other receivers'
        last checks went, and whether its detector saw an overload while its stations ran."""
        from wavescribe.admin import antenna_setup
        from wavescribe.radio.check import Subject

        setup = antenna_setup(self.app)
        others = tuple(x.id for x in self.app.config.devices if x.id != d.id)
        antenna = setup.of(d.id)
        info = self.catalog.spur_info().get(d.serial)
        region, _ = self.region()
        by_id = {s.id: s for s in self.app.config.stations}
        return Subject(
            id=d.id,
            serial=d.serial,
            gain_db=d.gain_db,
            ppm=d.ppm,
            region=region,
            antenna=antenna,
            sharing=tuple(setup.fed(antenna.id, others)) if antenna is not None else (),
            others=others,
            others_without_antenna=tuple(r for r in others if setup.of(r) is None),
            kept=tuple(
                (
                    s["name"],
                    round(s["mhz"] * 1e6),
                    getattr(by_id.get(s["id"]), "privacy", None) or "",
                )
                for s in rx["stations"]
            ),
            spurs=tuple(self.catalog.spurs(d.serial)),
            spurs_learnt=None if info is None else int(info["count"]),
            heard_by={
                rid: h
                for rid, r in self._checks.items()
                if rid != d.id and (h := r.check.hears()) is not None
            },
            running_overload=(rx.get("session") or {}).get("deaf") == "overload",
        )

    def adopt_rds_names(self) -> list[str]:
        """FM stations made from a bare frequency ("98.6 MHz") take the name the station sends
        about itself, once RDS has it (seen twice). Runs every few seconds with the page."""
        import re

        status = self.app.pipeline.status()["stations"]
        if self.app.store is not None:
            self.app.store.achievements.names_read(self.app.config.stations, status)
        renamed = []
        for raw in self.app.settings.get("station") or []:
            sid, name = raw.get("id"), str(raw.get("name") or "")
            if not raw.get("fm_mhz") or not re.fullmatch(r"\d+(\.\d+)? MHz", name):
                continue
            ps = ((status.get(sid) or {}).get("rds") or {}).get("ps")
            if ps and ps.strip():
                self.app.update_station(sid, {"name": ps.strip()})
                renamed.append(sid)
        return renamed

    # -- tuning: a frequency becomes a station ----------------------------------------------

    def _kind_made(
        self,
        freq: int,
        mode: str,
        band: Band | None,
        ack: bool,
        kinds: Collection[str] | None,
    ) -> tuple[str, str | None, float | None]:
        """The kind of radio of a station ``tune`` makes of ``freq``, its band, and its channel's
        width when it is narrower than FM and its band's: judged as wide as the station is made
        (config.py builds it so), a channel its band's width or as wide as broadcast FM.
        Refused (``not_given``) when the caller may not be given that kind, by the sentence that
        names no frequency (``found.refused_at``): the kind is the station's, as it would be made,
        not the frequency's. And as ``require_listen`` refuses: ``acknowledge`` while it isn't
        confirmed for listening and ``ack`` doesn't confirm it, ``bad_mode`` for a mode it doesn't
        know."""
        region, _ = self.region()
        channel_hz = (
            band.channel_hz
            if mode != "wfm" and band and band.channel_hz and band.privacy != "broadcast"
            else None
        )
        width = WFM_CHANNEL_HZ if mode == "wfm" else channel_hz
        made = lookup(freq, region, width)
        kind = made.privacy if made else "private"
        if not kind_given(kinds, kind):  # never a station the caller may not be given
            raise refused_at(None, kind)
        privacy, band_id = require_listen(freq, mode, region, ack, width)
        return privacy, band_id, channel_hz

    def _reached(self, freq: int, d: SdrDevice | None) -> None:
        """Refused (``not_reached``) unless receiver ``d`` reaches ``freq``; with ``d`` None (a
        station on any receiver), unless one of this home's does: none would ever write it."""
        try:
            if d is not None:
                check_tunable(freq, reach(d.serial))
                return
            own = [(x, reach(x.serial)) for x in self.app.config.devices]
            if not any(t.tunes(freq) for _, t in own):
                x, t = own[0] if own else (None, bandplan.NOT_KNOWN)
                check_tunable(freq, t, f"Receiver {receiver_name(x.id)}" if x else "it")
        except ValueError as e:
            raise RadioError(sentence(str(e)), "not_reached") from e

    def tune(
        self,
        raw: dict[str, Any],
        *,
        kinds: Collection[str] | None = None,
        gain_db: float | None = None,
    ) -> dict[str, Any]:
        """Make a frequency a station on a receiver, and start it, in one call. ``gain_db``:
        a gain the person gave by hand (``LiveTuner.make_station``), which the receiver takes
        with the station when it differs from its own; never a step down the dongle took.

        The receiver stays where it is if it hears the frequency there. If not, it moves, to
        where it hears the new station and every station it has now (switched-off ones and
        those already out of reach aside). Where no place hears them all, nothing changes and
        the answer is the question (``retune_question``): which stations would be left out,
        and which of those stop. ``retune: true`` is the yes. A receiver tuned by hand
        (``/api/v1/radio/hand``) is let go, and what it paused starts again where it
        is still heard. The answer is the station as the page lists it, with where the
        receiver is (``receiver``), what was left out (``unfit``), whether the hand tuner was
        let go (``live_closed``), and ``start_error`` if it was made but couldn't start.

        With ``device: "any"`` no receiver moves: the station is kept on whichever receiver
        hears it, and one that none hears where they are is saved all the same and waits, kept,
        until one is there (its ``waiting_why`` says so).

        A receiver lent to Hear it or to be looked at elsewhere whose window hears the
        frequency, the one named or (with ``"any"``) any, keeps the loan as its place: writing
        starts at once, and ``loan_kept`` is what keeping it changed (``Ear.keep_loan``'s
        answer: the move's line with Undo, the stations it left). One named whose window
        doesn't hear it is given back first, then moves as above.

        ``receiver`` is the receiver writing the station now (``id``, ``center_mhz``, and
        ``moved``: it changed place for this), or None while the station waits. ``kinds``: the
        kinds of radio the caller may be given (None: every kind), for keeping a loan
        (``Ear.keep_loan``)."""
        anywhere = raw.get("device") == ANY_RECEIVER
        d = None if anywhere else self._device(str(raw.get("device") or ""))
        region, _ = self.region()
        try:
            freq = frequency_hz(raw.get("mhz"))
        except ValueError as e:
            raise RadioError(sentence(str(e)), "bad_frequency") from e
        self._reached(freq, d)
        mhz = freq / 1e6
        band = lookup(freq, region)
        mode = raw.get("mode") or (band.mode if band and band.mode else "nfm")
        if mode not in MODES:  # the same bad request for every caller, whatever it is given
            raise RadioError(sentence(BAD_MODE), "bad_mode")
        ack = bool(raw.get("acknowledge"))
        privacy, band_id, channel_hz = self._kind_made(freq, mode, band, ack, kinds)
        if d is not None:
            self._refuse_while_scanning(d)
        language = raw.get("language") or self.app.base.defaults.get("language")
        if not language:
            raise RadioError("Which language is spoken there?", "language")

        entry = next((e for e in self.catalog.entries() if abs(e["freq_hz"] - freq) <= 6_000), {})
        name = (
            raw.get("name")
            or entry.get("user_name")
            or entry.get("name")
            or (band.label(freq) if band and band.privacy != "broadcast" else None)
            or f"{mhz_text(mhz)} MHz"
        )
        station: dict[str, Any] = {
            "name": name,
            "language": language,
            "device": ANY_RECEIVER if d is None else d.id,
            "mhz": [mhz],
        }
        # The languages asked for, none included; asked for none, it follows the home's as they
        # change (settings.effective_config).
        if isinstance(raw.get("translate_to"), list):
            station["translate_to"] = [str(t) for t in raw["translate_to"]]
        if language == "auto" and raw.get("languages"):  # the ones it may be (asr/language.py)
            station["languages"] = list(raw["languages"])
        if mode == "wfm":
            station["fm_mhz"] = [mhz]
            del station["mhz"]
        else:
            station["mode"] = mode
            if channel_hz:
                station["channel_khz"] = channel_hz / 1e3  # marine, amateur FM in the Americas
        if raw.get("squelch_db") is not None:
            station["squelch_db"] = float(raw["squelch_db"])
        for key in ("transcribe", "translate"):  # listen only, or not translated
            if raw.get(key) is False:
                station[key] = False
        if ack:  # the person confirmed they may listen to this kind: kept for the kind
            self.app.confirm_listen(privacy, "page")
        channel = station.get("channel_khz")
        channel_hz = channel and channel * 1e3
        extra, retune = {"privacy": privacy, "band": band_id}, bool(raw.get("retune"))
        lent = self.app.keeper.lent()

        def heard(rid: str) -> bool:  # where the loan has it
            dev = self._device(rid)
            return hears(replace(dev, center_hz=lent[rid]), freq, mode, channel_hz)

        if d is None:
            there = next(
                (x.id for x in self.app.config.devices if x.id in lent and heard(x.id)), None
            )
            if there is not None:
                return self._add_lent(there, station, extra, kinds=kinds)
            return self._keep_anywhere(station, extra)
        if d.id in lent:  # the person's act wins: the loan is its place, or ends
            if heard(d.id):
                return self._add_lent(d.id, station, extra, kinds=kinds)
            self._end_loan(d.id)
            d = self._device(d.id)
        tuned = d

        def place(hand: int | None, running: set[str]) -> tuple[int, list[Any]]:
            return self._centre_for(tuned, freq, mode, channel_hz, hand, running)

        return self._add_on(
            d, station, place, retune, extra, freq_hz=freq, kinds=kinds, gain_db=gain_db
        )

    def _keep_anywhere(self, station: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
        """``tune``'s station on any receiver: made and started where a receiver hears it, or
        saved to wait, kept, where none does (``reach`` false); nothing moves."""
        from wavescribe.app import slug

        station.setdefault("id", self.app._free_id(slug(str(station["name"]))))
        try:
            self.app._check_name_free(str(station["name"]))
            view = self.app.add_station(station, reach=False)
        except ValueError as e:
            raise _coded(e) from e
        view, start_error = self._started(view["id"], True)
        return {
            **view,
            **extra,
            "start_error": start_error,
            "live_closed": False,
            "receiver": self._writer(view),
            "unfit": [],
            "waiting": [],
            "loan_kept": None,
        }

    def _add_lent(
        self,
        device_id: str,
        station: dict[str, Any],
        extra: dict[str, Any],
        *,
        start: bool = True,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """A station added where receiver ``device_id``, lent elsewhere, hears it: the loan is
        kept as its place (``_keep_place``), so it writes at once; then the station is made
        and, with ``start``, started. Nothing changes until the station is known to be one that
        can be made (its name, its draft as the window places it)."""
        from wavescribe.app import slug

        station.setdefault("id", self.app._free_id(slug(str(station["name"]))))
        entry = {k: v for k, v in station.items() if v not in (None, "", [])}  # as add_station
        try:
            self.app._check_name_free(str(station["name"]))
            self.app._check_draft(
                lambda draft: draft.setdefault("station", []).append(entry), str(station["id"])
            )
        except ValueError as e:
            raise _coded(e) from e
        kept = self._keep_place(device_id, kinds=kinds)
        try:
            view = self.app.add_station(station)
        except ValueError as e:
            raise _coded(e) from e
        view, start_error = self._started(view["id"], start)
        return {
            **view,
            **extra,
            "start_error": start_error,
            "live_closed": False,
            "receiver": self._writer(view, {device_id}),
            "unfit": [],
            "waiting": [],
            "loan_kept": kept,
        }

    def _started(self, sid: str, start: bool) -> tuple[dict[str, Any], str | None]:
        """Station ``sid`` just made, started with ``start``: as the page lists it now, and why
        it didn't start, if it didn't (made, and listed: the page says why)."""
        start_error = None
        try:
            if start:
                self.app.start_station(sid)
        except ValueError as e:
            start_error = sentence(str(e))
        return next(v for v in self.app.stations_view() if v["id"] == sid), start_error

    def _writer(self, view: dict[str, Any], moved: Iterable[str] = ()) -> dict[str, Any] | None:
        """``receiver`` in the answer to adding a station: the receiver writing it now, where it
        is, and whether it changed place for this (``moved``: those that did); None while the
        station waits (no receiver there, listening paused) or wasn't started. Written means
        the keeper has it on a receiver, while its channel is being made too."""
        from wavescribe.radio.writer import Written

        rid = view.get("written_by")
        if (
            rid is None and view["id"] in self.app.keeper.on and self.app.paused_since is None
        ):  # its channel is being made
            x = self.app.keeper.assignment().get(view["id"])
            rid = x.receiver if isinstance(x, Written) else None
        d = next((x for x in self.app.config.devices if x.id == rid), None)
        return (
            None
            if d is None
            else {"id": d.id, "center_mhz": d.center_hz / 1e6, "moved": d.id in set(moved)}
        )

    def _keep_place(
        self, device_id: str, *, kinds: Collection[str] | None = None
    ) -> dict[str, Any]:
        """The person's act on receiver ``device_id``, lent elsewhere, keeps the loan as its
        place (``Ear.keep_loan``, Keep it here): its saved centre is where the loan has it from
        now, as a move of the person's. The answer: ``receiver``, ``moved`` (the move's own,
        with Undo), ``stopped`` (the stations the loan paused that its new place doesn't hear,
        by name) and ``words`` (the line that says it)."""
        kept = self.app.ear.keep_loan(device_id, kinds=kinds)  # words where it stays, as given
        return {"receiver": device_id, **{k: kept[k] for k in ("moved", "stopped", "words")}}

    def _end_loan(self, device_id: str) -> bool:
        """``Ear.end_loan`` where the app has an ear (none lends anything before it has)."""
        ear = getattr(self.app, "_ear", None)
        return ear is not None and ear.end_loan(device_id)

    def _lent_window(self, s: Any) -> str | None:
        """The receiver lent elsewhere now whose window, where the loan has it, hears station
        ``s`` (as built): the one it names, or for one on any receiver the first in config
        order; None when none does."""
        from wavescribe.config import heard_by

        lent = self.app.keeper.lent()
        if s.sdr is None or s.disabled or not lent:
            return None
        named = None if s.receiver == ANY_RECEIVER else s.receiver
        return next(
            (
                d.id
                for d in self.app.config.devices
                if d.id in lent
                and named in (None, d.id)
                and heard_by(s, replace(d, center_hz=lent[d.id]))
            ),
            None,
        )

    def add_station(
        self,
        raw: dict[str, Any],
        *,
        start: bool = False,
        retune: bool = False,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """A station from the page (``POST /api/v1/stations``). A radio station or watch on
        a receiver named that doesn't hear it where it is tuned now moves the receiver as
        ``tune`` does: to where it hears the new station and every station it has now, or,
        where no place hears them all, nothing changes and the answer is the question
        (``retune_question``) until the same request comes with ``retune: true``. One on any
        receiver that none hears is saved and waits, kept, until one is there; nothing moves.
        A receiver lent elsewhere whose window hears it keeps the loan as its place when it is
        to start (``loan_kept``, as ``tune`` gives it); one named whose window doesn't is given
        back first. The answer is the station as the page lists it, with ``receiver`` (the
        receiver writing it, or None) for radio; after a move also ``unfit``, ``live_closed``
        and ``start_error``, as ``tune`` gives them. With no language given and no default one
        (the one said to be on the air at the first run), the language is asked (code
        ``language``), as ``tune`` asks it."""
        if not raw.get("language") and not self.app.base.defaults.get("language"):
            raise RadioError("Which language is spoken there?", "language")
        entry = self.app.station_entry(raw)

        def add(draft: dict[str, Any]) -> None:
            draft.setdefault("station", []).append(entry)

        station = self.app._check_draft(add, str(entry["id"]), reach=False)
        if station.sdr is None or station.disabled:
            return self.app.add_station(entry, start=start)
        if start and (there := self._lent_window(station)) is not None:
            return self._add_lent(there, entry, {}, kinds=kinds)
        d = station.sdr.device
        if station.out_of_reach and station.receiver != ANY_RECEIVER and self._end_loan(d.id):
            station = self.app._check_draft(add, str(entry["id"]), reach=False)  # saved place
        if not station.out_of_reach or station.receiver == ANY_RECEIVER:
            view = self.app.add_station(entry, start=start, reach=False)
            return {**view, "receiver": self._writer(view), "loan_kept": None}
        self._refuse_while_scanning(d)

        def place(hand: int | None, running: set[str]) -> tuple[int, list[Any]]:
            return self._centre_for_station(station, hand, running)

        return self._add_on(
            d, entry, place, retune, {}, heard=station.name, start=start, kinds=kinds
        )

    def start_station(
        self,
        sid: str,
        *,
        listen_only: bool = False,
        retune: bool = False,
        kinds: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """Start a station (``POST /api/v1/stations/{id}/start``). One its receiver doesn't
        hear where it is tuned moves the receiver first, as adding it does: to where it hears
        the station and every station it has now, or, where no place hears them all, nothing
        changes and the answer is the question (``retune_question``) until the same request
        comes with ``retune: true``; where no place hears the station at all, the refusal has
        code ``out_of_reach``. The answer is ``ok``; after a move also ``receiver``, ``unfit``,
        ``live_closed`` and ``start_error``, as ``tune`` gives them.

        A receiver lent elsewhere (to Hear it, or to be looked at) is the person's act's to
        settle first (``_settle``): the loan is kept as its place where its window hears the
        station (``loan_kept``, as ``tune`` gives it), or else ended where the receiver is the
        one the station needs. It never answers a bare ``ok`` while nothing runs: a radio
        station that waits once started says why (``running`` false, ``waiting``,
        ``waiting_why``), and one whose receiver a scan, a check of its setup or the person's
        setting aside has is refused with those words (code ``held`` or ``set_aside``),
        nothing changed. While listening is paused it is saved and starts on resume, as ever."""
        from wavescribe.admin import AdminError, update_device

        station = self.app.config.get(sid)
        was_on, kept = sid in self.app.keeper.on, None
        if station.sdr is not None and not station.disabled:
            kept, station = self._settle(station, kinds)
        if station.sdr is None or not station.out_of_reach or station.disabled:
            self.app.start_station(sid, listen_only=listen_only)  # or why it can't start
            out: dict[str, Any] = {"ok": True}
            if kept is not None:
                out["loan_kept"] = kept
            return {**out, **self._still_waits(sid, refuse=not was_on)}
        d = station.sdr.device
        self._refuse_while_scanning(d)

        def place(hand: int | None, running: set[str]) -> tuple[int, list[Any]]:
            try:
                return self._centre_for_station(station, hand, running)
            except RadioError as e:  # no centre hears it: the station is out of reach for good
                raise RadioError(str(e), "out_of_reach") from e

        centre, unfit, running, by_hand = self._where(
            d, place, retune, heard=station.name, kinds=kinds
        )
        carried = self.app._live.close(d.id, resume=False) if by_hand else None
        try:
            if centre != d.center_hz:
                update_device(self.app, d.id, {"center_mhz": centre / 1e6}, retune=True)
        except (AdminError, ValueError) as e:
            raise _coded(e) from e
        finally:
            self._resume(carried)  # what the hand tuner paused, where it is still heard
        start_error = None
        try:
            self.app.start_station(sid, listen_only=listen_only)
        except ValueError as e:  # moved, and still listed: the page says why it didn't start
            start_error = sentence(str(e))
        return {
            "ok": True,
            **self._moved(d, centre, unfit, running, by_hand),
            "start_error": start_error,
            **self._still_waits(sid, refuse=False),
        }

    def _settle(
        self, s: Any, kinds: Collection[str] | None = None
    ) -> tuple[dict[str, Any] | None, Any]:
        """Before station ``s`` starts, a receiver lent elsewhere is settled by the act, unless
        a free receiver hears the station where it is saved (that one writes it, and nothing
        lent changes): the loan is kept as the place of the one whose window hears it
        (``_keep_place``); else the loans of the receivers it needs end (``Ear.end_loan``):
        the one it names, one whose saved place hears it, and the one it is placed on while
        none hears it (that one moves to it). Returns what keeping a loan changed (or None),
        and the station as it is placed then."""
        from wavescribe.config import heard_by
        from wavescribe.radio.keeper import kept_of
        from wavescribe.radio.writer import covers

        lent = self.app.keeper.lent()
        k = kept_of(s, True)
        if not lent or k is None:
            return None, s
        if any(
            r.free and s.receiver in (ANY_RECEIVER, r.id) and covers(r, k)
            for r in self.app.keeper.receivers(self.app.config)
        ):
            return None, s
        if (there := self._lent_window(s)) is not None:
            return self._keep_place(there, kinds=kinds), self.app.config.get(s.id)
        needs = {s.receiver, s.sdr.device.id}
        ends = [
            d.id
            for d in self.app.config.devices
            if d.id in lent and (d.id in needs or heard_by(s, d))
        ]
        for rid in ends:
            self._end_loan(rid)
        return None, self.app.config.get(s.id) if ends else s

    def _still_waits(self, sid: str, *, refuse: bool) -> dict[str, Any]:
        """After radio station ``sid`` was started: nothing more to say while it runs, or while
        listening is paused (it starts on resume); else why it waits (``running`` false,
        ``waiting``: the reason, ``waiting_why``: the words its row says). With ``refuse``
        (it wasn't on before), one whose receiver a scan, a check of its setup or the person's
        setting aside has is refused instead, with those words, and switched off again:
        nothing changed (code ``held`` with ``holder``, or ``set_aside``). A look around gives
        its receiver up for a kept station (radio/keeper.py), so that one only waits."""
        from wavescribe.radio.keeper import SET_ASIDE
        from wavescribe.radio.look import BY as LOOKING
        from wavescribe.radio.writer import HELD, Waiting

        app = self.app
        s = app.config.get(sid)
        if s.sdr is None or app.paused_since is not None or sid in app.running():
            return {}
        a = app.keeper.assignment()
        x = a.get(sid)
        if not isinstance(x, Waiting):
            return {}
        why = app.keeper.words(a).get(sid)
        on = app.keeper.waiting_on(a).get(sid)
        holder = app.keeper.held_by(on) if on is not None else None
        if refuse and x.reason == HELD and holder not in (None, LOOKING):
            app.stop_station(sid)
            raise RadioError(
                why or f"Receiver {receiver_name(on)} is used by {holder}.",
                "set_aside" if holder == SET_ASIDE else "held",
                receiver=on,
                holder=holder,
            )
        return {"running": False, "waiting": x.reason, "waiting_why": why}

    def _refuse_while_scanning(self, d: Any) -> None:
        if self.scanning(d.id):
            raise RadioError(
                f"Receiver {receiver_name(d.id)} is scanning: wait for it, or stop the scan.",
                "scanning",
            )

    def _where(
        self,
        d: Any,
        place: Callable[[int | None, set[str]], tuple[int, list[Any]]],
        retune: bool,
        *,
        freq_hz: int | None = None,
        heard: str | None = None,
        kinds: Collection[str] | None = None,
    ) -> tuple[int, list[Any], set[str], bool]:
        """Where receiver ``d`` goes (``place``, given where the hand tuner has it and the
        stations that run: the centre, and the stations it would leave out), or, when that
        leaves stations out and ``retune`` isn't given, the question (``retune_question``).
        ``freq_hz`` or ``heard`` is what the question says it moves for. Also the stations that
        run, and whether the hand tuner has the receiver."""
        live = getattr(self.app, "_live", None)
        by_hand = live is not None and live.is_open(d.id)
        running = self._running_on(d, live)
        hand = live.centre(d.id) if by_hand else None
        centre, unfit = place(hand, running)
        if unfit and not retune:
            raise retune_question(
                d.id,
                centre,
                unfit,
                running,
                freq_hz=freq_hz,
                heard=heard,
                by_hand=by_hand,
                kinds=kinds,
            )
        return centre, unfit, running, by_hand

    def _moved(
        self, d: Any, centre: int, unfit: list[Any], running: set[str], by_hand: bool
    ) -> dict[str, Any]:
        """What an answer says of a move: where the receiver is, what was left out, whether
        the hand tuner was let go, and the stations left waiting because it was covering for
        them (``Keeper.left_waiting``), as the move's own answer says them."""
        moved = centre != d.center_hz
        return {
            "live_closed": by_hand,
            "receiver": {"id": d.id, "center_mhz": centre / 1e6, "moved": moved},
            "unfit": [{"id": s.id, "name": s.name, "running": s.id in running} for s in unfit],
            "waiting": self.app.keeper.left_waiting(d.id) if moved else [],
        }

    def _add_on(
        self,
        d: Any,
        station: dict[str, Any],
        place: Callable[[int | None, set[str]], tuple[int, list[Any]]],
        retune: bool,
        extra: dict[str, Any],
        *,
        freq_hz: int | None = None,
        heard: str | None = None,
        start: bool = True,
        kinds: Collection[str] | None = None,
        gain_db: float | None = None,
    ) -> dict[str, Any]:
        """``tune``'s second half, and a page station's whose receiver has to move: where the
        receiver goes (``_where``), then the station made and, with ``start``, started.
        ``freq_hz`` or ``heard`` is what the question says it moves for. ``gain_db``: the gain
        the receiver takes with it (None: its own), for every station it runs: asked first
        (``gain_question``) while it runs others, unless ``retune``, and said in the answer
        (``receiver.gain_words``)."""
        from wavescribe.admin import AdminError, update_device

        live = getattr(self.app, "_live", None)
        # Below 30 MHz a gain given is kept as its gain there (``hf_gain_db``), against the
        # one it runs at there now; elsewhere as its own.
        there = replace(d, center_hz=round(freq_hz)) if freq_hz is not None else d
        field = "hf_gain_db" if takes_hf(there) else "gain_db"
        own = device_gain(there)[0]
        regain = gain_db if gain_db is not None and gain_db != own else None
        try:
            centre, unfit, running, by_hand = self._where(
                d, place, retune, freq_hz=freq_hz, heard=heard, kinds=kinds
            )
        except RadioError as e:
            if e.code == "retune" and regain is not None:  # one question says both
                e.args = (f"{e} {_gain_also(d.id, regain)}",)
                e.extra["gain_db"] = regain
            raise
        staying = [s for s in _kept_on(self.app.config.stations, d) if s not in unfit]
        if regain is not None and not retune and staying:  # the gain is theirs too
            raise gain_question(d.id, regain, own, staying, running, centre, kinds=kinds)
        from wavescribe.app import slug

        # Nothing changes until the station is known to be one that can be made there.
        station.setdefault("id", self.app._free_id(slug(str(station["name"]))))
        try:
            self.app._check_name_free(str(station["name"]))
            self.app._check_draft(
                lambda draft: self._draft(draft, d, centre, station), station["id"]
            )
        except ValueError as e:
            raise _coded(e) from e
        carried = live.close(d.id, resume=False) if by_hand else None
        change: dict[str, Any] = {}
        if centre != d.center_hz:
            change["center_mhz"] = centre / 1e6
        if regain is not None:  # as it was heard, by hand
            change[field] = regain
        try:
            if change:
                update_device(self.app, d.id, change, retune=True)
            view = self.app.add_station(station)
        except (AdminError, ValueError) as e:
            raise _coded(e) from e
        finally:
            self._resume(carried)  # what the hand tuner paused, where it is still heard
        view, start_error = self._started(view["id"], start)
        moved = self._moved(d, centre, unfit, running, by_hand)
        went = [d.id] if moved["receiver"]["moved"] else []
        writer = self._writer(view, went)
        if writer is not None and regain is not None:  # the gain it took, said
            writer["gain_db"] = regain
            writer["gain_words"] = gain_words(d.id, regain, staying, kinds)
        return {
            **view,
            **extra,
            "start_error": start_error,
            **moved,
            "loan_kept": None,
            "receiver": writer,
        }

    @staticmethod
    def _draft(draft: dict[str, Any], d: Any, centre: int, station: dict[str, Any]) -> None:
        if centre != d.center_hz:
            over = draft.setdefault("device_overrides", {}).setdefault(d.id, {})
            over["center_mhz"] = centre / 1e6
        kept = {k: v for k, v in station.items() if v not in (None, "", [])}  # as add_station
        draft.setdefault("station", []).append(kept)

    def _running_on(self, d: Any, live: Any) -> set[str]:
        """The stations on a receiver that run, or would but for the hand tuner's pause."""
        running = self.app.running()
        here = {s.id for s in self.app.config.stations if s.sdr and s.sdr.device.id == d.id}
        paused = set(live.paused_ids(d.id)) if live is not None else set()
        return (here & running) | (here & paused)

    def _centre_for(
        self,
        d: Any,
        freq: int,
        mode: str,
        channel_hz: float | None,
        by_hand: int | None,
        running: set[str],
    ) -> tuple[int, list[Any]]:
        """Where to tune receiver ``d`` so it hears a new station on ``freq``, and the stations
        it has now that it wouldn't hear there (none when a place hears them all).

        Places are tried in this order: where it is, where the hand tuner has it, the usual
        place for the new station (a little below it, clear of the centre's spike), then every
        kHz from which it hears the new station, nearest the usual place first. With no place
        for them all, the one that keeps the most running stations, then the most stations."""
        switch = reach(d.serial).switch_hz
        usual = centre_off(freq, OFF_CENTRE_HZ[mode], switch)
        half = int(d.sample_rate / 2 - margin_hz(mode))
        return self._place(
            d,
            lambda at: hears(at, freq, mode, channel_hz) and one_path(switch, freq, at.center_hz),
            usual,
            range(freq - half, freq + half + 1, 1000),
            by_hand,
            running,
            f"{mhz_text(freq / 1e6)} MHz",
        )

    def _centre_for_station(
        self, s: Any, by_hand: int | None, running: set[str]
    ) -> tuple[int, list[Any]]:
        """``_centre_for`` for a station as it would be made (``heard_by``), from the places
        ``_station_places`` gives it."""
        from wavescribe.config import heard_by

        d = s.sdr.device
        try:  # a tuner that doesn't go there at all says so, as a tune there does
            check_tunable(s.sdr.freq_hz, reach(d.serial), f"Receiver {receiver_name(d.id)}")
        except ValueError as e:
            raise RadioError(sentence(str(e)), "not_reached") from e
        usual, grid, what = _station_places(s)
        return self._place(d, lambda at: heard_by(s, at), usual, grid, by_hand, running, what)

    def _place(
        self,
        d: Any,
        hears_it: Callable[[Any], bool],
        usual: int,
        grid: range,
        by_hand: int | None,
        running: set[str],
        what: str,
    ) -> tuple[int, list[Any]]:
        """``_plan`` with the stations receiver ``d`` has now."""
        return _plan(
            d, hears_it, usual, grid, by_hand, _kept_on(self.app.config.stations, d), running, what
        )


def _gain_also(device_id: str, gain_db: float) -> str:
    """What a move's question adds when the receiver also takes the gain heard by hand."""
    rx = receiver_name(device_id)
    return (
        f"Receiver {rx} also takes {gain_db:g} dB, the gain this was heard at, for every "
        "station it runs."
    )


def gain_question(
    device_id: str,
    gain_db: float,
    own_db: float,
    staying: list[Station],
    running: set[str],
    centre_hz: int,
    *,
    kinds: Collection[str] | None = None,
) -> RadioError:
    """What adding a station heard by hand at ``gain_db`` asks first when its receiver, at
    ``own_db``, runs other stations (``staying``): the gain is the receiver's, so they take it
    too (code ``retune``, as a move asks; ``retune: true`` is the yes). ``gain_db`` and
    ``gain_stations`` say what changes; ``holders`` the running ones; ``unfit`` is empty."""
    rx = receiver_name(device_id)
    names = told_names(staying, kinds)
    one = len(names) == 1
    said = (
        f"This was heard at {gain_db:g} dB, and Receiver {rx} runs at {own_db:g} dB. Adding it "
        f"sets Receiver {rx} to {gain_db:g} dB, and {joined(names)} "
        f"{'runs' if one else 'run'} at that gain too."
    )
    return RadioError(
        said,
        "retune",
        holders=given_names([s for s in staying if s.id in running], kinds),
        center_mhz=centre_hz / 1e6,
        unfit=[],
        gain_db=gain_db,
        gain_stations=[
            {"id": s.id, "name": s.name, "running": s.id in running}
            for s in staying
            if bandplan.kind_given(kinds, s.privacy)
        ],
    )


def gain_words(
    device_id: str, gain_db: float, staying: list[Station], kinds: Collection[str] | None = None
) -> str:
    """What the answer says when the receiver took the gain a station was heard at."""
    rx = receiver_name(device_id)
    said = f"Receiver {rx} now runs at {gain_db:g} dB, the gain this was heard at"
    names = told_names(staying, kinds)
    if names:
        said += f", and {joined(names)} {'runs' if len(names) == 1 else 'run'} at it too"
    return f"{said}."


def _kept_on(stations: Any, d: Any) -> list[Any]:
    """The stations on receiver ``d`` a move must try to keep: those it hears, switched on."""
    return [
        s
        for s in stations
        if s.sdr and s.sdr.device.id == d.id and not s.disabled and not s.out_of_reach
    ]


def _plan(
    d: Any,
    hears_it: Callable[[Any], bool],
    usual: int,
    grid: range,
    by_hand: int | None,
    others: list[Any],
    running: Any,
    what: str,
) -> tuple[int, list[Any]]:
    """The planner of ``_centre_for``: the first place, in its order (``_candidates``), from
    which receiver ``d`` hears the new station (``hears_it``) and every one of ``others``;
    else the one that keeps the most running stations, then the most stations. Also the
    stations it leaves out. Code ``out_of_band`` when no place hears the new station."""
    from dataclasses import replace

    from wavescribe.config import heard_by

    best: tuple[tuple[int, int], int, list[Any]] | None = None
    switch = reach(d.serial).switch_hz  # a window takes in one side of it

    def holds(s: Station, at: SdrDevice) -> bool:
        t = s.sdr  # heard_by says no without one
        return t is not None and heard_by(s, at) and one_path(switch, t.freq_hz, at.center_hz)

    for c in _candidates(d, by_hand, usual, grid):
        at = replace(d, center_hz=c)
        if not hears_it(at):
            continue
        kept = [s for s in others if holds(s, at)]
        if len(kept) == len(others):
            return c, []
        score = (sum(s.id in running for s in kept), len(kept))
        if best is None or score > best[0]:
            best = (score, c, kept)
    if best is None:
        raise RadioError(
            f"Receiver {receiver_name(d.id)} can't be tuned to hear {what}.", "out_of_band"
        )
    _, c, kept = best
    return c, [s for s in others if s not in kept]


def _candidates(d: Any, by_hand: int | None, usual: int, grid: range) -> Iterator[int]:
    """The centres the planner tries for receiver ``d``, in its order and within what its
    tuner tunes: where it is, where the hand tuner has it, the usual place, then every place of
    ``grid``, nearest the usual place first."""
    ranges = reach(d.serial).ranges

    def tunes(c: int) -> bool:
        return any(lo <= c <= hi for lo, hi in ranges)

    for c in (d.center_hz, by_hand, usual):
        if c is not None and tunes(c):
            yield c
    for c in sorted(grid, key=lambda c: abs(c - usual)):
        if tunes(c):
            yield c


def _station_places(s: Any) -> tuple[int, range, str]:
    """Where the receiver of station ``s`` may go to hear it: the usual place (for a watch,
    where a watch is tuned, ``plan_centre``; else a little below its frequency, clear of the
    centre's spike), every kHz from which it may hear it, and what to call it in a refusal."""
    from wavescribe.dsp import DEFAULT_CHANNEL_HZ, NARROW_MARGIN_HZ
    from wavescribe.radio.watch import plan_centre

    t = s.sdr
    d = t.device
    if t.watch is not None:
        width = t.channel_hz or DEFAULT_CHANNEL_HZ[t.mode]
        reach = int(d.sample_rate / 2 - NARROW_MARGIN_HZ - width / 2)
        return (
            plan_centre(t.watch, width, d.sample_rate),
            range(t.watch.hi_hz - reach, t.watch.lo_hz + reach + 1, 1000),
            t.watch.label,
        )
    reach = int(d.sample_rate / 2 - margin_hz(t.mode))
    return (
        t.freq_hz - OFF_CENTRE_HZ[t.mode],
        range(t.freq_hz - reach, t.freq_hz + reach + 1, 1000),
        f"{mhz_text(t.freq_hz / 1e6)} MHz",
    )


def reach_centre(s: Any, stations: Any = (), running: Any = ()) -> int | None:
    """Where station ``s``'s receiver, which doesn't hear it where it is tuned (``out_of_reach``),
    hears it again: the planner's answer for it (``_plan``, with ``stations`` the configured
    ones and ``running`` the ids that run), whether or not that leaves others out, and leaving
    the hand tuner aside. So it is where starting the station
    (``RadioService.start_station``) moves the receiver, asking first when that leaves others
    out. None when the station is heard, switched off (in nobody's way, and its reach says
    nothing), or no centre hears it. The page shows it as ``reach_center_mhz``."""
    from wavescribe.config import heard_by

    if s.sdr is None or not s.out_of_reach or s.disabled:
        return None
    d = s.sdr.device
    usual, grid, what = _station_places(s)
    try:
        centre, _ = _plan(
            d,
            lambda at: heard_by(s, at),
            usual,
            grid,
            None,
            _kept_on(stations, d),
            set(running),
            what,
        )
    except RadioError:
        return None
    return centre


def reach_center_mhz(s: Any, stations: Any = (), running: Any = ()) -> float | None:
    """``reach_centre`` in MHz, as the page gets it."""
    c = reach_centre(s, stations, running)
    return c / 1e6 if c is not None else None


LIVE_HOLDER, MONITOR_HOLDER = "the live receiver", "the spectrum monitor"  # as ``busy`` says


def stopped(paused: dict[str, Any] | None, busy: Sequence[str]) -> dict[str, Any] | None:
    """What a scan or a check stopped on a receiver, kept with it: the stations by id and the
    spectrum monitor, as ``_pause`` gives them, and whether the hand tuner had it (``busy``
    named it). None when it stopped nothing."""
    if paused is None:
        return None
    return {
        "stations": list(paused.get("stations", [])),
        "monitor": bool(paused.get("monitor")),
        "live": LIVE_HOLDER in busy,
    }


def unknown(ids: Sequence[str]) -> list[Any]:
    """Stations no longer there, by their ids: each named by its id, of no kind known."""
    return [SimpleNamespace(id=i, name=i, privacy=None) for i in ids]


def told_paused(
    names: Sequence[str],
    stopped: dict[str, Any] | None,
    stations_of: Callable[[Sequence[str]], list[Any]],
    kinds: Collection[str] | None,
) -> list[str]:
    """What a scan or a check paused, as ``busy`` named it then (``names``), as a caller given
    only the kinds of radio ``kinds`` (None: every kind) is told it: the stations it stopped
    (``stopped``'s ids, as ``stations_of`` finds them: one gone is of no kind known) as
    ``words.told_names`` names them, then the spectrum monitor and the hand tuner, if it
    stopped them."""
    if kinds is None or stopped is None:
        return list(names)
    out = told_names(stations_of(stopped["stations"]), kinds)
    if stopped["monitor"]:
        out.append(MONITOR_HOLDER)
    if stopped["live"]:
        out.append(LIVE_HOLDER)
    return out


def retune_question(
    device_id: str,
    centre_hz: int,
    unfit: list[Any],
    running: set[str],
    *,
    freq_hz: int | None = None,
    heard: str | None = None,
    by_hand: bool = False,
    kinds: Collection[str] | None = None,
) -> RadioError:
    """What a retune asks before it leaves stations out (code ``retune``): the stations the
    receiver wouldn't hear from ``centre_hz``, which of them stop now, and that they stay
    listed. The page shows it and sends the same request again with ``retune: true``.
    ``holders`` names the running ones, ``unfit`` all of them, ``center_mhz`` where it goes.
    ``freq_hz`` (a frequency) or ``heard`` (a station's name) is what the receiver moves for;
    ``by_hand``: listening by hand on that receiver ends with the move. ``kinds``: the
    kinds of radio the caller may be given (None: every kind): the stations only of those
    kinds by name, in ``holders`` and ``unfit`` too, any others as "a station" in the
    sentence (``words.told_names``)."""
    rx, at = receiver_name(device_id), mhz_text(centre_hz / 1e6)
    if centre_hz % 1000:  # between two channels of a watch: said to the kHz, kept exact
        at = f"about {mhz_text(round(centre_hz, -3) / 1e6)}"
    names = told_names(unfit, kinds)
    stops = told_names([s for s in unfit if s.id in running], kinds)
    target = heard or (f"{mhz_text(freq_hz / 1e6)} MHz" if freq_hz is not None else None)
    why = f" to hear {target}" if target else ""  # one sentence, whatever moves it
    said = f"Receiver {rx} moves to {at} MHz{why}, where it no longer hears {joined(names, 'or')}."
    one = len(names) == 1
    if stops:
        said += f" Retuning it stops {joined(stops)}."
    else:  # only stations that aren't running: nothing playing is cut off
        said += " It isn't running now." if one else " None of them is running now."
    said += (
        f" {'It stays' if one else 'They stay'} in your stations, unavailable until the "
        f"receiver hears {them(names)} again."
    )
    if by_hand:
        said += f" Hearing by hand on Receiver {rx} ends."
    return RadioError(
        said,
        "retune",
        holders=given_names([s for s in unfit if s.id in running], kinds),
        center_mhz=centre_hz / 1e6,
        unfit=[
            {"id": s.id, "name": s.name, "running": s.id in running}
            for s in unfit
            if bandplan.kind_given(kinds, s.privacy)
        ],
    )


def runs_within(bands: Sequence[Band], region: str, tuner: Any = None) -> list[scope.Run]:
    """The runs a look around sweeps for ``bands`` (``scope.runs``), clamped to what
    ``rtl_power`` sweeps and, given one, to what the tuner reaches."""
    lo, hi = scanner.SWEEP_LIMITS_HZ
    if tuner is not None:
        lo, hi = max(lo, tuner.span[0]), min(hi, tuner.span[1])
    return [
        replace(
            r,
            start_hz=max(r.start_hz, lo),
            stop_hz=min(r.stop_hz, hi),
            lo_hz=max(r.lo_hz, lo),
            hi_hz=min(r.hi_hz, hi),
            room=(max(r.room[0], lo), min(r.room[1], hi)),
        )
        for r in scope.runs(bands, region)
        if r.start_hz < hi and r.stop_hz > lo
    ]


def _look_table(d: dict[str, Any]) -> dict[str, Any]:
    return d.setdefault("radio", {}).setdefault("look_around", {})  # type: ignore[no-any-return]


def look_refusal(groups: Sequence[str], region: str) -> RadioError | None:
    """Why looking around in ``groups`` can't be chosen in ``region``, or None: a group that
    isn't one (``unknown_group``), or one the region doesn't offer (``not_offered``). No kind
    of radio is refused: a sweep finds where signals are, never what they carry."""
    names = {g.id: g.name for g in bandplan.groups()}
    unknown = [g for g in groups if g not in names]
    if unknown:
        return RadioError(
            f"There is no group of bands {unknown[0]!r}: the groups are {', '.join(names)}.",
            "unknown_group",
            groups=unknown,
        )
    offered = {o.group.id for o in scope.offered(region)}
    absent = [g for g in groups if g not in offered]
    if absent:
        has = "has" if len(absent) == 1 else "have"
        return RadioError(
            f"{joined([names[g] for g in absent])} {has} no band a receiver "
            f"tunes in {region_text(region)}: choose where to look around again.",
            "not_offered",
            groups=absent,
        )
    return None


def _which(cmd: str) -> bool:
    import shutil

    return shutil.which(cmd) is not None
