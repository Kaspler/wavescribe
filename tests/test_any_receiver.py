# SPDX-License-Identifier: Apache-2.0
"""A radio station on whichever receiver hears it (``device = "any"``), or pinned to one, as
the stations file and the page's settings say it."""

from __future__ import annotations

from pathlib import Path

import pytest

from wavescribe.config import ANY_RECEIVER, ConfigError, parse_stations
from wavescribe.settings import effective_config, station_dict

P = Path("stations.toml")
DEVICES = [
    {"id": "a", "serial": "SIM00001", "center_mhz": 92.0, "gain_db": 20},
    {"id": "b", "serial": "SIM00002", "center_mhz": 98.0, "gain_db": 20},
]


def config(*stations: dict, devices: list[dict] = DEVICES):
    raw = {"defaults": {"language": "pt-PT"}, "device": devices, "station": list(stations)}
    return parse_stations(raw, P)


def test_any_receiver_puts_a_station_on_the_one_that_hears_it() -> None:
    cfg = config({"id": "low", "fm_mhz": 92.4, "device": "any"},
                 {"id": "high", "fm_mhz": 98.4, "device": "any"})  # fmt: skip
    low, high = cfg.get("low"), cfg.get("high")
    assert (low.sdr.device.id, high.sdr.device.id) == ("a", "b")
    assert low.receiver == ANY_RECEIVER and low.pinned is None
    assert low.out_of_reach is None and high.out_of_reach is None


def test_a_frequency_and_no_other_source_is_on_any_receiver() -> None:
    cfg = config({"id": "s", "fm_mhz": 98.4}, {"id": "streamed", "fm_mhz": 92.4,
                                                 "stream": "http://x/s"})  # fmt: skip
    assert cfg.get("s").receiver == ANY_RECEIVER and cfg.get("s").sdr.device.id == "b"
    assert cfg.get("streamed").sdr is None  # a stream stays a stream: its fm_mhz just says so
    without = parse_stations({"defaults": {"language": "pt-PT"},
                              "station": [{"id": "s", "fm_mhz": 98.4}]}, P)  # fmt: skip
    assert without.get("s").sdr is None  # no receiver at all: nothing to put it on


def test_a_file_that_loaded_before_receivers_could_be_chosen_still_loads() -> None:
    cfg = config(
        {"id": "pmr", "mhz": 446.00625},  # its class wants a confirmation it lacks
        {"id": "odd", "fm_mhz": 92.4, "mode": "zzz"},
    )  # only a receiver checks modes
    pmr, odd = cfg.get("pmr"), cfg.get("odd")
    assert pmr.disabled and pmr.sdr is not None and pmr.receiver == ANY_RECEIVER
    assert odd.sdr is None and odd.receiver is None and not odd.disabled  # as it loaded
    confirmed = config({"id": "pmr", "mhz": 446.00625, "acknowledge": True}).get("pmr")
    assert not confirmed.disabled and confirmed.receiver == ANY_RECEIVER
    with pytest.raises(ConfigError) as named:  # a receiver named: refused, as it always was
        config({"id": "pmr", "mhz": 446.00625, "device": "a"})
    assert named.value.code == "acknowledge"


def test_a_station_no_receiver_hears_is_kept_and_says_where_one_would() -> None:
    s = config({"id": "far", "fm_mhz": 104.0, "device": "any"}).get("far")
    assert s.sdr is not None and s.sdr.freq_hz == 104_000_000
    assert s.out_of_reach == ("No receiver hears far (104 MHz) where they are tuned now. Centre "
                              "one on 103.7 MHz (Radio → My setup, or center_mhz in the "
                              "stations file).")  # fmt: skip
    # Kept from the Radio page without a name, it is named by its frequency: said once.
    unnamed = config({"id": "f", "name": "101.7 MHz", "fm_mhz": 101.7, "device": "any"})
    assert unnamed.get("f").out_of_reach.startswith("No receiver hears 101.7 MHz where they")


def test_a_named_receiver_pins_the_station_and_another_writes_it_only_when_chosen() -> None:
    cfg = config({"id": "s", "fm_mhz": 98.4, "device": "a"})
    s = cfg.get("s")
    assert s.pinned == "a" and s.sdr.device.id == "a"
    assert s.out_of_reach.startswith("Receiver A doesn't hear s")
    data = {"defaults": {"language": "pt-PT"}}
    moved, _ = effective_config(cfg, data, bound={"s": "b"})
    assert moved.get("s").sdr.device.id == "b" and moved.get("s").out_of_reach is None
    assert moved.get("s").pinned == "a"  # still pinned to A, written by B while A doesn't hear it
    stays, _ = effective_config(cfg, data, bound={"s": "a"})
    assert stays.get("s").sdr.device.id == "a"


def test_the_receiver_writing_it_comes_first_where_two_hear_it() -> None:
    both = [DEVICES[0], {**DEVICES[1], "center_mhz": 92.6}]
    cfg = config({"id": "s", "fm_mhz": 92.4, "device": "any"}, devices=both)
    assert cfg.get("s").sdr.device.id == "a"  # the file's order
    kept, _ = effective_config(cfg, {}, bound={"s": "b"})
    assert kept.get("s").sdr.device.id == "b"


def test_pin_keeps_some_receiver_on_an_any_station() -> None:
    s = config({"id": "s", "fm_mhz": 92.4, "device": "any", "pin": True}).get("s")
    assert s.pin and s.pinned == ANY_RECEIVER
    with pytest.raises(ConfigError, match="'pin' is for device \"any\""):
        config({"id": "s", "fm_mhz": 92.4, "device": "a", "pin": True})
    with pytest.raises(ConfigError, match="'pin' must be true or false"):
        config({"id": "s", "fm_mhz": 92.4, "device": "any", "pin": "a"})
    with pytest.raises(ConfigError, match="needs a receiver"):
        config({"id": "s", "fm_mhz": 92.4, "device": "any"}, devices=[])


@pytest.mark.parametrize(
    "station",
    [
        {"id": "s", "fm_mhz": [92.4], "device": "any"},
        {"id": "s", "fm_mhz": [92.4], "device": "any", "pin": True},
        {"id": "s", "fm_mhz": [92.4], "device": "a"},
        {"id": "s", "fm_mhz": [92.4], "device": "b"},  # pinned to B, out of its reach
        {"id": "s", "mhz": [92.4], "mode": "nfm", "device": "any"},
    ],
)
def test_the_receiver_choice_round_trips(station: dict) -> None:
    cfg = config(station)
    again = config(station_dict(cfg.get("s")))
    assert again.get("s") == cfg.get("s")
    assert station_dict(cfg.get("s"))["device"] == station["device"]


def test_a_page_station_on_any_receiver_lays_over_the_file() -> None:
    cfg = config({"id": "s", "fm_mhz": 92.4, "device": "a"})
    page = {"station": [{"id": "p", "language": "pt-PT", "fm_mhz": [98.4], "device": "any"}],
            "device_overrides": {"a": {"center_mhz": 98.6}, "b": {"center_mhz": 92.2}}}  # fmt: skip
    over, errors = effective_config(cfg, page)
    assert not errors and over.get("p").sdr.device.id == "a"  # the receivers swapped places
    assert over.get("p").sdr.device.center_hz == 98_600_000
