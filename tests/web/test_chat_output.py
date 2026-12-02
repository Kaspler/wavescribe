# SPDX-License-Identifier: Apache-2.0
"""The chat format: an output's text as a JSON message that chat services' webhooks take."""

from __future__ import annotations

import json

import pytest

from tests.alerts.test_outputs import ALERT, UTTERANCE, Endpoint, Recorder, outputs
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
    from tests.alerts.test_outputs import NODE, STATIONS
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
