# SPDX-License-Identifier: Apache-2.0
import re
import tomllib
from pathlib import Path

import pytest

from wavescribe.config import (
    DEFAULT_STATIONS_PATH,
    EXAMPLE_STATIONS_PATH,
    ConfigError,
    SdrDevice,
    load_stations,
    no_stations_hint,
    parse_sdr_source,
    parse_stations,
    read_stations,
    station_kind,
)

P = Path("test.toml")


def test_example_config_loads() -> None:
    """The general example names no country or language first: each station sets its own, one
    language per station and none of them Portuguese (that is stations.pt.example.toml), and no
    language to read in is picked for whoever copies it."""
    text = EXAMPLE_STATIONS_PATH.read_text(encoding="utf-8")
    raw = tomllib.loads(text)
    assert "language" not in (raw.get("defaults") or {})
    assert all("language" in s for s in raw["station"])
    cfg = load_stations(EXAMPLE_STATIONS_PATH)
    languages = [s.language.split("-")[0] for s in cfg.stations]
    assert 4 <= len(languages) <= 5 and len(set(languages)) == len(languages)
    assert "pt" not in languages
    for s in cfg.stations:
        # No language to read in is picked for whoever copies it: it follows the home's.
        assert s.translate_to == () and s.alert_languages == () and s.id in cfg.follows_home
        assert (s.stream or s.stream_hls or "").startswith(("https://", "http://"))
        assert s.fm_mhz == () and s.sdr is None  # a frequency only once you give yours
    assert [s.priority for s in cfg.stations].count(1) == 1
    # The file the doctor, the home hint and the API guide point to for a station's fields.
    for field in (
        "deemphasis_us",
        "priority",
        "stream_hls",
        "accept_invalid_certificate",
        "fm_mhz",
        "[[device]]",
        "[[antenna]]",
        "[radio.confirmed]",
    ):
        assert field in text, field


def test_the_portugal_example_keeps_its_three_stations() -> None:
    cfg = load_stations(Path("config/stations.pt.example.toml"))
    assert [s.id for s in cfg.stations] == ["tsf", "renascenca", "observador"]
    tsf = cfg.get("tsf")
    assert tsf.language == "pt-PT" and tsf.priority == 2
    assert tsf.translate_to == () and "tsf" in cfg.follows_home
    assert tsf.stream and tsf.stream.startswith("https://")


def test_a_medium_wave_frequency_is_still_read_from_files_that_have_one() -> None:
    """``mw_khz`` isn't in the example any more (medium wave isn't received, so it does
    nothing), but a stations file written from the old example still loads."""
    station = {"id": "a", "language": "es-ES", "stream": "https://example.org/a.mp3"}
    cfg = parse_stations({"station": [{**station, "mw_khz": 585}]}, P)
    assert cfg.get("a").mw_khz == 585.0 and cfg.get("a").sdr is None
    with pytest.raises(ConfigError, match="'mw_khz' must be a frequency in kHz"):
        parse_stations({"station": [{**station, "mw_khz": "585 kHz"}]}, P)


