# SPDX-License-Identifier: Apache-2.0
"""MLX's cache: limited once before the first model loads, and cleared after every load; and
MLX's own counters for Health. MLX itself is faked, so this runs anywhere."""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.support.audio import EnergyVad, silence, tone
from tests.support.pipeline import PLAN, FakeTranscriber, FakeTranslator, ListSource, station
from wavescribe import mlxmem, platform
from wavescribe.pipeline import Pipeline
from wavescribe.system import process_memory

GB = 1024**3


class FakeCore(types.ModuleType):
    """The parts of ``mlx.core`` that Wavescribe touches, counting the calls."""

    float32 = "float32"

    def __init__(self, *, old_spelling: bool = False) -> None:
        super().__init__("mlx.core")
        self.limits: list[int] = []
        self.cleared = 0
        place = types.SimpleNamespace() if old_spelling else self
        place.set_cache_limit = self._set_cache_limit
        place.clear_cache = self._clear_cache
        place.get_active_memory = lambda: int(4.94 * GB)
        place.get_cache_memory = lambda: int(0.76 * GB)
        place.get_peak_memory = lambda: int(9.97 * GB)
        if old_spelling:  # MLX before the memory functions moved up from mx.metal
            self.metal = place

    def _set_cache_limit(self, limit: int) -> int:
        self.limits.append(limit)
        return 60 * GB

    def _clear_cache(self) -> None:
        self.cleared += 1

    @staticmethod
    def array(samples, dtype=None):
        return samples


@pytest.fixture
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """A process that hasn't set the limit yet, with no limit asked for in the environment."""
    mlxmem.forget_limit()
    monkeypatch.delenv(mlxmem.CACHE_ENV, raising=False)


def install(monkeypatch: pytest.MonkeyPatch, core: FakeCore) -> FakeCore:
    package = types.ModuleType("mlx")
    package.core = core  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mlx", package)
    monkeypatch.setitem(sys.modules, "mlx.core", core)
    return core


def test_the_limit_is_set_once_at_1_gb(fresh, monkeypatch: pytest.MonkeyPatch) -> None:
    core = install(monkeypatch, FakeCore())
    mlxmem.limit_cache()
    mlxmem.limit_cache()  # the second model to load
    assert core.limits == [1 * GB]


