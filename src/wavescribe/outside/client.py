# SPDX-License-Identifier: Apache-2.0
"""One client for the common chat request format that model programs and online services share
(``POST <base>/chat/completions``, ``GET <base>/models``), with the differences of each known
program from ``programs.toml``.

It never follows a redirect (``httpclient``), checks an https certificate against the system's
trust store, never goes through a proxy for plain http or this Mac (https may go through the
system's), reads a bounded answer in bounded pieces, and gives up on an answer that takes longer
than ``Limits.answer_s`` in all. A key goes only in the Authorization header, and never over
plain http to another computer. An error never repeats the key, nor a piece of it. Whatever
comes back is untrusted text: only the answer's content is read (a reasoning field never is,
and a leading ``<think>`` block is dropped), and the callers' own checks still judge it.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from wavescribe import httpclient, jsonsafe
from wavescribe.outside.source import is_loopback

log = logging.getLogger(__name__)

MAX_ANSWER_BYTES = 1_000_000
MAX_LINE_BYTES = 256_000  # one line of a streamed answer
READ_BYTES = 65_536  # one piece read
MAX_MODELS = 500


class OutsideError(Exception):
    """The source didn't give an answer; the text says why in plain words (never the key)."""


class Unreachable(OutsideError):
    """It can't be reached, timed out, or failed on its side (5xx, or busy after the retries)."""


class Refused(OutsideError):
    """It answered, but with a refusal (a wrong key, an unknown model) or an answer that can't
    be read."""


@dataclass(frozen=True)
class Program:
    id: str
    name: str
    ports: tuple[int, ...] = ()
    version: str | None = None
    transcribes: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
    context: str | None = None
    remote_list: str | None = None  # its own model list, which marks a model it runs elsewhere


GENERIC = Program("generic", "A model program")


@dataclass(frozen=True)
class Limits:
    whole_s: float = 120.0  # no byte, for an answer not streamed
    idle_s: float = 30.0  # no byte while streaming
    answer_s: float = 600.0  # one answer in all, however it trickles in
    look_s: float = 1.0  # a probe of this Mac's ports
    retries: int = 2  # after an Unreachable that may pass (busy, 5xx, a dropped connection)
    max_bytes: int = MAX_ANSWER_BYTES
    max_line: int = MAX_LINE_BYTES


