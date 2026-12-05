# SPDX-License-Identifier: Apache-2.0
"""Typed station configuration, loaded from TOML (see config/stations.example.toml)."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from wavescribe import sound_input
from wavescribe.dsp import (
    BAD_MODE,
    DEFAULT_CHANNEL_HZ,
    MAX_CHANNEL_HZ,
    MIN_CHANNEL_HZ,
    MODES,
    OFF_CENTRE_HZ,
    WFM_CHANNEL_HZ,
    check_tunable,
    frequency_hz,
    in_band,
    margin_hz,
    off_centre,
    supported_rate,
)
from wavescribe.home import CONFIG_DIR
from wavescribe.languages import translation_targets
from wavescribe.radio import (
    bandplan,  # loaded with dsp; it names config for types only
    tuners,
)
from wavescribe.radio.bandplan import (
    AUTO,
    PRIVACY,
    REGIONS,
    check_policies,
    lookup,
    may_tell_where,
    mhz_text,
    stricter_kind,
)
from wavescribe.refusal import Refusal
from wavescribe.sound_input import SoundInput, taken_by, taken_says

if TYPE_CHECKING:
    from wavescribe.radio.antennas import Antenna
    from wavescribe.radio.watch import Watch


# Loose BCP-47 shape check (language, then optional script/region/variant subtags).
_BCP47 = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_STATION_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
EAR_ID = "ear"  # the page's player has this audio (/audio/ear.pcm): no station may take it

_DEFAULT_KEYS = {"language", "translate_to", "alert_languages", "priority", "deemphasis_us"}
_STATION_KEYS = _DEFAULT_KEYS | {
    "id",
    "name",
    "fm_mhz",
    "mw_khz",
    "stream",
    "stream_hls",
    "device",
    "remote",
    "remote_station",
    "remote_token",
    "privacy",
    "mhz",
    "mode",
    "channel_khz",
    "squelch_db",
    "acknowledge",
    "transcribe",
    "translate",
    "privacy_floor",
    "watch",
    "languages",
    "threshold_db",
    "pin",
    "accept_invalid_certificate",
    "input",
}
_RADIO_KEYS = {"region", "policy", "receiver", "confirmed"}
_DEVICE_KEYS = {"id", "serial", "center_mhz", "gain_db", "sample_rate", "ppm", "hf_gain_db"}
MAX_PPM = 500  # far beyond any dongle's crystal (a cheap one is within 100)
DEFAULT_SAMPLE_RATE = 2_400_000
# The sample rates an RTL2832U takes (librtlsdr refuses any other, and rtl_sdr then exits).
RTL_RATES = ((225_001, 300_000), (900_001, 3_200_000))

DEFAULT_STATIONS_PATH = CONFIG_DIR / "stations.toml"
EXAMPLE_STATIONS_PATH = CONFIG_DIR / "stations.example.toml"


class ConfigError(Refusal):
    """The configuration file is missing, malformed or inconsistent. A technical refusal of a
    radio station or watch has a ``code`` beside the sentence (wavescribe/refusal.py):
    ``bad_frequency``, ``not_reached``, ``bad_mode``, ``bad_channel``, ``bad_squelch``,
    ``no_receiver``, ``acknowledge`` (with ``privacy``), and for a watch ``unknown_band``,
    ``bad_window``, ``no_channels``, ``bad_threshold`` and ``too_wide`` (with ``slice_mhz``)."""


@dataclass(frozen=True)
class SdrDevice:
    """One receiver dongle, addressed by its USB serial so the port doesn't matter."""

    id: str
    serial: str
    center_hz: int  # where the tuner sits; its stations lie within ±(rate/2 - 120 kHz)
    gain_db: float  # manual tuner gain; there is deliberately no AGC
    sample_rate: int = DEFAULT_SAMPLE_RATE
    # The crystal's error in parts per million, as `rtl_test -p` measures it. The rtl tools
    # correct the tuning and the sample rate with it (-p). 0 suits a dongle with a TCXO; an
    # uncorrected 50 ppm is 22 kHz at 446 MHz, two channels away from a 12.5 kHz one.
    ppm: int = 0
    # Its gain below 30 MHz, as the person gave it there; None: the lower of ``gain_db`` and
    # the band's measured one (``bandplan.gain_at``).
    hf_gain_db: float | None = None