@pytest.mark.parametrize(
    ("value", "limits"),
    [
        ("2.5", [int(2.5 * GB)]),
        ("0", [0]),
        (" 0.5 ", [GB // 2]),
        ("default", []),
        ("DEFAULT", []),
        ("lots", [GB]),
        ("-1", [GB]),
        ("nan", [GB]),
        ("", [GB]),
    ],
)
def test_the_environment_sets_the_limit_or_keeps_mlx_s_own(
    fresh, monkeypatch: pytest.MonkeyPatch, value: str, limits: list[int]
) -> None:
    core = install(monkeypatch, FakeCore())
    monkeypatch.setenv(mlxmem.CACHE_ENV, value)
    mlxmem.limit_cache()
    assert core.limits == limits


def test_an_older_mlx_has_them_under_metal(fresh, monkeypatch: pytest.MonkeyPatch) -> None:
    core = install(monkeypatch, FakeCore(old_spelling=True))
    mlxmem.limit_cache()
    mlxmem.clear_cache()
    assert core.limits == [GB] and core.cleared == 1


def test_without_mlx_nothing_happens(fresh, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "mlx.core", None)  # an import of it fails
    mlxmem.limit_cache()
    mlxmem.clear_cache()


def test_clearing_never_imports_mlx(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "mlx.core", raising=False)
    mlxmem.clear_cache()
    assert "mlx.core" not in sys.modules


def test_each_backend_sets_the_limit_before_it_loads(
    fresh, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = install(monkeypatch, FakeCore())
    seen: list[str] = []

    def loader(name: str, made: object):
        def load(*_args, **_kwargs):
            seen.append(f"{name} after {len(core.limits)} limit")
            return made

        return load

    class Model:
        preprocessor_config = None

        def generate(self, *_args, **_kwargs):
            return SimpleNamespace(text=" x ")

    class Parakeet(Model):
        def generate(self, *_args, **_kwargs):
            return [SimpleNamespace(text=" x ")]

    Model.__module__ = "mlx_audio.stt.models.whisper.whisper"
    fakes = {
        "parakeet_mlx": {"from_pretrained": loader("parakeet", Parakeet())},
        "parakeet_mlx.audio": {"get_logmel": lambda samples, _config: samples},
        "mlx_audio.stt.utils": {"load_model": loader("mlx-audio", Model())},
        "mlx_lm": {"load": loader("mlx-lm", (Model(), None))},
    }
    for name, attrs in fakes.items():
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(**attrs))

    from wavescribe.asr.mlx_audio import MlxAudioTranscriber
    from wavescribe.asr.parakeet import ParakeetMlx
    from wavescribe.translate.llm import LlmTranslator

    ParakeetMlx("p", Path("p"))
    mlxmem.forget_limit()  # each as if it were the first to load
    MlxAudioTranscriber("w", Path("w")).transcribe(np.zeros(4, dtype=np.float32), "pt")
    mlxmem.forget_limit()
    LlmTranslator("l", Path("l"))
    assert seen == ["parakeet after 1 limit", "mlx-audio after 2 limit", "mlx-lm after 3 limit"]


def heard(transcriber, translator) -> Pipeline:
    """A pipeline whose one station hears two lines to translate, its models made by these."""
    audio = np.concatenate([tone(2), silence(1), tone(2), silence(1)])
    return Pipeline(
        [station("a")],
        PLAN,
        lambda _r: None,
        source_factory=lambda s: ListSource(s.id, audio),
        vad_factory=lambda _p: EnergyVad(),
        transcriber_factory=transcriber,
        translator_factory=translator,
    )


def test_a_model_load_clears_the_cache_before_and_after(monkeypatch: pytest.MonkeyPatch) -> None:
    core = install(monkeypatch, FakeCore())
    at_load: list[int] = []  # how often it was cleared when each model began loading

    def made(model):
        def factory(_e, _p):
            at_load.append(core.cleared)
            return model

        return factory

    heard(made(FakeTranscriber()), made(FakeTranslator())).run(duration=30)
    # Cleared before and after each: the speech model, loaded once for both lines, then the
    # translator arriving on a warm speech path.
    assert (at_load, core.cleared) == ([1, 3], 4)


# How often the cache was cleared when the failing model began loading: once for the speech model,
# just before it; three times for the translator, the speech model's two and then its own.
@pytest.mark.parametrize(("failing", "before"), [("speech", 1), ("translation", 3)])
def test_a_failed_load_was_cleared_only_before_it(
    monkeypatch: pytest.MonkeyPatch, failing: str, before: int
) -> None:
    core = install(monkeypatch, FakeCore())
    tried: list[int] = []  # how often it was cleared when the failing model began loading

    def fails(_e, _p):
        tried.append(core.cleared)
        raise RuntimeError("no such model")

    if failing == "speech":
        heard(fails, lambda _e, _p: FakeTranslator()).run(duration=30)
    else:
        heard(lambda _e, _p: FakeTranscriber(), fails).run(duration=30)
    assert tried[0] == before and core.cleared == tried[-1]  # before it tried, not after it failed


@pytest.mark.parametrize("old_spelling", [False, True])
def test_mlx_s_own_counters_in_gb(monkeypatch: pytest.MonkeyPatch, old_spelling: bool) -> None:
    install(monkeypatch, FakeCore(old_spelling=old_spelling))
    assert mlxmem.counters() == {"active": 4.9, "cache": 0.8, "peak": 10.0}


def test_no_counters_while_mlx_is_not_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "mlx.core", raising=False)
    assert mlxmem.counters() is None
    assert "mlx.core" not in sys.modules


def test_a_counter_that_fails_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    core = install(monkeypatch, FakeCore())
    core.get_cache_memory = lambda: 1 / 0
    assert mlxmem.counters() == {"active": 4.9, "cache": None, "peak": 10.0}


@pytest.fixture
def mac_16(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Mac whose machine() is 16 GB: a budget of 10 GB for Wavescribe."""
    from wavescribe.catalog import models as catalog

    monkeypatch.setattr(platform, "IS_MAC", True)
    monkeypatch.setattr(
        catalog, "machine", lambda: catalog.Machine("Apple M1", 16.0, 8, 4, 4, None, 68)
    )


def test_health_s_memory_from_the_snapshot_and_mlx(mac_16, monkeypatch) -> None:
    install(monkeypatch, FakeCore())
    mac = {"footprint_mb": 6860.0, "peak_footprint_mb": 11_264.0, "peak_rss_mb": 410.0}
    assert process_memory(mac) == {
        "footprint_gb": 6.7,
        "peak_footprint_gb": 11.0,
        "mlx_active_gb": 4.9,
        "mlx_cache_gb": 0.8,
        "mlx_peak_gb": 10.0,
        "budget_gb": 10.0,
        "over_budget": False,
    }
    monkeypatch.setattr(platform, "IS_MAC", False)
    monkeypatch.delitem(sys.modules, "mlx.core")
    elsewhere = {"footprint_mb": None, "peak_footprint_mb": None, "peak_rss_mb": 1229.0}
    assert process_memory(elsewhere) == {
        "footprint_gb": None,
        "peak_footprint_gb": 1.2,
        "mlx_active_gb": None,
        "mlx_cache_gb": None,
        "mlx_peak_gb": None,
        "budget_gb": 10.0,
        "over_budget": None,
    }
    assert process_memory({})["peak_footprint_gb"] is None  # the snapshot failed


def test_over_the_budget_is_said_by_the_server(mac_16, monkeypatch) -> None:
    install(monkeypatch, FakeCore())
    assert process_memory({"footprint_mb": 11_468.8})["over_budget"] is True  # 11.2 > 10
    assert process_memory({"footprint_mb": 10_240.0})["over_budget"] is False  # at it: within


def test_with_a_graphics_card_the_footprint_is_held_to_the_computer_s_share(
    mac_16, monkeypatch
) -> None:
    """The footprint leaves a graphics card's memory out, so it is compared with what Wavescribe
    may use of the computer's 16 GB (10), not with that and the card's 12 GB together."""
    from wavescribe.catalog import models as catalog

    install(monkeypatch, FakeCore())
    card = catalog.Machine("a desktop", 16.0, None, 8, None, None, None, None, gpu_memory_gb=12.0)
    monkeypatch.setattr(catalog, "machine", lambda: card)
    memory = process_memory({"footprint_mb": 11_468.8})
    assert (memory["budget_gb"], memory["over_budget"]) == (10.0, True)


def test_on_a_mac_the_budget_waits_for_mlx(mac_16, monkeypatch) -> None:
    monkeypatch.delitem(sys.modules, "mlx.core", raising=False)
    memory = process_memory({"footprint_mb": 11_468.8})
    assert (memory["budget_gb"], memory["over_budget"]) == (None, None)
    assert "mlx.core" not in sys.modules  # the machine is read through MLX: not to report
