# SPDX-License-Identifier: Apache-2.0
"""The chat format: an output's text as a JSON message that chat services' webhooks take."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from tests.support.app import Running, make_app
from tests.support.elsewhere import no_outside as no_outside  # a fixture
from tests.support.outputs import ALERT, UTTERANCE, Endpoint, Recorder, outputs
from tests.support.v1 import call, token
from tests.support.wait import wait_for
from wavescribe.events import as_text
from wavescribe.outputs import OutputConfig, OutputError, sign, urllib_transport


def test_an_alert_goes_to_a_chat_webhook_as_json_with_the_text_twice() -> None:
    hook = Endpoint()
    outs = outputs(
        [{"id": "chat", "url": f"{hook.url}/hooks/abc", "format": "chat", "languages": ["en"]}],
        urllib_transport,
    )
    plain = outputs(
        [{"id": "text", "url": f"{hook.url}/plain", "format": "text", "languages": ["en"]}],
        urllib_transport,
    )
    try:
        outs.on_alert(ALERT, "high", "Corte de água", {"en": "Water cut"})
        plain.on_alert(ALERT, "high", "Corte de água", {"en": "Water cut"})
        wait_for(lambda: len(hook.got) == 2)
        got = {path: (headers, body) for _, path, headers, body in hook.got}
        headers, body = got["/hooks/abc"]
        assert headers["Content-Type"] == "application/json"
        message = json.loads(body)
        assert set(message) == {"text", "content"}  # nothing a service might refuse
        assert message["text"] == message["content"]
        # The same words as the text format sends
        assert message["text"] == got["/plain"][1].decode()
        assert message["text"] == "[HIGH] water · a\nWater cut\n(Corte de água)"
        assert got["/plain"][0]["Content-Type"] == "text/plain; charset=utf-8"
    finally:
        outs.close()
        plain.close()
        hook.close()


def test_words_heard_on_the_radio_never_ping_anyone_on_discord() -> None:
    from wavescribe.outputs import chat_message

    for url in (
        "https://discord.com/api/webhooks/1/x",
        "https://ptb.discord.com/api/webhooks/1/x",
        "https://discordapp.com/api/webhooks/1/x",
    ):
        message = chat_message(url, "@everyone listen")
        assert message["allowed_mentions"] == {"parse": []} and message["content"].startswith("@")
    # Elsewhere nothing is added that a service might refuse.
    for url in ("https://hooks.slack.com/services/T/B/X", "https://notdiscord.com/hook"):
        assert set(chat_message(url, "@everyone")) == {"text", "content"}


def test_a_batch_of_utterances_is_one_chat_message() -> None:
    rec = Recorder()
    outs = outputs(
        [
            {
                "id": "chat",
                "url": "http://h/chat",
                "format": "chat",
                "events": ["utterance"],
                "batch_s": 0.2,
            }
        ],
        rec,
    )
    try:
        second = {**UTTERANCE, "id": 8, "text": "Sem água", "t_start": UTTERANCE["t_start"] + 5}
        outs.on_utterance(UTTERANCE)
        outs.on_utterance(second)
        wait_for(lambda: rec.requests)
        [(_, body, headers)] = rec.requests
        message = json.loads(body)
        lines = message["text"].split("\n")
        assert lines[0].startswith("a 2025-11-26T14:03:12Z: Corte de água")
        assert any("Sem água" in line for line in lines)
        assert message["content"] == message["text"]
        assert headers["Content-Type"] == "application/json"
        assert headers["X-Wavescribe-Event"] == "batch"
    finally:
        outs.close()


def test_a_chat_message_is_signed_and_carries_the_delivery_id_in_a_header() -> None:
    rec = Recorder()
    outs = outputs(
        [{"id": "chat", "url": "http://h/chat", "format": "chat", "secret": "s3cret"}], rec
    )
    try:
        outs.on_alert(ALERT, "high", "Corte de água", {})
        wait_for(lambda: rec.requests)
        _, body, headers = rec.requests[0]
        ts = headers["X-Wavescribe-Timestamp"]
        assert headers["X-Wavescribe-Signature"] == sign("s3cret", ts, body)
        assert len(headers["X-Wavescribe-Delivery"]) == 32
        assert "delivery_id" not in json.loads(body)  # the message is only the words
    finally:
        outs.close()


def test_the_test_button_sends_a_chat_message_too() -> None:
    rec = Recorder()
    outs = outputs([{"id": "chat", "url": "http://h/chat", "format": "chat"}], rec)
    try:
        assert outs.test(outs.configs()[0])["ok"]
        message = json.loads(rec.requests[0][1])
        assert message["text"] == message["content"]
        assert "This is a test alert from Wavescribe." in message["text"]
    finally:
        outs.close()


def test_chat_is_a_webhook_format_only() -> None:
    assert OutputConfig.from_dict({"id": "c", "url": "https://x/h", "format": "chat"}).format == (
        "chat"
    )
    with pytest.raises(OutputError, match="an ntfy message is one line"):
        OutputConfig.from_dict(
            {"id": "n", "kind": "ntfy", "url": "https://ntfy.example.org/t", "format": "chat"}
        )
    with pytest.raises(OutputError, match="format is one of json, cap, text, line, chat"):
        OutputConfig.from_dict({"id": "c", "url": "https://x/h", "format": "slack"})


def test_the_chat_text_is_the_text_formats_for_every_event() -> None:
    from tests.support.outputs import NODE, STATIONS
    from wavescribe.events import alert_event

    ev = alert_event({**ALERT, "change": "escalated", "checked": False}, STATIONS, NODE)
    rec = Recorder()
    outs = outputs([{"id": "chat", "url": "http://h/chat", "format": "chat"}], rec)
    try:
        body, ctype = outs.body(outs.configs()[0], [ev])
        assert ctype == "application/json"
        assert (
            json.loads(body)["text"]
            == as_text(ev)
            == ("[HIGH, not checked] water · a (more serious now)\nCorte de água")
        )
    finally:
        outs.close()


@pytest.mark.parametrize(
    "url",
    [
        "https://chat.googleapis.com/v1/spaces/AAAA/messages?key=k&token=t",
        "https://CHAT.GoogleAPIs.com./v1/spaces/B/messages",
    ],
)
def test_google_chat_gets_the_text_alone(url: str) -> None:
    """Google Chat refuses a field it doesn't know: content would fail every message."""
    rec = Recorder()
    outs = outputs([{"id": "gchat", "url": url, "format": "chat"}], rec)
    try:
        outs.on_alert(ALERT, "high", "Corte de água", {})
        wait_for(lambda: rec.requests)
        _, body, headers = rec.requests[0]
        assert json.loads(body) == {"text": "[HIGH] water · a\nCorte de água"}
        assert headers["Content-Type"] == "application/json"
    finally:
        outs.close()


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.slack.com/services/T0/B0/XXXX",
        "https://discord.com/api/webhooks/1/XXXX",
        "https://mattermost.example.org/hooks/xxxx",
        "https://rocketchat.example.org/hooks/a/b",
        "https://chat.googleapis.com.example.org/v1/spaces/A/messages",  # not Google's
    ],
)
def test_every_other_chat_webhook_gets_text_and_content(url: str) -> None:
    rec = Recorder()
    outs = outputs([{"id": "chat", "url": url, "format": "chat"}], rec)
    try:
        outs.on_alert(ALERT, "high", "Corte de água", {})
        wait_for(lambda: rec.requests)
        text = "[HIGH] water · a\nCorte de água"
        message = json.loads(rec.requests[0][1])
        if "discord.com" in url:  # and nothing the words say pings anyone there
            assert message.pop("allowed_mentions") == {"parse": []}
        assert message == {"text": text, "content": text}
    finally:
        outs.close()