@dataclass(frozen=True)
class SdrTuning:
    """Where a station is heard on an SDR: the device and the station's frequency on it."""

    device: SdrDevice
    freq_hz: int
    deemphasis_us: float = 50.0  # 50 µs in Europe and most of the world, 75 µs in the Americas
    mode: str = "wfm"  # wfm (broadcast FM), nfm (narrowband FM), am
    channel_hz: float | None = None  # narrowband channel width; None: the mode's default
    squelch_db: float | None = None  # narrowband: a fixed squelch level (dBFS); None: automatic
    # A watch listens to every channel of a window instead (radio/watch.py); freq_hz is then
    # the window's middle, which is what lists of a receiver's stations show.
    watch: Watch | None = None

    def policed(self, region: str | None) -> tuple[int, float | None]:
        """Where the station's privacy class comes from under ``region``, for ``radio_policy``:
        its own frequency, or a watch's strictest channel at the width its channels are heard
        in, since a watch's middle may be in a looser band than its edge."""
        if self.watch is None:
            return self.freq_hz, None
        return self.watch.strictest_in(region, self.channel_hz), self.channel_hz


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    language: str  # BCP-47 source language, e.g. "pt-PT"; a watch's may be "auto"
    translate_to: tuple[str, ...]  # continuous translation targets (primary first)
    alert_languages: tuple[str, ...]
    priority: int = 5  # 1 = most important; drives the ASR queue order
    stream: str | None = None
    stream_hls: str | None = None
    # Its https address is played whatever its certificate: allowed knowingly, for this station
    # only, off by default; anyone between here and the station could then feed it other audio.
    accept_invalid_certificate: bool = False
    fm_mhz: tuple[float, ...] = ()
    mhz: tuple[float, ...] = ()  # SDR frequencies in any mode (`mhz`); fm_mhz is broadcast FM
    mw_khz: float | None = None
    sdr: SdrTuning | None = None  # set when the station names a [[device]] that can hear it
    # Another Wavescribe's station, followed through its text feed (no audio, no models here).
    remote: str | None = None  # that machine's base URL, e.g. http://node.local:8765
    remote_station: str | None = None  # the station's id over there
    remote_token: str | None = None  # a feed token that machine issued, if it asks for one
    asr_model: str | None = None  # chosen on the page instead of the chain's pick
    mt_model: str | None = None  # a translator chosen on the page instead of the shared one
    disabled: bool = False  # switched off on the page: listed, never started
    # Why it is off until confirmed: its kind of radio wants a confirmation it never gave (one
    # on any receiver only because it names none: ``build_station``). Disabled too, till then.
    unconfirmed: str | None = None
    transcribe: bool = True  # false: listen only (audio, level, RDS); no models needed
    translate: bool = True  # false: transcribed, not translated (translate_to is kept)
    # What may happen to what is heard (radio/bandplan.py, docs/RADIO.md): broadcast for streams
    # and broadcast bands; amateur, utility or private for other radio.
    privacy: str = "broadcast"
    band: str | None = None  # the band plan entry an SDR station's frequency is in
    # Set when a stricter class is kept after a change of region (``privacy_floor``): the class
    # the region gives, which applies once the user confirms it.
    privacy_region: str | None = None
    # A remote station's class from its config: the other machine may make it stricter, never
    # looser (remote.py).
    privacy_set: str | None = None
    languages: tuple[str, ...] = ()  # language "auto": the ones it may be (none: any)
    # Why its receiver can't hear it where that is tuned (a sentence naming both), or None. Such
    # a station stays listed, unavailable, and never stops the rest from starting: tuning the
    # receiver where it hears the station brings it back (``heard_by``).
    out_of_reach: str | None = None
    # The receiver a radio station was given (``device``): a dongle's id, which pins it there
    # (it is written there whenever that one hears it, and a move of that one that leaves it
    # out asks first), or ANY_RECEIVER: whichever receiver hears it. ``sdr.device`` is the one
    # it is on now. ``pin`` keeps some receiver on an ANY_RECEIVER station.
    receiver: str | None = None
    pin: bool = False
    # A sound input of this machine it hears (sound_input.py): a radio by cable, or the microphone.
    input: SoundInput | None = None
    # A station on a microphone whose words may leave this machine: the person turned it on, by
    # its own call (settings' [microphone_out]); never a station's own field.
    microphone_out: bool = False

    @property
    def pinned(self) -> str | None:
        """What a move may not leave unwritten without asking (radio/writer.py): the receiver
        the station names, ANY_RECEIVER for ``pin`` (whichever writes it), else None."""
        if self.sdr is None or self.receiver is None:
            return None
        if self.receiver != ANY_RECEIVER:
            return self.receiver
        return ANY_RECEIVER if self.pin else None

    @property
    def translation_targets(self) -> tuple[str, ...]:
        """``translate_to`` minus the station's own language (nothing to do for those); none
        while the station isn't transcribed or translated."""
        if not (self.transcribe and self.translate):
            return ()
        return translation_targets(self.language, self.translate_to)


@dataclass(frozen=True)
class StationsConfig:
    stations: tuple[Station, ...]
    path: Path
    devices: tuple[SdrDevice, ...] = ()
    defaults: Mapping[str, Any] = field(default_factory=dict)  # the file's [defaults]
    radio_region: str | None = None  # [radio] region; None: from the machine's locale
    radio_policies: Mapping[str, Any] = field(default_factory=dict)  # [radio.policy.<class>]
    # [radio.confirmed]: <kind> = [acts] the file's author confirms (radio/confirmations.py)
    radio_confirmed: Mapping[str, Any] = field(default_factory=dict)
    antennas: tuple[Antenna, ...] = ()  # [[antenna]] (radio/antennas.py)
    antenna_links: Mapping[str, str] = field(default_factory=dict)  # [radio.receiver.<id>]
    # The stations whose own entry names no translate_to: they translate into the home's
    # languages (settings.home_languages: the page's choice, else [defaults]'), as they change.
    follows_home: frozenset[str] = frozenset()
    # A file station's own ``acknowledge``: the kind or kinds it was given for (true is the
    # kind the station had then), so the file's word holds for that station alone and a move
    # to another kind asks again. Only the file takes it back.
    acknowledged: Mapping[str, Any] = field(default_factory=dict)

    def get(self, station_id: str) -> Station:
        for station in self.stations:
            if station.id == station_id:
                return station
        if not self.stations:
            raise ConfigError(f"unknown station {station_id!r}: there are no stations yet")
        known = ", ".join(s.id for s in self.stations)
        raise ConfigError(f"unknown station {station_id!r} in {self.path} (known: {known})")


def resolve_stations_path(explicit: Path | None = None) -> Path:
    """The stations file: an explicit path, else config/stations.toml, which a home need not
    have (``read_stations``)."""
    return explicit if explicit is not None else DEFAULT_STATIONS_PATH


def read_stations(explicit: Path | None = None) -> StationsConfig:
    """The stations file's stations, devices and defaults: an explicit path, which must exist;
    else config/stations.toml, and none at all where the home has no such file, as a new home
    hasn't. Stations added on the page are kept in config/ui.toml and laid over these
    (``settings.effective_config``). The example that comes with Wavescribe is never read in
    its place: it is there to copy."""
    path = resolve_stations_path(explicit)
    if explicit is None and not path.exists():
        return StationsConfig(stations=(), path=path)
    return load_stations(path)


def no_stations_hint() -> str:
    """How to add a first station, for a command that finds none: on the page, or in a copy of
    the example stations file (the home's, else the one that comes with Wavescribe)."""
    from wavescribe.home import example
    from wavescribe.invocation import typed

    copy = example(EXAMPLE_STATIONS_PATH.name) or EXAMPLE_STATIONS_PATH
    return (
        f"there are no stations yet: add one on the page ({typed('serve --open')}), or "
        f"copy {copy} to {DEFAULT_STATIONS_PATH} and edit it"
    )


def load_stations(path: Path) -> StationsConfig:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"{path}: not found") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    return parse_stations(raw, path)


