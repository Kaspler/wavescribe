# SPDX-License-Identifier: Apache-2.0
"""The alert sounds: the files that come with Wavescribe are what the generator makes."""

from __future__ import annotations

import importlib.util
import struct
import wave
from pathlib import Path

import numpy as np
import pytest

from wavescribe.alerts import sound

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "make_alert_sounds.py"


def _generator():
    spec = importlib.util.spec_from_file_location("make_alert_sounds", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _samples(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as f:
        assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (48000, 2, 1)
        assert f.getcomptype() == "NONE"
        return np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")


def _caf_samples(path: Path) -> np.ndarray:
    """The samples of a CAF file holding 16-bit little-endian linear PCM, mono, 48 kHz."""
    data = path.read_bytes()
    assert data[:4] == b"caff"
    i, desc, samples = 8, None, None
    while i < len(data):
        kind, size = data[i : i + 4], struct.unpack(">q", data[i + 4 : i + 12])[0]
        body = data[i + 12 : i + 12 + size]
        if kind == b"desc":
            desc = struct.unpack(">d4sIIIII", body)
        elif kind == b"data":
            samples = np.frombuffer(body[4:], dtype="<i2")  # after the edit count
        i += 12 + size
    assert desc is not None and samples is not None
    rate, fmt, flags, packet_bytes, frames, channels, bits = desc
    assert (rate, fmt, packet_bytes, frames, channels, bits) == (48000.0, b"lpcm", 2, 1, 1, 16)
    assert flags & 2  # little-endian
    return samples


def test_each_sound_is_what_the_generator_makes_within_one_step(tmp_path: Path) -> None:
    """Sample by sample, not by checksum: another numpy build may round a sample the other way."""
    made = _generator().rendered()
    assert sorted(made) == sorted(sound.NAMES)
    for name, samples in made.items():
        shipped = _samples(sound.wav(name))
        assert len(shipped) == len(samples), name
        diff = np.abs(shipped.astype(np.int32) - samples.astype(np.int32))
        assert int(diff.max()) <= 1, f"{name}: {int(diff.max())} steps apart"


def test_the_generator_writes_files_the_tests_read(tmp_path: Path, monkeypatch) -> None:
    gen = _generator()
    monkeypatch.setattr("sys.argv", ["make_alert_sounds.py", str(tmp_path)])
    gen.main()
    for name in sound.NAMES:
        ours, shipped = _samples(tmp_path / f"{name}.wav"), _samples(sound.wav(name))
        assert int(np.abs(ours.astype(np.int32) - shipped).max()) <= 1


@pytest.mark.parametrize("name", sound.NAMES)
def test_each_sound_starts_and_ends_at_zero_and_never_clips(name: str) -> None:
    samples = _samples(sound.wav(name))
    assert samples[0] == 0 and samples[-1] == 0
    assert int(np.abs(samples.astype(np.int32)).max()) < 32767
    assert 0.5 < len(samples) / 48000 < 2.0  # a short sound, not a tune


@pytest.mark.parametrize("name", sound.NAMES)
def test_the_caf_copy_holds_the_same_samples(name: str) -> None:
    assert np.array_equal(_caf_samples(sound.caf(name)), _samples(sound.wav(name)))


def test_sounds_by_setting_and_severity() -> None:
    assert sound.for_severity("valve", "high") == "valve-high"
    assert sound.for_severity("valve", "critical") == "valve-critical"
    assert sound.for_severity("wood", "critical") == "wood-critical"
    assert sound.for_severity("system", "high") == "system"
    assert sound.for_severity("system", "critical", "Ping") == "Ping"
    for choice in sound.CHOICES:
        assert sound.for_severity(choice, "medium") is None
        assert sound.for_severity(choice, "low") is None
        assert sound.for_severity(choice, None) is None
    assert sound.for_severity("none", "critical") is None
    # A notification event names Wavescribe's sounds or "system", never a system sound's own
    assert [sound.on_the_wire(s) for s in ("wood-high", "Ping", "system", None, "")] == [
        "wood-high",
        "system",
        "system",
        None,
        None,
    ]
    assert sound.wav("Ping") is None and sound.wav("../valve-high") is None
