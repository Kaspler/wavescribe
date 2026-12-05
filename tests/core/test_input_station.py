# SPDX-License-Identifier: Apache-2.0
"""A station heard through a sound input (kind ``input``), as the stations file and the page
write it: what it names of its input, microphone or cable, its kind of radio, one input for one
station, and how loud what comes in is said."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.support.sound import tone
from wavescribe import sound_input
from wavescribe.config import ConfigError, build_station, parse_stations, source_kind
from wavescribe.settings import station_dict

P = Path("test.toml")


def station(**fields: object) -> dict[str, object]:
    return {"id": "kitchen", "name": "Kitchen radio", "language": "es", **fields}


def test_an_input_station_names_its_device_and_guesses_microphone() -> None:
    cable = build_station(station(input="USB Audio Line In"), "station")
    mic = build_station(station(input={"device": "Desk Microphone"}), "station")
    unsure = build_station(station(input="USB Audio Device"), "station")
    assert cable.input == sound_input.SoundInput("USB Audio Line In", "cable", via_given=False)
    assert (cable.input.keeps_sound, mic.input and mic.input.keeps_sound) == (True, False)
    assert mic.input and mic.input.via == "microphone"
    assert unsure.input and unsure.input.microphone  # neither said nor a line in: stays here
    said = build_station(station(input={"device": "Desk Microphone", "via": "cable"}), "x")
    assert said.input and said.input.via == "cable"  # the person's word over the guess
    assert not said.input.microphone and said.input.keeps_sound  # in the file, by their hand
    assert source_kind(cable) == "input" and cable.privacy == "broadcast"


def test_an_input_station_has_the_kind_of_radio_given_it() -> None:
    amateur = build_station(station(input="Line In", privacy="amateur"), "station")
    assert amateur.privacy == "amateur"
    with pytest.raises(ConfigError) as refused:
        build_station(station(input="Line In", privacy="private"), "station")
    assert refused.value.code == "acknowledge"
    assert refused.value.extra["kind"] == "private"
    confirmed = build_station(
        station(input="Line In", privacy="private", acknowledge=True), "station"
    )
    assert confirmed.privacy == "private"


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"input": ""}, "must name the sound input"),
        ({"input": {"device": "Line In", "via": "radio"}}, "via must be"),
        ({"input": {"device": "Line In", "port": 2}}, "not port"),
        ({"input": "Line In", "stream": "https://radio.example/live"}, "hears only its input"),
        ({"input": "Line In", "fm_mhz": [98.0]}, "hears only its input"),
    ],
)
def test_an_input_station_refuses_what_it_can_t_be(fields: dict, says: str) -> None:
    with pytest.raises(ConfigError, match=says):
        build_station(station(**fields), "station")


def test_one_input_is_heard_by_one_station() -> None:
    raw = {
        "station": [
            station(input="Line In"),
            station(id="porch", name="Porch", input={"device": "Line In", "via": "microphone"}),
        ]
    }
    with pytest.raises(ConfigError) as refused:
        parse_stations(raw, P)
    assert refused.value.code == "input_taken"
    assert "Kitchen radio" in str(refused.value)


def test_an_input_station_is_written_back_as_it_was_given() -> None:
    made = build_station(
        station(input={"device": "USB Audio Device", "key": "AB12:CD", "via": "cable"}), "x"
    )
    again = build_station(station_dict(made), "x")
    assert again.input == made.input and station_dict(made)["input"]["key"] == "AB12:CD"


@pytest.mark.parametrize(
    ("samples", "level"),
    [
        (np.zeros(16_000, np.float32), "silent"),
        (tone(-70), "silent"),
        (tone(-50), "low"),
        (tone(-20), "good"),
        (tone(-0.5) * 1.5, "loud"),
    ],
)
def test_how_loud_an_input_is_comes_in_four_words(samples: np.ndarray, level: str) -> None:
    said, db = sound_input.level_of(samples)
    assert said == level and sound_input.LEVEL_SAYS[said].endswith(".")
    if level != "silent" or samples.any():
        assert db is not None