def test_station_overrides_defaults() -> None:
    cfg = parse_stations(
        {
            "defaults": {"language": "pt-PT", "translate_to": ["en"]},
            "station": [
                {"id": "a", "stream": "https://example.org/a.mp3"},
                {"id": "b", "language": "es-ES", "translate_to": ["en", "uk"]},
            ],
        },
        P,
    )
    assert cfg.get("a").language == "pt-PT"
    assert cfg.get("b").language == "es-ES"
    assert cfg.get("b").translate_to == ("en", "uk")
    assert cfg.get("a").priority == 5


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"station": [{"id": "a", "language": "pt", "strem": "x"}]}, "unknown keys"),
        ({"station": [{"id": "a"}]}, "'language' is required"),
        ({"station": [{"id": "a", "language": "pt", "stream": "file:///etc/hosts"}]}, "an http"),
        ({"station": [{"id": "a", "language": "pt", "stream_hls": "concat:a|b"}]}, "an http"),
        ({"station": [{"id": "a", "language": "Portuguese!"}]}, "not a BCP-47"),
        ({"station": [{"id": "a", "language": "pt\n"}]}, "not a BCP-47"),
        ({"station": [{"id": "A b", "language": "pt"}]}, "'id' must be"),
        ({"station": [{"id": "a\n", "language": "pt"}]}, "'id' must be"),
        (
            {
                "device": [{"id": "d\n", "serial": "00001234", "center_mhz": 94.0, "gain_db": 20}],
                "station": [{"id": "a", "language": "pt"}],
            },
            "'id' must be",
        ),
        (
            {"station": [{"id": "a", "language": "pt"}, {"id": "a", "language": "pt"}]},
            "duplicate",
        ),
        ({"station": [{"id": "a", "language": "pt", "priority": 0}]}, "priority"),
        ({"stations": []}, "unknown top-level"),
        # A value of the wrong shape is named, never read letter by letter or key by key.
        (
            {"station": [{"id": "a", "language": "pt", "translate_to": "en"}]},
            r"station #1 \(a\): 'translate_to' must be a list of language tags, e.g. \[\"en\"\]",
        ),
        (
            {"station": [{"id": "a", "language": "pt", "alert_languages": "uk"}]},
            r"'alert_languages' must be a list of language tags, e.g. \[\"uk\"\]",
        ),
        (
            {"station": {"id": "a", "language": "pt"}},
            r"test.toml: stations are written as \[\[station\]\], with double brackets",
        ),
        (
            {"device": {"id": "a"}, "station": [{"id": "a", "language": "pt"}]},
            r"test.toml: devices are written as \[\[device\]\], with double brackets",
        ),
        ({"station": ["antena1"]}, r"test.toml station #1: must be a \[\[station\]\] table"),
        ({"radio": 5, "station": [{"id": "a", "language": "pt"}]}, r"\[radio\] must be a table"),
        ({"defaults": "pt", "station": [{"id": "a"}]}, r"\[defaults\] must be a table"),
        (
            {"station": [{"id": "a", "language": "pt", "fm_mhz": "abc"}]},
            r"station #1 \(a\): 'fm_mhz' must be a frequency in MHz or a list of them, e.g. 99.0",
        ),
        ({"station": [{"id": "a", "language": "pt", "mhz": [446.1, True]}]}, "'mhz' must be a"),
        (
            {"station": [{"id": "a", "language": "pt", "mw_khz": "666 kHz"}]},
            r"station #1 \(a\): 'mw_khz' must be a frequency in kHz, e.g. 666",
        ),
    ],
)
def test_invalid_configs(raw: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_stations(raw, P)


def test_unknown_station_lists_known_ids() -> None:
    cfg = parse_stations({"station": [{"id": "a", "language": "pt"}]}, P)
    with pytest.raises(ConfigError, match="known: a"):
        cfg.get("zz")


def test_a_home_without_a_stations_file_has_no_stations_not_the_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = read_stations()
    assert cfg.stations == () and cfg.devices == () and dict(cfg.defaults) == {}
    assert cfg.path == DEFAULT_STATIONS_PATH and cfg.radio_region is None
    with pytest.raises(ConfigError, match="unknown station 'news': there are no stations yet"):
        cfg.get("news")
    # A file asked for by name is read, and must be there.
    with pytest.raises(ConfigError, match=r"mine\.toml: not found"):
        read_stations(tmp_path / "mine.toml")
    (tmp_path / "config").mkdir()
    DEFAULT_STATIONS_PATH.write_text('[[station]]\nid = "uno"\nlanguage = "es-ES"\n')
    assert [s.id for s in read_stations().stations] == ["uno"]


def test_a_stations_file_with_no_stations_is_a_home_with_none_yet() -> None:
    """Receivers and defaults in the file, stations added on the page: none here is no fault."""
    device = {"id": "a", "serial": "00001234", "center_mhz": 98.0, "gain_db": 20}
    cfg = parse_stations({"defaults": {"language": "es-ES"}, "device": [device]}, P)
    assert cfg.stations == () and [d.id for d in cfg.devices] == ["a"]
    assert parse_stations({}, P).stations == ()


def test_the_hint_for_no_stations_names_the_page_and_the_example_to_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.home import packaged

    monkeypatch.chdir(tmp_path)  # a home with no config/: the example that comes with Wavescribe
    hint = no_stations_hint()
    assert hint.startswith("there are no stations yet: add one on the page (")
    assert "serve --open), or copy " in hint
    assert hint.endswith(
        f"copy {packaged('stations.example.toml')} to config/stations.toml and edit it"
    )


@pytest.mark.parametrize("path", sorted(Path("config").glob("stations*.example.toml")), ids=str)
def test_every_example_config_loads(path: Path) -> None:
    cfg = load_stations(path)
    for s in cfg.stations:
        assert s.stream or s.stream_hls or s.fm_mhz or s.mw_khz, s.id


def test_a_list_names_no_language_to_read_in_and_its_stations_follow_the_homes() -> None:
    from wavescribe.settings import effective_config

    base = load_stations(Path("config/stations.world.example.toml"))
    assert all(s.translate_to == () for s in base.stations)  # in their own words, until chosen
    cfg, errors = effective_config(base, {"home": {"translate_to": ["en"]}})
    assert not errors
    assert cfg.get("bbc-ws").translation_targets == ()  # already in English
    assert cfg.get("dlf").translation_targets == ("en",)
    assert cfg.get("dlf").alert_languages == ("en",)
    none, _ = effective_config(base, {"home": {"translate": False}})
    assert none.get("dlf").translation_targets == ()


SDR_RAW = {
    "defaults": {"language": "pt-PT"},
    "device": [{"id": "a", "serial": "00001234", "center_mhz": 94.0, "gain_db": 20}],
    "station": [
        {"id": "near", "fm_mhz": [99.9, 94.4], "device": "a"},
        {"id": "far", "fm_mhz": 100.0, "stream": "https://example.org/far.mp3"},
    ],
}


def test_station_on_a_device_gets_the_frequency_it_can_hear() -> None:
    cfg = parse_stations(SDR_RAW, P)
    (dev,) = cfg.devices
    assert (dev.serial, dev.center_hz, dev.gain_db, dev.sample_rate) == (
        "00001234",
        94_000_000,
        20.0,
        2_400_000,
    )
    near = cfg.get("near").sdr
    assert near is not None and near.freq_hz == 94_400_000 and near.device is dev
    assert near.deemphasis_us == 50.0
    assert cfg.get("far").sdr is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"station": [{"id": "s", "device": "a"}]}, "give the frequency it is on"),
        ({"station": [{"id": "s", "fm_mhz": 94.4, "device": "b"}]}, "unknown device 'b'"),
        (
            {"device": [{"id": "a", "serial": "has space", "center_mhz": 94.0, "gain_db": 20}]},
            "no spaces",
        ),
        ({"device": [{"id": "a", "serial": "00001234", "center_mhz": 94.0}]}, "gain_db"),
        (
            {
                "device": [
                    {
                        "id": "a",
                        "serial": "00001234",
                        "center_mhz": 94.0,
                        "gain_db": 20,
                        "sample_rate": 2_048_000,
                    }
                ]
            },
            "multiple of 240000",
        ),
        (
            {
                "device": [
                    {
                        "id": "a",
                        "serial": "00001234",
                        "center_mhz": 94.0,
                        "gain_db": 20,
                        "sample_rate": 720_000,
                    }
                ]
            },
            "isn't one the receiver takes",
        ),
        (
            {
                "device": [
                    {"id": "a", "serial": "00001234", "center_mhz": 94.0, "gain_db": 20},
                    {"id": "b", "serial": "00001234", "center_mhz": 103.5, "gain_db": 20},
                ]
            },
            "already used",
        ),
        (
            {
                "device": [
                    {"id": "a", "serial": "00001234", "center_mhz": 94_000_000, "gain_db": 20}
                ]
            },
            "94000000 looks like Hz; frequencies are in MHz: 94",
        ),
        (
            {"device": [{"id": "a", "serial": "00001234", "center_mhz": 0.3, "gain_db": 20}]},
            "long wave isn't received",
        ),
        (
            {"station": [{"id": "s", "mhz": 446_006_250, "device": "a"}]},
            "looks like Hz; frequencies are in MHz: 446.00625",
        ),
        (
            {"station": [{"id": "s", "mhz": 145_500, "device": "a"}]},
            "looks like kHz; frequencies are in MHz: 145.5",
        ),
        ({"station": [{"id": "s", "mhz": float("inf"), "device": "a"}]}, "give a frequency in MHz"),
        (
            {
                "device": [
                    {"id": "a", "serial": "00001234", "center_mhz": 94.0, "gain_db": 20, "ppm": 1.5}
                ]
            },
            "must be a whole number",
        ),
        (
            {
                "device": [
                    {
                        "id": "a",
                        "serial": "00001234",
                        "center_mhz": 94.0,
                        "gain_db": 20,
                        "ppm": 5200,
                    }
                ]
            },
            "from -500 to 500",
        ),
        ({"station": [{"id": "s", "fm_mhz": -94.4, "device": "a"}]}, "give a frequency in MHz"),
    ],
)
def test_invalid_sdr_configs(change: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_stations({**SDR_RAW, **change}, P)


def test_a_station_its_device_doesnt_hear_is_kept_out_of_reach() -> None:
    far = parse_stations({**SDR_RAW, "station": [{"id": "s", "fm_mhz": 99.0, "device": "a"}]}, P)
    assert far.get("s").out_of_reach.startswith("Receiver A doesn't hear s where it is tuned")
    assert far.get("s").sdr.freq_hz == 99_000_000  # where it would be heard, for the page


def test_a_narrowband_channel_on_the_devices_centre_is_out_of_reach() -> None:
    def station(mhz: float, centre: float, **more: object) -> dict:
        return {
            "defaults": {"language": "pt-PT"},
            "radio": {"region": "cept"},
            "device": [{"id": "a", "serial": "00001234", "center_mhz": centre, "gain_db": 20}],
            "station": [{"id": "s", "mhz": mhz, "device": "a", "acknowledge": True, **more}],
        }

    def unheard(*a: float, **more: object) -> str | None:
        return parse_stations(station(*a, **more), P).get("s").out_of_reach

    # Walkie-talkie channel 1 on a device set to the round number next to it: 6.25 kHz off.
    assert re.search(r"tuned exactly to s .*Centre it on 445\.75625 MHz", unheard(446.00625, 446.0))
    # A 25 kHz channel reaches further.
    assert "tuned exactly to" in unheard(156.8, 156.78, channel_khz=25)
    assert unheard(446.00625, 445.99) is None  # 16 kHz off, a 12.5 kHz channel
    assert unheard(118.1, 118.075, mode="am") is None  # the next 25 kHz airband channel
    # A broadcast station is far above the spike and may sit on it.
    fm = parse_stations({**SDR_RAW, "station": [{"id": "s", "fm_mhz": 94.0, "device": "a"}]}, P)
    assert fm.get("s").out_of_reach is None


def test_a_device_carries_its_frequency_correction() -> None:
    assert parse_stations(SDR_RAW, P).devices[0].ppm == 0
    raw = {**SDR_RAW, "device": [{**SDR_RAW["device"][0], "ppm": -37}]}
    assert parse_stations(raw, P).devices[0].ppm == -37
    assert parse_sdr_source("sdr:00001234/94.4?ppm=52").device.ppm == 52
    with pytest.raises(ConfigError, match="ppm"):
        parse_sdr_source("sdr:00001234/94.4?ppm=1.5")


def test_sdr_source_override() -> None:
    t = parse_sdr_source("sdr:00001234/94.4?gain=12.5")
    assert (t.device.serial, t.freq_hz, t.device.gain_db) == ("00001234", 94_400_000, 12.5)
    assert t.device.center_hz == 94_100_000  # 300 kHz below, off the centre bin
    for bad, message in [
        ("sdr:00001234", "expected"),
        ("sdr:00001234/94.4?gian=3", "unknown options"),
        ("sdr:00001234/94.4?center=97", "outside the band"),
        ("sdr:00001234/94400000", "looks like Hz"),
        ("sdr:00001234/nan", "give a frequency in MHz"),
        # librtlsdr takes 225-300 kHz and 0.9-3.2 MHz only; rtl_sdr would exit at once.
        ("sdr:00001234/94.4?rate=480000", "isn't one the receiver takes: leave it out"),
        ("sdr:00001234/94.4?rate=3360000", "isn't one the receiver takes: leave it out"),
        # A narrowband channel on the dongle's own spike, as stations.toml refuses it.
        ("sdr:00001234/446.00625?mode=nfm&ack=1&center=446.00625", "at the centre"),
        # Checked as stations.toml checks them, not on the dongle's thread.
        ("sdr:00001234/446.00625?mode=nfm&ack=1&channel=100", "channel must be 2.5 to 30 kHz"),
        ("sdr:00001234/94.4?deemphasis=0", "deemphasis must be a positive number"),
        ("sdr:00001234/94.4?deemphasis=nan", "deemphasis must be a positive number"),
    ]:
        with pytest.raises(ConfigError, match=message):
            parse_sdr_source(bad)
    assert parse_sdr_source("sdr:00001234/446.00625?mode=nfm&ack=1").device.center_hz == 445_756_250
    assert parse_sdr_source("sdr:00001234/94.4?rate=960000").device.sample_rate == 960_000


def test_a_tunings_frequencies_are_written_as_people_write_them() -> None:
    """To the hertz, as everywhere else, never as a number prints: 97, not 97.0."""
    with pytest.raises(ConfigError) as said:
        parse_sdr_source("sdr:SNA1B/94.4?center=97")
    assert "94.4 MHz is outside the band around 97 MHz" in str(said.value)


def test_a_stations_class_goes_by_its_channel_width() -> None:
    def privacy(**more: object) -> str:
        raw = {
            "defaults": {"language": "es-ES"},
            "radio": {"region": "cept"},
            "device": [{"id": "a", "serial": "00001234", "center_mhz": 379.7, "gain_db": 20}],
            "station": [{"id": "s", "mhz": 379.99, "device": "a", "acknowledge": True, **more}],
        }
        return parse_stations(raw, P).stations[0].privacy

    # 10 kHz below the digital services from 380 MHz: a channel as wide as the plan's default
    # reaches them; a 2.5 kHz one stays clear of them.
    assert privacy() == "digital"
    assert privacy(channel_khz=2.5) == "private"
    assert privacy(channel_khz=25) == "digital"


def test_an_invalid_certificate_is_allowed_per_station_and_off_by_default() -> None:
    station = {"id": "a", "language": "es-ES", "stream": "https://example.org/a.mp3"}
    allowed = {**station, "id": "b", "accept_invalid_certificate": True}
    cfg = parse_stations({"station": [station, allowed]}, P)
    assert cfg.get("a").accept_invalid_certificate is False
    assert cfg.get("b").accept_invalid_certificate is True
    with pytest.raises(ConfigError, match="'accept_invalid_certificate' must be true or false"):
        parse_stations({"station": [{**station, "accept_invalid_certificate": "yes"}]}, P)
    with pytest.raises(ConfigError, match="is for a station heard from its internet address"):
        parse_stations(
            {
                "station": [
                    {
                        "id": "c",
                        "language": "es",
                        "fm_mhz": [99.0],
                        "accept_invalid_certificate": True,
                    }
                ]
            },
            P,
        )
    with pytest.raises(ConfigError, match="unknown keys"):  # never one for every station
        parse_stations({"defaults": {"accept_invalid_certificate": True}, "station": [station]}, P)


def test_a_stations_kind_is_named_as_making_it_decides_it() -> None:
    """``station_kind``: the kind of radio a station made from these settings would be,
    confirmed or not, as making it decides it: its floor, its channel's width, and a remote
    one's stated kind. None for settings that make no station."""
    base = {"id": "s", "language": "de-DE"}
    fm = {"a": SdrDevice("a", "SIM00001", 92_000_000, 20.0)}
    vhf = {"a": SdrDevice("a", "SIM00001", 157_000_000, 20.0)}
    assert station_kind({**base, "mhz": 92.4}, fm, "cept") == "broadcast"
    assert station_kind({**base, "mhz": 92.4, "privacy_floor": "private"}, fm, "cept") == "private"
    narrow = {**base, "mhz": 157.4375, "mode": "nfm", "acknowledge": False}
    assert station_kind(narrow, vhf, "cept") == "utility"
    assert station_kind({**narrow, "channel_khz": 30}, vhf, "cept") == "private"  # wider
    assert station_kind({**narrow, "mode": "wfm"}, vhf, "cept") == "private"
    far = {**base, "remote": "http://n.test:8", "remote_station": "x"}
    assert station_kind(far) == "broadcast"
    assert station_kind({**far, "privacy": "private"}) == "private"
    assert station_kind({**base, "id": "S!", "mhz": 92.4}, fm, "cept") is None