def parse_stations(raw: Mapping[str, Any], path: Path) -> StationsConfig:
    unknown_top = set(raw) - {"defaults", "station", "device", "radio", "antenna"}
    if unknown_top:
        raise ConfigError(f"{path}: unknown top-level keys {sorted(unknown_top)}")
    radio = _table(raw, "radio", path)
    _check_keys(radio, _RADIO_KEYS, f"{path} [radio]")
    region = radio.get("region")
    if region is not None and region not in REGIONS:
        raise ConfigError(f"{path} [radio]: region must be one of {', '.join(REGIONS)}")

    try:
        # A person's file, never rewritten: 0, as "never" was written before, means that
        # (doctor says how it is written now)
        policies = check_policies(
            radio.get("policy", {}), f"{path} [radio.policy]", zero_is_never=True
        )
    except ValueError as e:
        raise ConfigError(str(e)) from e
    confirmed_ = _confirmed_table(radio.get("confirmed", {}), f"{path} [radio.confirmed]")

    defaults = _table(raw, "defaults", path)
    _check_keys(defaults, _DEFAULT_KEYS, f"{path} [defaults]")

    devices: dict[str, SdrDevice] = {}
    for where, entry in _tables(raw, "device", path):
        _check_keys(entry, _DEVICE_KEYS, where)
        device = build_device(entry, where)
        if device.id in devices:
            raise ConfigError(f"{where}: duplicate device id {device.id!r}")
        if any(d.serial == device.serial for d in devices.values()):
            raise ConfigError(f"{where}: serial {device.serial} is already used by another device")
        devices[device.id] = device

    from wavescribe.radio.antennas import AntennaError, from_file

    try:
        antennas, links = from_file(
            _tables(raw, "antenna", path), radio.get("receiver", {}), str(path), devices
        )
    except AntennaError as e:
        raise ConfigError(str(e), e.code) from e

    stations: list[Station] = []
    seen: set[str] = set()
    follows: set[str] = set()
    acks: dict[str, Any] = {}
    for where, entry in _tables(raw, "station", path):
        _check_keys(entry, _STATION_KEYS, where)
        merged = {**defaults, **entry}
        station = build_station(merged, where, devices, region)
        if station.id in seen:
            raise ConfigError(f"{where}: duplicate station id {station.id!r}")
        if station.input and (other := taken_by(stations, station.id, station.input.device)):
            raise ConfigError(f"{where}: {taken_says(other)}", "input_taken")
        seen.add(station.id)
        stations.append(station)
        if (ack := merged.get("acknowledge")) and (station.sdr or station.input) is not None:
            acks[station.id] = station.privacy if ack is True else ack
        if "translate_to" not in entry:
            follows.add(station.id)

    # None is a home's first state, before any station is added on the page or here.
    return StationsConfig(
        stations=tuple(stations),
        path=path,
        devices=tuple(devices.values()),
        defaults=defaults,
        radio_region=region,
        radio_policies=policies,
        radio_confirmed=confirmed_,
        antennas=antennas,
        antenna_links=links,
        follows_home=frozenset(follows),
        acknowledged=acks,
    )


def _table(raw: Mapping[str, Any], key: str, path: Path) -> Mapping[str, Any]:
    """The ``[key]`` table of the file, empty when it is absent."""
    table = raw.get(key, {})
    if not isinstance(table, Mapping):
        raise ConfigError(f"{path}: [{key}] must be a table of settings, not {key} = {table!r}")
    return table


def _tables(raw: Mapping[str, Any], key: str, path: Path) -> list[tuple[str, Mapping[str, Any]]]:
    """The ``[[key]]`` blocks of the file, each with where it is for error messages. A single
    ``[key]`` table is refused here: read as a list it would yield its key names."""
    entries = raw.get(key, [])
    if not isinstance(entries, list):
        raise ConfigError(
            f"{path}: {key}s are written as [[{key}]], with double brackets, one block for each"
        )
    out = []
    for i, entry in enumerate(entries):
        where = f"{path} {key} #{i + 1}"
        if not isinstance(entry, Mapping):
            raise ConfigError(f"{where}: must be a [[{key}]] table, not {entry!r}")
        out.append((where, entry))
    return out


