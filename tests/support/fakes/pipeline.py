# SPDX-License-Identifier: Apache-2.0
"""Stand-ins the app harness feeds its pipeline: a source on the clock, a transcriber that
always hears the same line."""

import time

from tests.test_pipeline import FakeTranscriber, ListSource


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
