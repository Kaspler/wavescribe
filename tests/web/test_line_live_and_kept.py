# SPDX-License-Identifier: Apache-2.0
"""One line, read every way it leaves: live, as it is heard, and kept, as the store gives it
back, read the same. And what handles a line takes it in order: it is kept (and so has its
id), then judged by the rules (and so carries the rules it matched), then shown and sent;
under serve and under listen alike."""

import http.server
import json
import threading
from pathlib import Path

from tests.support import v1
from tests.support.app import Running, make_app
from tests.support.feed import FeedStream
from tests.support.http_server import LocalHTTPServer
from tests.support.wait import wait_for

# Where a line was heard, given by the API's list of lines and not by its live events.
PLACE = ("freq_hz", "label", "band", "channel", "caught")
# What only the list gives: where a line was heard, and its hits and kept sound.
LIST_ONLY = (*PLACE, "hits", "audio")


def text(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False)


class Receiver:
    """A program on this machine that takes webhooks: every utterance event posted to it."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        events = self.events

        class Take(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                taken = body["events"] if body.get("type") == "batch" else [body]
                events.extend(e for e in taken if e.get("type") == "utterance")
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_args: object) -> None:
                pass

        self.server = LocalHTTPServer(("127.0.0.1", 0), Take)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def output(self) -> dict:
        """An output that sends every line here, as config/ui.toml holds it."""
        host, port = self.server.server_address[:2]
        return {"id": "here", "url": f"http://{host}:{port}/in", "events": ["utterance"]}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_line_reads_the_same_live_and_kept_and_is_sent_as_the_feed_gives_it(
    tmp_path: Path,
) -> None:
    receiver = Receiver()
    node = Running(make_app(tmp_path, start=[], page={"output": [receiver.output]}))
    reader, control = v1.token(node, "read"), v1.token(node, "control")
    feed = FeedStream(node.server)
    api = FeedStream(
        node.server, {"Authorization": f"Bearer {reader}"}, "/api/v1/events?events=utterance"
    )
    try:
        assert (feed.status, api.status) == (200, 200)
        assert v1.call(node, "POST", "/stations/a/start", control, {})[0] == 200
        _, live = feed.next()
        _, live_api = api.next()
        seg = live["id"]
        # Kept before it was shown: the store gave it its id. Judged before it was shown: it
        # carries the rule it matched.
        assert type(seg) is int and live["rules"] == ["water"]
        assert live["translations"] == {"en": "en:Corte de água amanhã"}

        status, kept = node.call("GET", f"/feed/v1/utterances?since_id={seg - 1}")
        assert status == 200
        [kept] = [e for e in kept if e["id"] == seg]
        assert text(kept) == text(live)

        status, body, _ = v1.call(node, "GET", f"/utterances?since_id={seg - 1}", reader)
        assert status == 200
        [kept_api] = [e for e in body["utterances"] if e["id"] == seg]
        # The live event says the line may be untrusted on its own, the list once for all; the
        # list says where it was heard, the rules it matched and whether its sound is kept; the
        # live event doesn't.
        assert live_api.pop("untrusted") is True
        assert sorted(k for k in kept_api if k not in live_api) == sorted(LIST_ONLY)
        assert text({k: v for k, v in kept_api.items() if k not in LIST_ONLY}) == text(live_api)
        assert text(live_api) == text(live)

        # Kept before it was judged: its alert points at it.
        status, body, _ = v1.call(node, "GET", "/alerts", reader)
        assert status == 200
        [alert] = [a for a in body["alerts"] if a["rule"] == "water"]
        assert alert["segment_id"] == seg

        # Sent as the feed gives it, once it is final.
        wait_for(lambda: any(e["id"] == seg for e in receiver.events))
        [sent] = [e for e in receiver.events if e["id"] == seg]
        assert text(sent) == text(live)
    finally:
        feed.close()
        api.close()
        node.close()
        receiver.close()


def test_a_line_from_another_machine_keeps_the_length_it_was_sent_with(tmp_path: Path) -> None:
    """A pushed line comes without its sound: it lasts as long as its sender says, live and
    kept."""
    import time

    node = Running(make_app(tmp_path, start=[]))
    push = {"Authorization": f"Bearer {v1.token(node, 'push')}"}
    feed = FeedStream(node.server)
    try:
        said = "Ponte fechada ao trânsito"
        line = {
            "type": "utterance",
            "node": {"name": "far"},
            "station": {"id": "x", "privacy": "broadcast"},
            "id": 7,
            "t_start": time.time() - 30,
            "duration": 4.5,
            "language": "pt-PT",
            "text": said,
            "translations": {"en": "The bridge is closed to traffic"},
        }
        assert node.call("POST", "/feed/v1/ingest", line, push) == (
            200,
            {"accepted": 1, "rejected": 0},
        )
        _, live = feed.next()
        status, kept = node.call("GET", "/feed/v1/utterances")
        assert status == 200
        [kept] = [e for e in kept if e["text"] == said]
        assert (live["text"], live["duration"], kept["duration"]) == (said, 4.5, 4.5)
    finally:
        feed.close()
        node.close()


STATIONS = (
    '[defaults]\nlanguage = "pt-PT"\ntranslate_to = ["en"]\n'
    '[[station]]\nid = "a"\nname = "Rádio A"\nstream = "http://example.test/a"\n'
)


def test_listen_keeps_then_judges_a_line_and_sends_it_nowhere(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """listen keeps a line before its rules read it, as serve does; and it sends lines to no
    output, even where one is set up for serve."""
    import shutil

    import numpy as np

    from tests.support.alerts import pack
    from tests.support.app import ALERTS
    from tests.support.audio import EnergyVad, silence, tone
    from tests.support.fakes.pipeline import NowSource, SpeakingTranscriber
    from tests.support.pipeline import ENTRY, FakeTranslator
    from wavescribe import pipeline
    from wavescribe.cli import main

    receiver = Receiver()
    h = tmp_path / "h"
    (h / "config").mkdir(parents=True)
    (h / "config" / "stations.toml").write_text(STATIONS)
    (h / "config" / "alerts.toml").write_text(ALERTS)
    pack(h / "config")
    out = receiver.output
    (h / "config" / "ui.toml").write_text(
        f'[[output]]\nid = "{out["id"]}"\nurl = "{out["url"]}"\nevents = ["utterance"]\n'
    )
    audio = np.concatenate([silence(0.5), tone(2), silence(1)])
    plan = pipeline.Plan(vad=(ENTRY, Path()), asr={"a": (ENTRY, Path())}, mt=(ENTRY, Path()))
    final = threading.Event()

    class Heard(pipeline.Pipeline):
        """listen's pipeline with the stand-in models, run until its first line is final."""

        def __init__(self, stations, plan, on_result, **kwargs) -> None:
            def finished(result) -> None:
                on_result(result)
                final.set()

            kwargs.update(
                source_factory=lambda st: NowSource(st.id, audio),
                vad_factory=lambda _p: EnergyVad(),
                transcriber_factory=lambda _e, _p: SpeakingTranscriber(),
                translator_factory=lambda _e, _p: FakeTranslator(),
            )
            super().__init__(stations, plan, finished, **kwargs)

        def run(self, duration=None) -> None:
            runs = threading.Thread(target=super().run, daemon=True)
            runs.start()
            assert final.wait(30), "no line was final"
            self.stop()
            runs.join(30)

    which = shutil.which
    monkeypatch.setattr(
        shutil, "which", lambda tool, *a, **k: tool if tool == "ffmpeg" else which(tool, *a, **k)
    )
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr(pipeline, "plan_models", lambda *_a, **_k: plan)
    monkeypatch.setattr(pipeline, "Pipeline", Heard)
    try:
        assert main(["--home", str(h), "listen", "a", "--audio-days", "never"]) == 0
        capsys.readouterr()
        assert main(["--home", str(h), "recent", "--json"]) == 0
        [line] = [json.loads(x) for x in capsys.readouterr().out.splitlines()][:1]
        assert main(["--home", str(h), "alerts", "--json"]) == 0
        alerts = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
        # Kept before it was judged: its alert points at it, and it carries the rule.
        assert type(line["id"]) is int and line["rules"] == ["water"]
        assert [a["segment_id"] for a in alerts if a["rule"] == "water"] == [line["id"]]
        assert line["translations"] == {"en": "en:Corte de água amanhã"}
        assert receiver.events == []
    finally:
        receiver.close()
