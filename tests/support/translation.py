# SPDX-License-Identifier: Apache-2.0
"""Translation held up, for the tests: a translator slower than speech, a source held open,
pipelines started and kept to be stopped, and the log lines of one name."""

import threading

from tests.support.audio import silence
from tests.support.pipeline import HeldSource, run_in_background
from tests.support.wait import wait_for

# What a test started, stopped after it even when it fails, so that its threads never go on
# logging into the next test: the pipelines, and the translators they may be waiting on.
_started: list = []
_translators: list = []


class SlowTranslator:
    """Slower than speech: every line waits until ``release()``; after that they go as fast as
    they come. It notes what it was given and what it finished."""

    model_id = "slow-mt"

    def __init__(self) -> None:
        self.go = threading.Event()
        self.started: list[str] = []
        self.done: list[str] = []
        _translators.append(self)

    def translate(self, text: str, source: str, target: str) -> str:
        self.started.append(text)
        self.go.wait(10)
        self.done.append(text)
        return f"{target}:{text}"

    def release(self) -> None:
        self.go.set()


def held(st):
    return HeldSource(st.id, silence(0.5))


def started(pipeline, *stations):
    _started.append(pipeline)
    run_in_background(pipeline)
    assert wait_for(
        lambda: pipeline.ready and set(pipeline.status()["stations"]) == {s.id for s in stations}
    )
    return pipeline


def logged(caplog, name: str) -> list[dict]:
    return [r.fields for r in caplog.records if r.getMessage() == name]
