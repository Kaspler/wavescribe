# SPDX-License-Identifier: Apache-2.0
"""Real internet stations play through the real ffmpeg: the first plain http, https and HLS
stream of the world example list, 10 seconds each, as a station gets them. Run before a
release (WAVESCRIBE_NET=1); skipped otherwise, since it needs the network and those stations."""

from __future__ import annotations

import os
import time
import tomllib
from pathlib import Path

import pytest

from tests.helpers import requires_ffmpeg
from wavescribe.sources.stream import StreamSource

WORLD = Path(__file__).resolve().parents[2] / "config" / "stations.world.example.toml"

pytestmark = [
    requires_ffmpeg,
    pytest.mark.skipif(
        os.environ.get("WAVESCRIBE_NET") != "1", reason="needs the network: WAVESCRIBE_NET=1"
    ),
]


def first(kind: str) -> str:
    stations = tomllib.loads(WORLD.read_text())["station"]
    for s in stations:
        url = s.get("stream_hls") if kind == "hls" else s.get("stream")
        if url and url.startswith("http://" if kind == "http" else "https://"):
            return url
    raise AssertionError(f"the world list has no {kind} stream")


@pytest.mark.parametrize("kind", ["http", "https", "hls"])
def test_a_real_stream_plays_for_ten_seconds(kind: str) -> None:
    src = StreamSource(f"net-{kind}", first(kind), max_reconnects=2)
    got, deadline = 0.0, time.monotonic() + 60
    try:
        for chunk in src:
            got += chunk.duration
            if got >= 10.0 or time.monotonic() > deadline:
                break
    finally:
        src.close()
    assert got >= 10.0, f"{kind}: {got:.1f} s of audio; {src.error}"
