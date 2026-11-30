# SPDX-License-Identifier: Apache-2.0
"""What went wrong with a request to another machine, in plain words, with the technical text
after them in brackets: "Nothing answered at that address (connection refused)". Used by the
outputs' delivery log (outputs.py), which the page shows under Settings → Connections."""

from __future__ import annotations

import errno
import json
import re
import socket
import ssl
import urllib.error

ANSWER_MAX = 120  # characters of what the other end said with a refusal, kept in the log
TECHNICAL_MAX = 160

# An HTTP status that isn't 2xx: what it means, said for someone who set up the webhook
_HTTP = {
    400: "The service refused the message",
    401: "The service wants a valid token or key",
    403: "The service refused access",
    404: "Nothing at that address on the server",
    405: "That address doesn't take messages",
    408: "The service gave up waiting for the message",
    410: "That address is gone",
    413: "The message was too big for the service",
    415: "The service doesn't take this format",
    422: "The service couldn't use the message",
    429: "The service asks for fewer messages",
    500: "The service had a problem",
    502: "Something between here and the service failed",
    503: "The service is unavailable for now",
    504: "Something between here and the service gave up waiting",
}


def http_status(status: int, answer: str | None = None) -> str:
    """``The service refused the message (HTTP 400: invalid_payload)``: a status that isn't
    2xx, with the other end's short answer when it gave one."""
    words = _HTTP.get(status)
    if words is None:
        words = (
            "The service refused the message"
            if 400 <= status < 500
            else "The service had a problem"
            if status >= 500
            else "The service answered in a way that isn't success"
        )
    said = short_answer(answer) if answer else None
    return f"{words} (HTTP {status}: {said})" if said else f"{words} (HTTP {status})"


def short_answer(body: str) -> str | None:
    """What a service said with a refusal, in a line: a JSON answer's message (``message``,
    ``error``, ``error.message``, ``detail``, ``text``), else the first line of plain text. A
    web page (HTML) says nothing useful here: None."""
    text = body.strip()
    if not text or text.startswith("<"):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        found = _message(data)
        if found is None:
            return None
        text = found
    elif data is not None and not isinstance(data, str):
        return None
    elif isinstance(data, str):
        text = data
    line = " ".join(text.split())
    return line[: ANSWER_MAX - 1] + "…" if len(line) > ANSWER_MAX else line or None


def _message(data: dict) -> str | None:
    for key in ("message", "error_description", "error", "detail", "text", "reason"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, dict):
            inner = _message(value)
            if inner:
                return inner
    return None


def network(e: BaseException, timeout_s: float | None = None) -> str:
    """A request that got no HTTP answer: refused, a name that doesn't resolve, no answer in
    time, a certificate not accepted, a connection cut, an address that can't be reached."""
    cause = e.reason if isinstance(e, urllib.error.URLError) else e
    if not isinstance(cause, BaseException):  # urllib's reason can be a plain string
        cause = e
    tech = technical(cause)
    if isinstance(cause, ssl.SSLCertVerificationError):
        why = getattr(cause, "verify_message", None) or tech
        return f"The server's certificate wasn't accepted ({_trim(why)})"
    if isinstance(cause, ssl.SSLError):
        return f"A secure connection couldn't be made ({tech})"
    if isinstance(cause, socket.gaierror):
        return f"No server by that name was found (the name doesn't resolve: {tech})"
    if isinstance(cause, TimeoutError) or "timed out" in tech.lower():
        waited = f" after {timeout_s:g} s" if timeout_s else ""
        return f"No answer in time (timed out{waited})"
    if isinstance(cause, ConnectionRefusedError):
        return "Nothing answered at that address (connection refused)"
    if isinstance(cause, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return f"The other end closed the connection ({tech})"
    if isinstance(cause, OSError) and cause.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
        return f"This machine can't reach that address ({tech})"
    if isinstance(cause, ValueError):
        return f"That address can't be sent to ({tech})"
    return tech[:1].upper() + tech[1:] if tech else type(cause).__name__


def cut_short(e: BaseException) -> str:
    """An answer that isn't HTTP, or one cut off (http.client.HTTPException)."""
    tech = technical(e) or type(e).__name__
    return f"The other end closed the connection without a proper answer ({tech})"


def technical(e: BaseException) -> str:
    """The exception's own text, without ``[Errno 61]`` or urllib's ``<urlopen error …>``, and
    with its first letter small, to sit in brackets."""
    text = str(e.strerror if isinstance(e, OSError) and e.strerror else e)
    text = re.sub(r"^<urlopen error (.*)>$", r"\1", text.strip())
    text = re.sub(r"^\[Errno -?\d+\]\s*", "", text)
    text = re.sub(r"^\[SSL: [A-Z_]+\]\s*", "", text)
    text = re.sub(r"\s*\(_ssl\.c:\d+\)$", "", text)
    if text[:1].isupper() and not text[1:2].isupper():
        text = text[:1].lower() + text[1:]
    return _trim(text)


def _trim(text: str) -> str:
    text = " ".join(text.split())
    return text[: TECHNICAL_MAX - 1] + "…" if len(text) > TECHNICAL_MAX else text
