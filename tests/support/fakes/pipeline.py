# SPDX-License-Identifier: Apache-2.0
"""Stand-ins the app harness feeds its pipeline: a source on the clock, one slow to let go, a
transcriber that always hears the same line."""

import threading
import time
from collections.abc import Iterator

from tests.pipeline.test_pipeline import FakeTranscriber, ListSource
from tests.pipeline.test_segmenter import silence
from wavescribe.audio import AudioChunk
from wavescribe.config import Station


class NowSource(ListSource):
    """Like ListSource, with real timestamps (feeds catch up on the last hour)."""

    def __iter__(self):
        from wavescribe.audio import SAMPLE_RATE, AudioChunk

        t0, step = time.time(), SAMPLE_RATE // 2
        for i in range(0, len(self._audio), step):
            yield AudioChunk(
                self._audio[i : i + step], t_end=t0 + i / SAMPLE_RATE, discontinuity=i == 0
            )


class SpeakingTranscriber(FakeTranscriber):
    def transcribe(self, samples, language):
        from wavescribe.asr import Transcript

        return Transcript("Corte de água amanhã", language, self.model_id)


# An answer that comes later than this waited for the old source.
PROMPT_S = 2.0
# The most a source lingers when a test forgets to let it go: no test hangs on it.
LINGER_CAP_S = 30.0


class LingeringSource(ListSource):
    """Plays a moment of silence and stays connected; told to close, it lets go only once the
    test says (``let_go``), like a stream whose decoder is slow to exit. ``gone`` is set once it
    has let go."""

    def __init__(self, station: Station, let_go: threading.Event) -> None:
        super().__init__(station.id, silence(0.5))
        self.stream = station.stream
        self.closed = threading.Event()
        self.gone = threading.Event()
        self._let_go = let_go

    def __iter__(self) -> Iterator[AudioChunk]:
        yield from super().__iter__()
        self.closed.wait(LINGER_CAP_S)
        self._let_go.wait(LINGER_CAP_S)
        self.gone.set()

    def close(self) -> None:
        self.closed.set()