def _languages(d: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    """A list of language tags. A bare string is refused: read as a list it gives letters."""
    value = d.get(key, ())
    if not isinstance(value, list | tuple):
        example = json.dumps([value] if isinstance(value, str) else ["en", "uk"])
        raise ConfigError(f"{where}: '{key}' must be a list of language tags, e.g. {example}")
    for tag in value:
        _check_language(tag, where)
    return tuple(value)


def _frequencies(d: Mapping[str, Any], key: str, where: str) -> tuple[float, ...]:
    """One frequency in MHz or a list of them (the same station on several transmitters)."""
    value = d.get(key, [])
    several = value if isinstance(value, list | tuple) else [value]
    if not all(_is_number(f) for f in several):
        raise ConfigError(
            f"{where}: '{key}' must be a frequency in MHz or a list of them, "
            "e.g. 99.0 or [99.0, 94.4]",
            "bad_frequency",
        )
    return tuple(float(f) for f in several)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_keys(table: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = set(table) - allowed
    if unknown:
        raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")


def build_device(d: Mapping[str, Any], where: str) -> SdrDevice:
    device_id = d.get("id")
    if not isinstance(device_id, str) or not _STATION_ID.fullmatch(device_id):
        raise ConfigError(f"{where}: 'id' must be lowercase letters, digits, '-' or '_'")
    where = f"{where} ({device_id})"
    serial = d.get("serial")
    if not isinstance(serial, str) or not serial:
        raise ConfigError(f"{where}: 'serial' must be a string, e.g. \"00001234\"")
    _check_serial(serial, where)
    center = d.get("center_mhz")
    if not isinstance(center, int | float) or center <= 0:
        raise ConfigError(f"{where}: 'center_mhz' is required (MHz)")
    _check_mhz(center, f"{where}: 'center_mhz'", tunable=True)
    gain = d.get("gain_db")
    if not isinstance(gain, int | float) or gain <= 0:
        raise ConfigError(
            f"{where}: 'gain_db' must be a number above 0: how much the receiver "
            "amplifies, in dB, e.g. 30"
        )
    rate = d.get("sample_rate", DEFAULT_SAMPLE_RATE)
    if (
        not isinstance(rate, int)
        or not supported_rate(rate)
        or not any(lo <= rate <= hi for lo, hi in RTL_RATES)
    ):
        raise ConfigError(
            f"{where}: 'sample_rate' isn't one the receiver takes: leave it out to use 2400000, "
            "or give 240000 or a multiple of 240000 from 960000 to 3120000"
        )
    ppm = d.get("ppm", 0)
    if not isinstance(ppm, int) or isinstance(ppm, bool) or abs(ppm) > MAX_PPM:
        raise ConfigError(
            f"{where}: 'ppm', the receiver's clock correction, must be a whole number from "
            f"-{MAX_PPM} to {MAX_PPM}, e.g. 52, or be left out (rtl_test -p measures it)"
        )
    hf_gain = d.get("hf_gain_db")
    if hf_gain is not None and (
        not isinstance(hf_gain, int | float) or isinstance(hf_gain, bool) or not hf_gain > 0
    ):
        raise ConfigError(
            f"{where}: 'hf_gain_db' must be a number above 0: its gain below 28.8 MHz, in dB, "
            "e.g. 8.7, or be left out"
        )
    return SdrDevice(
        device_id,
        serial,
        round(center * 1e6),
        float(gain),
        rate,
        ppm,
        None if hf_gain is None else float(hf_gain),
    )


def _check_serial(serial: str, where: str) -> None:
    # Serials that read as a device index to the rtl tools (the factory 00000001) are fine here:
    # sources/sdr.py turns them into the dongle's index when it opens one (device_arg).
    if not re.fullmatch(r"[\x21-\x7e]{1,64}", serial):
        raise ConfigError(f"{where}: serial {serial!r} must be printable, with no spaces")


def _check_mhz(mhz: object, where: str, tunable: bool = False) -> None:
    try:
        hz = frequency_hz(mhz)
    except ValueError as e:
        raise ConfigError(f"{where}: {e}", "bad_frequency") from e
    if tunable:
        try:
            check_tunable(hz)
        except ValueError as e:
            raise ConfigError(f"{where}: {e}", "not_reached") from e


def _pick_frequency(fm_mhz: tuple[float, ...], device: SdrDevice, mode: str = "wfm") -> int | None:
    """The station's frequency nearest the device's centre, if any is in the device's band."""
    heard = [
        round(f * 1e6)
        for f in fm_mhz
        if in_band(f * 1e6, device.center_hz, device.sample_rate, mode)
    ]
    return min(heard, key=lambda f: abs(f - device.center_hz)) if heard else None


def hears(device: SdrDevice, freq_hz: float, mode: str, channel_hz: float | None = None) -> bool:
    """Whether a device, where it is tuned, hears a channel: inside its window, and for a
    narrow channel clear of the spike at its centre (``off_centre``)."""
    return in_band(freq_hz, device.center_hz, device.sample_rate, mode) and off_centre(
        freq_hz, device.center_hz, mode, channel_hz
    )


def transcribed_languages(station: Station) -> list[str] | None:
    """The languages a station in language ``auto`` or a watch transcribes, as the page is told
    them: those ``auto`` is narrowed to (empty: any Whisper tells), a watch's one language;
    None for any other station, which speaks its ``language``."""
    from wavescribe.asr.language import AUTO

    if station.language == AUTO:
        return list(station.languages)
    watching = station.sdr is not None and station.sdr.watch is not None
    return [station.language] if watching else None


def heard_by(station: Station, device: SdrDevice) -> bool:
    """Whether ``device``, tuned as it is, hears ``station``: one of its frequencies
    (``hears``), or every channel of a watch. The rule ``build_station`` applies when it says a
    station is out of reach, for every kind of station; a retune asks it of each candidate
    centre (radio/service.py)."""
    t = station.sdr
    if t is None:
        return False
    if t.watch is not None:
        from wavescribe.radio.watch import outside

        width = t.channel_hz or DEFAULT_CHANNEL_HZ[t.mode]
        return not outside(t.watch, device.center_hz, device.sample_rate, width)
    return any(hears(device, f, t.mode, t.channel_hz) for f in _freqs(station, t))


def _freqs(station: Station, t: SdrTuning) -> list[int]:
    """Every frequency ``station`` is on, in Hz: those it lists, else where ``t`` tunes it."""
    return [round(f * 1e6) for f in station.mhz or station.fm_mhz] or [t.freq_hz]


def _receiver_tip(rx: str, centre_hz: float, instead: bool = False) -> str:
    """Where to centre receiver ``rx``, with the page's act that does it."""
    return (
        f"Centre it on {mhz_text(round(centre_hz) / 1e6)} MHz{' instead' * instead} "
        f"(Move Receiver {rx} there, on Radio)"
    )


def _unheard(
    name: str,
    device: SdrDevice,
    freq_hz: int,
    mode: str,
    freqs: list[int],
    *,
    kinds: Collection[str] | None = None,
) -> str:
    """Why ``device`` doesn't hear the station ``name`` where it is tuned, and where to tune it.
    What it hears there, its window, says where it sits: said only where a caller given the
    kinds of radio ``kinds`` (None: every kind, as the page is) may be told that
    (``bandplan.may_tell_where``, under the strictest of the regions), else left out."""
    from wavescribe.radio.words import receiver_name

    rx, mhz = receiver_name(device.id), mhz_text(freq_hz / 1e6)
    centre = freq_hz - OFF_CENTRE_HZ[mode]
    if any(in_band(f, device.center_hz, device.sample_rate, mode) for f in freqs):
        return (
            f"Receiver {rx} is tuned exactly to {name} ({mhz} MHz), where every receiver "
            f"hears a hum of its own, so the sound would never fall silent. "
            f"{_receiver_tip(rx, centre, instead=True)}."
        )
    reach = device.sample_rate / 2 - margin_hz(mode)
    lo, hi = (device.center_hz - reach) / 1e6, (device.center_hz + reach) / 1e6
    window = (
        f": {mhz} MHz is outside {mhz_text(lo)} to {mhz_text(hi)} MHz"
        if may_tell_where(kinds, device.center_hz, AUTO)
        else ""
    )
    return (
        f"Receiver {rx} doesn't hear {name} where it is tuned now{window}. "
        f"{_receiver_tip(rx, centre)}, or give {name} another receiver."
    )


def out_of_reach_words(station: Station, *, kinds: Collection[str] | None = None) -> str | None:
    """``station.out_of_reach`` (None: its receiver hears it) as a caller given only the kinds
    of radio ``kinds`` (None: every kind, as the page is) may be told it. Where a receiver named
    for one frequency doesn't hear it, the sentence is said again for those kinds
    (``_unheard``), since what the receiver hears says where it sits; a watch's, or one for
    whichever receiver hears it, says only where the station is, and is as kept."""
    t = station.sdr
    if station.out_of_reach is None or t is None or t.watch is not None:
        return station.out_of_reach
    if station.receiver == ANY_RECEIVER:
        return station.out_of_reach
    return _unheard(station.name, t.device, t.freq_hz, t.mode, _freqs(station, t), kinds=kinds)


def default_mode(freq_hz: float, region: str | None) -> str:
    """How a frequency is demodulated when the config doesn't say: from the band plan (AM in
    the airband, NFM for walkie-talkies), NFM where no plan lists it."""
    # Through the module, as the band plan's own lookups call it.
    band = lookup(freq_hz, region or bandplan.default_region())
    return band.mode if band is not None and band.mode else "nfm"


# How a refusal asks for the confirmation to listen: the stations file's way, an entry's
# ``acknowledge = true``; the page says "Confirm".
FILE_CONFIRM = "Set acknowledge = true to confirm"


def asks_to_confirm(confirm: str = FILE_CONFIRM) -> str:
    """The closing words of a refusal for want of a confirmation to listen."""
    return f"{confirm} you may listen to it where you are (docs/RADIO.md)"


def radio_policy(
    freq_hz: float,
    mode: str,
    region: str | None,
    acknowledge: object,
    where: str,
    width_hz: float | None = None,
    confirm: str = FILE_CONFIRM,
    listening: Collection[str] | None = None,
) -> tuple[str, str | None]:
    """The privacy class and band of an SDR frequency, and an acknowledgement where the band
    plan wants one: the user confirms they may receive it where they are (docs/RADIO.md), as
    ``confirm`` says ("Confirm" on the page; the stations file's way unless said). A refusal
    starts with ``where``, unless it is empty, and has a code: ``bad_mode`` or ``acknowledge``
    (``radio.service.require_listen`` answers the page with it). ``acknowledge`` is true (confirmed
    now) or the class confirmed before, so a station that moves to another class is asked
    again (``acknowledged``; ``listening`` as there). ``width_hz`` is the channel's width, when
    it's known: the class is the strictest of the bands its edges reach (``bandplan.lookup``).
    Digital services can be tuned too, but only analogue demodulators exist: no digital
    decoder."""
    band = lookup(freq_hz, region or AUTO, width_hz)
    privacy = band.privacy if band else "private"
    what = band.name if band else "a frequency no band plan lists"
    at = f"{where}: " if where else ""
    if mode not in MODES:
        raise ConfigError(f"{at}{BAD_MODE}", "bad_mode")
    # Read through the module: the person's choices replace the table whole (put_in_effect).
    if bandplan.POLICIES[privacy].needs_ack and not acknowledged(acknowledge, privacy, listening):
        mhz = mhz_text(freq_hz / 1e6)
        raise _unconfirmed(f"{at}{mhz} MHz is {what} ({KIND}).", privacy, acknowledge, confirm)
    return privacy, band.id if band else None


KIND = "<kind>"  # in the head of a refusal to listen unconfirmed: the kind's label (_unconfirmed)


def _unconfirmed(
    head: str, privacy: str, acknowledge: object, confirm: str = FILE_CONFIRM
) -> ConfigError:
    """The refusal of listening to ``privacy`` unconfirmed: ``head`` (its ``KIND`` the kind's
    label), then why and how to confirm it. Listening asks first, once per kind
    (radio/confirmations.py): ``says`` is what the person confirms, ``confirm`` the route that
    confirms it; ``acknowledge``, what was confirmed instead, if anything."""
    from wavescribe.radio import kinds
    from wavescribe.radio.confirmations import route, says
    from wavescribe.radio.words import joined

    extra = ""
    if given := _classes(acknowledge):
        extra = f" It was confirmed for {joined([kinds.name(k) for k in given])}."
    return ConfigError(
        f"{head.replace(KIND, kinds.label(privacy))} Laws on receiving it differ by country."
        f"{extra} {asks_to_confirm(confirm)}",
        "acknowledge",
        privacy=privacy,
        kind=privacy,
        act="listen",
        says=says(privacy, "listen"),
        confirm=route(privacy, "listen"),
    )


def acknowledged(
    acknowledge: object, privacy: str, listening: Collection[str] | None = None
) -> bool:
    """Whether listening to radio of class ``privacy`` is confirmed: once for its kind
    (radio/confirmations.py: among ``listening``, the kinds the settings being read confirm,
    else as in effect now), or here by ``acknowledge``: true (given just now, or in a
    hand-written stations file), or the class or classes a stations file names."""
    from wavescribe.radio.confirmations import asks, confirmed

    if acknowledge is True or privacy in _classes(acknowledge):
        return True
    if listening is None:
        return confirmed(privacy, "listen")
    return not asks(privacy, "listen") or privacy in listening


def _confirmed_table(raw: object, where: str) -> dict[str, list[str]]:
    """The stations file's ``[radio.confirmed]``: ``<kind> = [acts]``, checked."""
    from wavescribe.radio import kinds
    from wavescribe.radio.confirmations import ACTS, asks

    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: expected a table of kinds of radio")
    out: dict[str, list[str]] = {}
    for kind, acts in raw.items():
        acts = [acts] if isinstance(acts, str) else acts
        if not isinstance(acts, list) or not all(isinstance(a, str) for a in acts):
            raise ConfigError(f"{where}.{kind}: a list of {', '.join(ACTS)}")
        for a in acts:
            if not asks(kind, a):
                raise ConfigError(
                    f"{where}.{kind}: {a} on {kinds.name(kind)} asks nothing "
                    f"(known: {', '.join(ACTS)})"
                )
        out[kind] = list(acts)
    return out


def _classes(acknowledge: object) -> list[str]:
    if isinstance(acknowledge, str):
        return [acknowledge]
    return list(acknowledge) if isinstance(acknowledge, list | tuple) else []


def _check_acknowledge(value: object, where: str) -> None:
    names = [value] if isinstance(value, str) else value
    if not isinstance(value, bool) and not (
        isinstance(names, list | tuple) and names and all(n in PRIVACY for n in names)
    ):
        raise ConfigError(
            f"{where}: 'acknowledge' must be true or false, or the classes of "
            f"radio you confirm ({', '.join(PRIVACY)})"
        )


def parse_sdr_source(spec: str, region: str | None = None) -> SdrTuning:
    """``sdr:SERIAL/MHZ[?gain=20&ppm=0&center=99.2&rate=2400000&deemphasis=50&mode=nfm
    &channel=12.5&squelch=-40&ack=1]`` for ``--source``."""
    parts = urlsplit(spec)
    serial, _, mhz = parts.path.partition("/")
    if parts.scheme != "sdr" or not serial or not mhz:
        raise ConfigError(f"{spec!r}: expected sdr:SERIAL/MHZ, e.g. sdr:00001234/99.0")
    _check_serial(serial, spec)
    q = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    unknown = set(q) - {
        "gain",
        "ppm",
        "center",
        "rate",
        "deemphasis",
        "mode",
        "channel",
        "squelch",
        "ack",
    }
    if unknown:
        raise ConfigError(f"{spec!r}: unknown options {sorted(unknown)}")
    _check_mhz(mhz, spec)
    try:
        check_tunable(frequency_hz(mhz), tuners.reach(serial))  # that receiver's, as it said
    except ValueError as e:
        raise ConfigError(f"{spec}: {e}", "not_reached") from e
    try:
        freq = float(mhz)
        mode = q.get("mode") or default_mode(freq * 1e6, region)
        # Tune below the station so it doesn't sit on the centre (DC) bin.
        center = float(q.get("center", freq - OFF_CENTRE_HZ.get(mode, 250_000) / 1e6))
        rate = int(q.get("rate", DEFAULT_SAMPLE_RATE))
        gain = float(q.get("gain", 20))
        ppm = int(q.get("ppm", 0))
        deemphasis = float(q.get("deemphasis", 50))
        channel = float(q["channel"]) * 1e3 if "channel" in q else None
        squelch = float(q["squelch"]) if "squelch" in q else None
    except ValueError as e:
        raise ConfigError(f"{spec!r}: {e}") from e
    # As build_station checks them: a bad one would only fail on the dongle's thread.
    if channel is not None and not MIN_CHANNEL_HZ <= channel <= MAX_CHANNEL_HZ:
        raise ConfigError(
            f"{spec!r}: channel must be {MIN_CHANNEL_HZ / 1e3:g} to "
            f"{MAX_CHANNEL_HZ / 1e3:g} kHz, e.g. 12.5 or 25"
        )
    if not deemphasis > 0:  # NaN too
        raise ConfigError(f"{spec!r}: deemphasis must be a positive number of µs (50 or 75)")
    device = build_device(
        {
            "id": "cli",
            "serial": serial,
            "center_mhz": center,
            "gain_db": gain,
            "sample_rate": rate,
            "ppm": ppm,
        },
        spec,
    )
    # A gain given for a window below 30 MHz is its gain there (``bandplan.gain_at``).
    if "gain" in q and bandplan.takes_hf(device):
        device = replace(device, hf_gain_db=gain)
    tuning_hz = _pick_frequency((freq,), device, mode)
    if tuning_hz is None:
        raise ConfigError(
            f"{spec!r}: {mhz_text(freq)} MHz is outside the band around {mhz_text(center)} MHz"
        )
    width = WFM_CHANNEL_HZ if mode == "wfm" else channel
    radio_policy(tuning_hz, mode, region, q.get("ack") in ("1", "true", "yes"), spec, width)
    if not off_centre(tuning_hz, device.center_hz, mode, channel):
        raise ConfigError(
            f"{spec!r}: {mhz_text(freq)} MHz is at the centre of the band around "
            f"{mhz_text(center)} MHz, where every "
            "receiver hears a hum of its own, so the sound would never fall silent; leave out "
            "center= or give another"
        )
    return SdrTuning(device, tuning_hz, deemphasis, mode, channel, squelch)


ANY_RECEIVER = "any"  # ``device = "any"``: whichever receiver hears the station


def build_station(
    d: Mapping[str, Any],
    where: str,
    devices: Mapping[str, SdrDevice] | None = None,
    region: str | None = None,
    prefer: str | None = None,
    listening: Collection[str] | None = None,
) -> Station:
    """A station from its table. A radio station's ``device`` is a receiver's id, or ``"any"``
    (also what a station with a frequency and no other source has, when there are receivers):
    then it is on the first receiver, in the file's order, that hears it where it is tuned.
    ``prefer`` is a receiver to put it on first when that one hears it: the one the app has
    chosen to write it (radio/keeper.py). ``listening``: the kinds of radio the settings it is
    read from confirm listening to (``acknowledged``).

    A station that is on any receiver only because it names none loads wherever it loaded
    before receivers could be chosen: one whose kind of radio wants a confirmation it doesn't
    give is listed switched off until it gets one (as when a region changes its class), and
    one that can't be placed on a receiver (a setting only a receiver checks) loads as it did,
    with no source."""
    try:
        return _build_station(d, where, devices, region, prefer, listening=listening)
    except ConfigError as e:
        if d.get("device") is not None or not devices:
            raise
        plain = _build_station(
            d, where, devices, region, prefer, implicit=False, listening=listening
        )
        if plain.sdr is not None or e.code != "acknowledge":
            return plain
        try:
            unconfirmed = _build_station({**d, "acknowledge": True}, where, devices, region, prefer)
        except ConfigError:
            return plain
        return replace(unconfirmed, disabled=True, unconfirmed=str(e))


def station_kind(
    d: Mapping[str, Any],
    devices: Mapping[str, SdrDevice] | None = None,
    region: str | None = None,
) -> str | None:
    """The kind of radio (privacy class) a station made from table ``d`` would be, decided as
    ``build_station`` decides it: its channel's width (``mode``, ``channel_khz``), a watch's
    strictest kind, ``privacy_floor``, a remote station's stated ``privacy``. Whether that
    kind is confirmed doesn't change it. None when ``d`` makes no station."""
    try:
        return build_station({**d, "acknowledge": True}, "station", devices, region).privacy
    except ConfigError:
        return None


def _build_station(  # noqa: C901 - every key of a station checked, each with its own message
    d: Mapping[str, Any],
    where: str,
    devices: Mapping[str, SdrDevice] | None,
    region: str | None,
    prefer: str | None,
    *,
    implicit: bool = True,
    listening: Collection[str] | None = None,
) -> Station:
    station_id = d.get("id")
    if not isinstance(station_id, str) or not _STATION_ID.fullmatch(station_id):
        raise ConfigError(f"{where}: 'id' must be lowercase letters, digits, '-' or '_'")
    if station_id == EAR_ID:
        raise ConfigError(f"{where}: the id {EAR_ID!r} is the page player's: choose another")
    where = f"{where} ({station_id})"

    language = d.get("language")
    if language is None:
        raise ConfigError(f"{where}: 'language' is required (here or in [defaults])")
    from wavescribe.asr.language import AUTO

    if language != AUTO:  # auto: each utterance in the language heard (asr/language.py)
        _check_language(language, where)
    languages = _languages(d, "languages", where)
    if languages and language != AUTO:
        raise ConfigError(f"{where}: 'languages' narrows language 'auto' to the ones it may be")
    translate_to = _languages(d, "translate_to", where)
    alert_languages = _languages(d, "alert_languages", where)

    priority = d.get("priority", 5)
    if not isinstance(priority, int) or priority < 1:
        raise ConfigError(f"{where}: 'priority' must be a positive integer")

    fm_mhz = _frequencies(d, "fm_mhz", where)
    # `mhz` is any SDR frequency (an NFM channel, an airband frequency); `fm_mhz` is broadcast FM.
    mhz = _frequencies(d, "mhz", where)
    freqs = mhz or fm_mhz
    for f in (*fm_mhz, *mhz):
        _check_mhz(f, f"{where}: frequency")
    mw_khz = d.get("mw_khz")
    if mw_khz is not None and not _is_number(mw_khz):
        raise ConfigError(f"{where}: 'mw_khz' must be a frequency in kHz, e.g. 900")
    # fm_mhz is broadcast FM; a bare mhz is demodulated as its band plan says.
    mode = d.get("mode") or ("wfm" if not mhz else default_mode(freqs[0] * 1e6, region))

    name = str(d.get("name", station_id))
    sdr, privacy, band, privacy_region, out_of_reach = None, "broadcast", None, None, None
    pin = d.get("pin", False)
    if not isinstance(pin, bool):
        raise ConfigError(f"{where}: 'pin' must be true or false")
    device_id = d.get("device")
    sourced = any(d.get(k) is not None for k in ("stream", "stream_hls", "remote"))
    radio = freqs or d.get("watch") is not None
    if implicit and device_id is None and devices and not sourced and radio:
        device_id = ANY_RECEIVER  # radio with no receiver named: whichever hears it
    if pin and device_id != ANY_RECEIVER:
        raise ConfigError(
            f"{where}: 'pin' is for device \"any\"; a receiver named in 'device' is pinned already"
        )
    if device_id is not None:
        known = devices or {}
        if device_id == ANY_RECEIVER and not known:
            raise ConfigError(f'{where}: device "any" needs a receiver ([[device]])', "no_receiver")
        if device_id != ANY_RECEIVER and device_id not in known:
            raise ConfigError(
                f"{where}: unknown device {device_id!r} (known: {', '.join(known) or 'none'})",
                "no_receiver",
            )
        if mode not in MODES:
            raise ConfigError(f"{where}: {BAD_MODE}", "bad_mode")
        deemphasis = d.get("deemphasis_us", 50.0)
        if not isinstance(deemphasis, int | float) or deemphasis <= 0:
            raise ConfigError(f"{where}: 'deemphasis_us' must be a positive number (50 or 75)")
        channel = d.get("channel_khz")
        squelch = d.get("squelch_db")
        for key, value in (("channel_khz", channel), ("squelch_db", squelch)):
            if value is not None and not isinstance(value, int | float):
                code = "bad_channel" if key == "channel_khz" else "bad_squelch"
                raise ConfigError(f"{where}: '{key}' must be a number", code)
        if channel and not MIN_CHANNEL_HZ <= channel * 1e3 <= MAX_CHANNEL_HZ:
            raise ConfigError(
                f"{where}: 'channel_khz' must be {MIN_CHANNEL_HZ / 1e3:g} to "
                f"{MAX_CHANNEL_HZ / 1e3:g}, e.g. 12.5 or 25",
                "bad_channel",
            )
        if d.get("watch") is None and not freqs:
            raise ConfigError(
                f"{where}: give the frequency it is on: mhz, or fm_mhz for broadcast FM",
                "bad_frequency",
            )

        def place_on(device: SdrDevice) -> tuple[Watch | None, str, float | None, int, str | None]:
            if d.get("watch") is not None:
                w, m, width, unheard = _plan_watch(d, device, region, where, name)
                return w, m, width, w.middle_hz, unheard
            # The frequency nearest the centre among those the device hears. None heard: the
            # station is kept, out of reach, until the device is tuned where it hears one.
            every = [round(f * 1e6) for f in freqs]
            heard = [f for f in every if hears(device, f, mode, channel and channel * 1e3)]
            f = min(heard or every, key=lambda f: abs(f - device.center_hz))
            return None, mode, None, f, None if heard else _unheard(name, device, f, mode, every)

        named = device_id != ANY_RECEIVER
        order = [known[device_id]] if named else list(known.values())
        if prefer in known and known[prefer] is not order[0]:
            order.insert(0, known[prefer])
        placed = [(x, place_on(x)) for x in order]
        # The first that hears it; none: the one named (or the first), out of reach.
        device, (watch, mode, watch_width, freq, out_of_reach) = next(
            (p for p in placed if p[1][4] is None),
            next(p for p in placed if not named or p[0].id == device_id),
        )
        if out_of_reach is not None and not named:
            out_of_reach = _unheard_anywhere(watch, freq, device)

        width = WFM_CHANNEL_HZ if mode == "wfm" else channel * 1e3 if channel else watch_width
        # A watch takes the strictest class of any channel in its window.
        policed = watch.strictest_in(region, width) if watch else freq

        acknowledge, floor = d.get("acknowledge", False), d.get("privacy_floor")
        _check_acknowledge(acknowledge, where)
        if floor is not None and floor not in PRIVACY:
            raise ConfigError(f"{where}: 'privacy_floor' must be one of {', '.join(PRIVACY)}")
        if (
            floor is not None
            and acknowledge is not True
            and acknowledged(acknowledge, floor, listening)
        ):
            # Kept in the stricter class it was confirmed for: it runs as that class, confirmed.
            heard_as, _ = radio_policy(policed, mode, region, True, where, width)
            kept = floor != heard_as and stricter_kind(floor, heard_as) == floor
            acknowledge = True if kept else acknowledge
        privacy, band = radio_policy(
            policed, mode, region, acknowledge, where, width, listening=listening
        )
        if watch and isinstance(watch.spec, str):
            band = watch.spec
        if floor is not None and floor != privacy and stricter_kind(floor, privacy) == floor:
            privacy_region, privacy = privacy, floor
        sdr = SdrTuning(
            device,
            freq,
            float(deemphasis),
            mode,
            channel * 1e3 if channel else watch_width,
            squelch,
            watch,
        )

    remote, remote_station = d.get("remote"), d.get("remote_station")
    if remote is not None:
        pushed = remote == "push"  # the other machine pushes to our /feed/v1/ingest
        if not pushed and (
            not isinstance(remote, str) or not re.match(r"^https?://[^\s/]+", remote)
        ):
            raise ConfigError(f"{where}: 'remote' must be the other machine's http(s) URL")
        if not isinstance(remote_station, str) or not remote_station:
            raise ConfigError(f"{where}: 'remote' needs 'remote_station' (its id over there)")
    heard_in = _sound_input(d, where)
    if (stated := d.get("privacy")) is not None:
        privacy = _stated_kind(stated, remote is not None, heard_in, d, where, listening)
    for key in ("stream", "stream_hls"):  # ffmpeg opens files and sockets too: http(s) only
        url = d.get(key)
        if url is not None and (
            not isinstance(url, str) or not re.match(r"^https?://[^\s/]+", url.strip(), re.I)
        ):
            raise ConfigError(f"{where}: '{key}' must be an http(s) URL")

    for key in ("transcribe", "translate"):
        if not isinstance(d.get(key, True), bool):
            raise ConfigError(f"{where}: '{key}' must be true or false")
    allow_certificate = d.get("accept_invalid_certificate", False)
    if not isinstance(allow_certificate, bool):
        raise ConfigError(f"{where}: 'accept_invalid_certificate' must be true or false")
    if allow_certificate and not (d.get("stream") or d.get("stream_hls")):
        raise ConfigError(
            f"{where}: 'accept_invalid_certificate' is for a station heard from "
            "its internet address (stream or stream_hls)"
        )

    return Station(
        id=station_id,
        name=name,
        language=language,
        translate_to=translate_to,
        alert_languages=alert_languages,
        priority=priority,
        stream=d.get("stream"),
        stream_hls=d.get("stream_hls"),
        accept_invalid_certificate=allow_certificate,
        fm_mhz=fm_mhz,
        mhz=mhz,
        mw_khz=float(mw_khz) if mw_khz is not None else None,
        sdr=sdr,
        remote=remote.rstrip("/") if remote else None,
        remote_station=remote_station if remote else None,
        remote_token=d.get("remote_token") if remote else None,
        privacy=privacy,
        band=band,
        privacy_region=privacy_region,
        privacy_set=stated,
        transcribe=d.get("transcribe", True),
        translate=d.get("translate", True),
        languages=languages,
        out_of_reach=out_of_reach,
        receiver=device_id if sdr is not None else None,
        pin=pin and sdr is not None,
        input=heard_in,
    )


# What a station on a sound input can't have besides it: another source, a frequency.
_NOT_WITH_INPUT = ("stream", "stream_hls", "remote", "device", "fm_mhz", "mhz", "watch", "mw_khz")


def _sound_input(d: Mapping[str, Any], where: str) -> SoundInput | None:
    """A station's ``input``, checked (``sound_input.parse``), or None without one."""
    if d.get("input") is None:
        return None
    try:
        heard_in = sound_input.parse(d["input"])
    except ValueError as e:
        raise ConfigError(f"{where}: {e}") from e
    if given := [k for k in _NOT_WITH_INPUT if d.get(k) not in (None, [], ())]:
        raise ConfigError(
            f"{where}: a station on a sound input hears only its input, not {', '.join(given)}"
        )
    return heard_in


def _stated_kind(
    stated: object,
    remote: bool,
    heard_in: SoundInput | None,
    d: Mapping[str, Any],
    where: str,
    listening: Collection[str] | None,
) -> str:
    """A station's own ``privacy``: a remote station's, as its sender says it, or the kind of
    radio a station on a sound input hears, the person's choice. One that asks a confirmation
    to listen to (private radio) is refused without it, as radio heard here is."""
    if (not remote and heard_in is None) or stated not in PRIVACY:
        classes = ", ".join(PRIVACY)
        raise ConfigError(
            f"{where}: 'privacy' is for remote stations and sound inputs, one of {classes}; "
            "radio heard here has its band's class"
        )
    acknowledge = d.get("acknowledge", False)
    if heard_in is not None and bandplan.POLICIES[stated].needs_ack:
        _check_acknowledge(acknowledge, where)
        if not acknowledged(acknowledge, stated, listening):
            raise _unconfirmed(
                f"{where}: {heard_in.device} is to hear {KIND}.", stated, acknowledge
            )
    return stated


def source_kind(s: Station) -> str:
    """Where a station's sound comes from, as the page and the API say it: ``remote`` (another
    Wavescribe's text), ``sdr`` (a receiver), ``input`` (a sound input) or ``stream``."""
    return "remote" if s.remote else "sdr" if s.sdr else "input" if s.input else "stream"


def _unheard_anywhere(watch: Watch | None, freq_hz: int, device: SdrDevice) -> str:
    """Why a station that any receiver may write waits, in one line: no receiver is tuned
    where it is heard. It names the page's act that starts it, moving ``device`` (the receiver
    it is placed on: starting it moves that one, ``RadioService.start_station``) there."""
    from wavescribe.radio.words import receiver_name

    what = (
        f"that hears all of {watch.label}"
        if watch is not None
        else f"at {mhz_text(freq_hz / 1e6)} MHz"
    )
    return (
        f"Waits for a receiver {what}: none is tuned there now. Move Receiver "
        f"{receiver_name(device.id)} there."
    )


def _plan_watch(
    d: Mapping[str, Any], device: SdrDevice, region: str | None, where: str, name: str
) -> tuple[Watch, str, float, str | None]:
    """A watch's window (radio/watch.py), and why its device doesn't hear all of it where it
    is tuned, if it doesn't (``heard_by``)."""
    from wavescribe.dsp.activity import THRESHOLD_DB
    from wavescribe.radio.watch import WatchError, outside, plan_centre, plan_window

    spec, channel = d["watch"], d.get("channel_khz")
    threshold = d.get("threshold_db", THRESHOLD_DB)
    if not _is_number(threshold) or not 3 <= threshold <= 40:
        raise ConfigError(
            f"{where}: 'threshold_db' must be 3 to 40 (dB over the noise floor)", "bad_threshold"
        )
    try:
        watch, mode, width = plan_window(
            tuple(spec) if isinstance(spec, list) else spec,
            region or AUTO,
            rate=device.sample_rate,
            mode=d.get("mode"),
            channel_hz=channel * 1e3 if _is_number(channel) else None,
            threshold_db=threshold,
        )
    except WatchError as e:
        raise ConfigError(f"{where}: {e}", e.code, **e.extra) from None
    unheard = None
    if missing := outside(watch, device.center_hz, device.sample_rate, width):
        from wavescribe.radio.words import receiver_name

        rx = receiver_name(device.id)
        tip = _receiver_tip(rx, plan_centre(watch, width, device.sample_rate))
        unheard = (
            f"Receiver {rx} doesn't hear all of {watch.label} where it is "
            f"tuned now: {len(missing)} of the {len(watch.channels)} channels {name} watches are "
            f"outside what it hears. {tip}, or have {name} watch the part it hears."
        )
    return watch, mode, width, unheard


def _check_language(tag: object, where: str) -> None:
    if not isinstance(tag, str) or not _BCP47.fullmatch(tag):  # $ alone allows a trailing newline
        raise ConfigError(
            f"{where}: {tag!r} is not a BCP-47 language tag: write one such as fr, es-MX or pt-BR"
        )
