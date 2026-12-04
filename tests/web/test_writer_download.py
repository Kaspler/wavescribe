# SPDX-License-Identifier: Apache-2.0
"""Ask and Summary on a running Wavescribe whose model that writes isn't downloaded: refused
with what to download, then, once it is downloaded through /api/v1 (a stand-in child process:
no network), they answer, with no restart (docs/FEATURES.md, Search, ask and summarise)."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.ask import FakeLlm
from tests.support.pipeline import ENTRY, FakeTranslator
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe import downloads, modelfetch
from wavescribe.registry import ModelRegistry

SAID = "- Corte de água amanhã [1]."  # in the words of the line it cites


class Writer(FakeTranslator):
    """The translator as this run makes it: a model that writes answers, once it is one."""

    def __init__(self) -> None:
        self._llm = FakeLlm({"terms": ["água"]}, answer=SAID)
        self.last_stats = self._llm.last_stats

    def complete(self, messages, **kwargs) -> str:
        return self._llm.complete(messages, **kwargs)


def writer_missing(root: Path) -> ModelRegistry:
    """ "m" for speech; translators "llm" (writes, first) then "mt" (only translates), with only
    "m" and "mt" downloaded."""
    llm = dataclasses.replace(ENTRY, id="llm", capability="translate", backend="mlx-lm")
    mt = dataclasses.replace(ENTRY, id="mt", capability="translate", backend="ctranslate2")
    reg = ModelRegistry(
        [ENTRY, llm, mt],
        {"vad": ["m"], "asr": ["m"], "translate": ["llm", "mt"]},
        models_dir=root / "models",
    )
    for mid in ("m", "mt"):
        (root / "models" / mid).mkdir(parents=True)
        (root / "models" / mid / "x").write_bytes(b"")
    return reg


WRITES = "import sys, pathlib; f = pathlib.Path(sys.argv[1]); f.mkdir(); (f / 'x').write_bytes(b'')"


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(modelfetch, "free_bytes", lambda _path: 10**12)
    folder = tmp_path / "node" / "models" / "llm"
    monkeypatch.setattr(
        downloads, "fetch_command", lambda _m: [sys.executable, "-c", WRITES, str(folder)]
    )
    r = Running(make_app(tmp_path, models=writer_missing, translator=Writer, start=["a"]))
    yield r
    r.close()


def test_ask_and_summary_answer_once_their_model_is_downloaded(node: Running) -> None:
    who = token(node, "admin")
    wait_for(lambda: node.app.store.count().get("a"), what="station a wrote nothing down")
    # Over a while, from what was kept: the stand-in station plays once and stops.
    ask, summary = {"question": "água?"}, {"kind": "digest", "minutes": 10}
    for path, body, needs in (
        ("/ask", ask, "asking needs"),
        ("/digest", summary, "summaries need"),
    ):
        status, out, _ = call(node, "POST", path, who, body)
        assert (status, out["code"]) == (409, "no_llm"), out
        assert out["error"].startswith(f"{needs} the translation model")
        assert "download it under Settings → Languages" in out["error"]
    status, job, _ = call(node, "POST", "/models/llm/fetch", who, {})
    assert status == 200, job

    def answered() -> dict | None:
        """The answer, None while it is still refused for want of the model (a refusal costs
        none of the token's questions)."""
        status, out, _ = call(node, "POST", "/ask", who, ask)
        assert status == 200 or (status, out["code"]) == (409, "no_llm"), out
        return out if status == 200 else None

    answer = wait_for(answered, what="still refused once the model was downloaded")
    assert answer["answer"] == SAID
    assert [(c["n"], c["text"]) for c in answer["sources"]] == [(1, "Corte de água amanhã")]
    status, made, _ = call(node, "POST", "/digest", who, summary)
    assert status == 200, made
    assert made["outcome"] == "points", made
    assert [(p["text"], p["stations"]) for p in made["points"]] == [
        ("Corte de água amanhã.", ["a"])
    ]