# A webhook's address at each chat service, as it gives them (Mattermost and Rocket.Chat are
# run by whoever uses them, at their own address).
SERVICES = {
    "slack": "https://hooks.slack.com/services/T000/B000/abc",
    "discord": "https://discord.com/api/webhooks/1/abc",
    "mattermost": "https://chat.example.org/hooks/abc",
    "rocketchat": "https://rocket.example.org/hooks/abc/def",
    "google": "https://chat.googleapis.com/v1/spaces/S/messages?key=k&token=t",
}


def here(url: str) -> str:
    """Where the stand-in receiver gets a push meant for ``url``."""
    u = urllib.parse.urlsplit(url)
    return f"/{u.hostname}{u.path}"


class Here:
    """The outputs' way out, sending each push over HTTP to the stand-in receiver instead of the
    service, with the service's host first in the path."""

    def __init__(self, hook: Endpoint) -> None:
        self.hook = hook

    def __call__(self, url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
        return urllib_transport(self.hook.url + here(url), body, headers, timeout)


def test_a_running_wavescribe_sends_its_alert_to_each_chat_service_as_it_takes_it(
    tmp_path: Path, no_outside: list[Any]
) -> None:
    hook = Endpoint()
    node = Running(make_app(tmp_path, transport=Here(hook)))
    try:
        admin = token(node, "admin")
        for name, url in SERVICES.items():
            out = {"name": name, "url": url, "format": "chat"}
            status, saved, _ = call(node, "POST", "/outputs", admin, out)
            assert status == 200, saved
        assert call(node, "POST", "/stations/a/start", token(node, "control"))[0] == 200
        wait_for(lambda: len(hook.got) >= len(SERVICES))
        where = {here(url): name for name, url in SERVICES.items()}
        got = {where[path]: json.loads(body) for _, path, _, body in hook.got}
        assert got.keys() == SERVICES.keys()
        text = got["slack"]["text"]
        assert text.startswith("[HIGH] water · ") and "Corte de água amanhã" in text
        assert got["google"] == {"text": text}  # Google Chat refuses a field it doesn't know
        assert got["discord"] == {"text": text, "content": text, "allowed_mentions": {"parse": []}}
        for name in ("slack", "mattermost", "rocketchat"):
            assert got[name] == {"text": text, "content": text}, name
        assert all(h["Content-Type"] == "application/json" for _, _, h, _ in hook.got)
        assert no_outside == []  # every push went to the stand-in, none to a service
    finally:
        node.close()
        hook.close()