class Client:
    def __init__(
        self,
        base: str,
        *,
        key: str | None = None,
        program: Program = GENERIC,
        limits: Limits | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base = base.rstrip("/")
        self.program = program
        self.limits = limits or Limits()
        self._sleep = sleep
        parts = urllib.parse.urlsplit(self.base)  # the scheme lower-cased, as urllib uses it
        host = parts.hostname or ""
        plain = parts.scheme == "http"
        # Plain http carries the key in clear: only to this Mac.
        self._key = key if not plain or is_loopback(host) else None
        handlers: list[Any] = []
        if plain or is_loopback(host):
            handlers.append(urllib.request.ProxyHandler({}))  # never through a proxy
        if parts.scheme == "https":
            handlers.append(urllib.request.HTTPSHandler(context=httpclient.trust_store()))
        self._opener = httpclient.opener(*handlers)
        self.host = host

    # -- requests ------------------------------------------------------------------------------

    def models(self, timeout: float | None = None) -> list[str]:
        """The models it offers, as it names them (its own list, nothing else)."""
        data = self._json("GET", "/models", None, timeout or self.limits.whole_s)
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise Refused(f"{self.host} answered /models with something that isn't a model list")
        ids = [
            str(m.get("id"))[:200]
            for m in items[:MAX_MODELS]
            if isinstance(m, dict) and isinstance(m.get("id"), str)
        ]
        return ids

    def remote(self, model: str) -> bool | None:
        """Whether the program runs ``model`` elsewhere, as its own model list says
        (``Program.remote_list``: Ollama's ``/api/tags`` gives such a model ``remote_model`` or
        ``remote_host``). None when it can't be told. Asked without the key."""
        if not self.program.remote_list:
            return None
        parts = urllib.parse.urlsplit(self.base)
        root = Client(
            f"{parts.scheme}://{parts.netloc}",
            program=self.program,
            limits=self.limits,
            sleep=self._sleep,
        )
        data = root._json("GET", self.program.remote_list, None, self.limits.look_s * 5)
        rows = data.get("models") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        names = {model, model if ":" in model else f"{model}:latest"}
        for row in rows[:MAX_MODELS]:
            if isinstance(row, dict) and (row.get("name") in names or row.get("model") in names):
                return bool(row.get("remote_model") or row.get("remote_host"))
        return None

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        max_tokens: int = 512,
        on_text: Callable[[str], None] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """One chat completion, greedy: the answer's text and what it said about it
        (``prompt_tokens``, ``generation_tokens``, ``finish_reason``). Streamed when
        ``on_text`` takes the pieces as they come."""
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0,
            **self.program.extra,
        }
        if on_text is None:
            data = self._json("POST", "/chat/completions", body, self.limits.whole_s)
            return _answer(data, self.host)
        body["stream"] = True
        return self._stream(body, on_text)

    # -- inside --------------------------------------------------------------------------------

    def _request(self, method: str, path: str, body: Any) -> urllib.request.Request:
        headers = {"Accept": "application/json", "User-Agent": "Wavescribe"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        return urllib.request.Request(self.base + path, data=data, method=method, headers=headers)

    def _open(self, method: str, path: str, body: Any, timeout: float) -> Any:
        """The response, after up to ``retries`` more tries of what may pass. An error never
        carries the key, even where the other side repeated it."""
        try:
            return self._try_open(method, path, body, timeout)
        except OutsideError as e:
            text = scrub(str(e), self._key)
            if text != str(e):
                raise type(e)(text) from None
            raise

    def _try_open(self, method: str, path: str, body: Any, timeout: float) -> Any:
        tries = 0
        while True:
            try:
                return self._opener.open(self._request(method, path, body), timeout=timeout)
            except httpclient.Redirected as e:
                raise Refused(
                    f"{self.host} answered with a redirect, which isn't followed (HTTP {e.status})"
                ) from None
            except urllib.error.HTTPError as e:
                err = _http_error(e, self.host, self._key)
                if not isinstance(err, Unreachable) or tries >= self.limits.retries:
                    raise err from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if tries >= self.limits.retries:
                    reason = getattr(e, "reason", e)
                    raise Unreachable(f"{self.host} can't be reached ({_short(reason)})") from None
            tries += 1
            self._sleep(min(4.0, 0.5 * 2**tries) * (0.75 + random.random() / 2))

    def _pieces(self, resp: Any, deadline: float):
        """The answer's bytes as they come, at most ``max_bytes`` in all, given up on after
        ``deadline`` (a time on ``time.monotonic``) however slowly it trickles in."""
        size = 0
        while True:
            if time.monotonic() > deadline:
                raise Unreachable(
                    f"{self.host} took longer than {self.limits.answer_s:.0f} s to answer"
                )
            try:
                piece = resp.read1(READ_BYTES)
            except (TimeoutError, OSError) as e:
                raise Unreachable(f"{self.host} stopped answering ({_short(e)})") from None
            if not piece:
                return
            size += len(piece)
            if size > self.limits.max_bytes:
                raise Refused(f"{self.host} answered with more than {self.limits.max_bytes} bytes")
            yield piece

    def _lines(self, resp: Any, deadline: float):
        """A streamed answer's lines, none longer than ``max_line``."""
        held = b""
        for piece in self._pieces(resp, deadline):
            held += piece
            *lines, held = held.split(b"\n")
            yield from lines
            if len(held) > self.limits.max_line:
                raise Refused(
                    f"{self.host} answered with a line longer than {self.limits.max_line} bytes"
                )
        if held:
            yield held

    def _json(self, method: str, path: str, body: Any, timeout: float) -> Any:
        deadline = time.monotonic() + min(self.limits.answer_s, 4 * timeout)
        with self._open(method, path, body, timeout) as resp:
            raw = b"".join(self._pieces(resp, deadline))
        try:
            return jsonsafe.loads(raw)
        except ValueError:
            raise Refused(f"{self.host} answered with something that isn't JSON") from None

    def _stream(self, body: dict[str, Any], on_text: Callable[[str], None]) -> tuple[str, dict]:
        parts: list[str] = []
        stats: dict[str, Any] = {}
        think = _ThinkFilter()
        deadline = time.monotonic() + self.limits.answer_s
        with self._open("POST", "/chat/completions", body, self.limits.idle_s) as resp:
            for line in self._lines(resp, deadline):
                line = line.strip()
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                try:
                    chunk = jsonsafe.loads(payload)
                except ValueError:
                    continue
                choice = (chunk.get("choices") or [{}])[0] if isinstance(chunk, dict) else {}
                delta = choice.get("delta") or {} if isinstance(choice, dict) else {}
                piece = delta.get("content") if isinstance(delta, dict) else None
                if isinstance(piece, str) and piece:
                    shown = think.feed(piece)
                    if shown:
                        parts.append(shown)
                        on_text(shown)
                if isinstance(choice, dict) and choice.get("finish_reason"):
                    stats["finish_reason"] = choice["finish_reason"]
                usage = chunk.get("usage") if isinstance(chunk, dict) else None
                if isinstance(usage, dict):
                    stats.update(_usage(usage))
        tail = think.flush()
        if tail:
            parts.append(tail)
            on_text(tail)
        return "".join(parts).strip(), stats


def _answer(data: Any, host: str) -> tuple[str, dict[str, Any]]:
    try:
        choice = data["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise Refused(f"{host} answered without a chat answer in it") from None
    if content is None:
        content = ""
    if not isinstance(content, str):
        raise Refused(f"{host} answered with an answer that isn't text")
    stats: dict[str, Any] = {}
    if isinstance(choice, dict) and choice.get("finish_reason"):
        stats["finish_reason"] = str(choice["finish_reason"])[:20]
    if isinstance(data.get("usage"), dict):
        stats.update(_usage(data["usage"]))
    return strip_think(content).strip(), stats


def _usage(usage: dict[str, Any]) -> dict[str, int]:
    out = {}
    for ours, theirs in (
        ("prompt_tokens", "prompt_tokens"),
        ("generation_tokens", "completion_tokens"),
    ):
        v = usage.get(theirs)
        if isinstance(v, int) and not isinstance(v, bool):
            out[ours] = v
    return out


def strip_think(text: str) -> str:
    """A leading ``<think>…</think>`` block dropped: some programs put a model's thinking in the
    answer itself."""
    s = text.lstrip()
    if s.startswith("<think>"):
        end = s.find("</think>")
        return "" if end < 0 else s[end + len("</think>") :]
    return text


class _ThinkFilter:
    """``strip_think`` for a streamed answer: holds the first pieces until it is clear whether
    they open a thinking block, and drops that block."""

    def __init__(self) -> None:
        self._held = ""
        self._state = "start"  # start, thinking, passing

    def feed(self, piece: str) -> str:
        if self._state == "passing":
            return piece
        self._held += piece
        if self._state == "start":
            s = self._held.lstrip()
            if not s:
                return ""
            if "<think>".startswith(s[:7]) and len(s) < 7:
                return ""  # could still become <think>
            if not s.startswith("<think>"):
                self._state = "passing"
                out, self._held = self._held, ""
                return out
            self._state = "thinking"
        end = self._held.find("</think>")
        if end < 0:
            return ""
        self._state = "passing"
        out = self._held[end + len("</think>") :].lstrip()
        self._held = ""
        return out

    def flush(self) -> str:
        out = self._held if self._state == "start" else ""
        self._held = ""
        return out


def _http_error(e: urllib.error.HTTPError, host: str, key: str | None = None) -> OutsideError:
    code = e.code
    detail = ""
    try:
        raw = e.read(4000)
        msg = json.loads(raw).get("error")
        msg = msg.get("message") if isinstance(msg, dict) else msg
        if isinstance(msg, str):
            detail = f": {_short(scrub(msg, key))}"  # the key out before it is cut short
    except Exception:  # noqa: BLE001 - an error body that can't be read adds no detail
        pass
    if code in (401, 403):
        return Refused(f"{host} refused the key (HTTP {code})")
    if code == 404:
        return Refused(f"{host} doesn't know that model or address (HTTP 404){detail}")
    if code == 429 or code >= 500:
        return Unreachable(f"{host} is busy or failing (HTTP {code}){detail}")
    return Refused(f"{host} refused the request (HTTP {code}){detail}")


def _short(x: object) -> str:
    """An error's text, short and on one line. What the other side wrote is ``scrub``bed of the
    key first, so a cut never leaves a piece of it."""
    return " ".join(str(x).split())[:160]


_WORD = re.compile(r"[A-Za-z0-9_\-.+/=]{8,}")


def scrub(text: str, key: str | None) -> str:
    """``text`` without the key, and without any word sharing eight characters in a row with it
    (a piece of the key the other side cut, or repeated around other characters)."""
    if not key:
        return text
    text = text.replace(key, "…")
    if len(key) < 8:
        return text

    def word(m: re.Match[str]) -> str:
        w = m.group(0)
        return "…" if any(w[i : i + 8] in key for i in range(len(w) - 7)) else w

    return _WORD.sub(word, text)
