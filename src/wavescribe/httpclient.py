# SPDX-License-Identifier: Apache-2.0
"""Requests to other machines (webhooks, pushes, remote stations, ``wavescribe follow``) never
follow a redirect. urllib follows 301, 302 and 303 for a POST as a GET, and every redirect with
the same headers, so a token, an Authorization header or a signature would go wherever the
answer points. A 3xx is reported instead, with where it pointed (``Redirected``). For the same
reason a secret kept for an address (a feed token, an output's headers) is dropped when the
address is changed to another server (``same_place``).

Downloads (models, the station and model catalogues, playlists) check the server's certificate
against the certificates the operating system trusts (``trust_store``)."""

from __future__ import annotations

import contextlib
import os
import socket
import ssl
import urllib.parse
import urllib.request
from typing import Any


def trust_store() -> ssl.SSLContext:
    """The TLS settings for a download: certificates are checked against the system's own trust
    store (the Keychain on macOS), as a browser does, and as the Hugging Face library's client
    does for the models it downloads.

    Python's own default is the list of certificates its build was given, and a Python from
    python.org has none until its "Install Certificates" step is run: every download then
    fails with CERTIFICATE_VERIFY_FAILED. ``SSL_CERT_FILE`` and ``SSL_CERT_DIR`` still decide
    when they are set (a proxy that needs its own certificate).
    """
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return ssl.create_default_context()
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class Redirected(OSError):
    """The other side answered with a redirect, which isn't followed."""

    def __init__(self, status: int, location: str | None) -> None:
        self.status, self.location = status, location
        where = (location or "nowhere (no Location)")[:200]
        super().__init__(f"HTTP {status}: redirected to {where}; not followed")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        with contextlib.suppress(Exception):
            fp.close()
        raise Redirected(code, headers.get("Location") or newurl)


def opener(*handlers: Any) -> urllib.request.OpenerDirector:
    """An opener like urllib's own (with ``handlers`` added), except that it raises
    ``Redirected`` on 301, 302, 303, 307 and 308 instead of following them."""
    return urllib.request.build_opener(*handlers, _NoRedirects)


def interrupt(resp: Any) -> None:
    """End a read another thread is in on the response ``resp``, at once: its connection is shut
    down, and the read returns as though the other side had closed it. Closing ``resp`` instead
    waits for that read (its buffered reader closes under the lock the reading thread holds),
    and on a stream that read ends only with the next line the other side sends.

    The connection is shut down through a copy of its file descriptor, a socket of the same
    family and type (read from the descriptor), which is closed again; ``resp`` itself is left
    for its own thread to close. That thread mustn't close it while this runs, or the
    descriptor could already belong to another connection. A response with no socket behind
    it is left as it is."""
    with contextlib.suppress(OSError, ValueError, AttributeError):  # closed, or not a socket
        fd = os.dup(resp.fileno())
        try:
            copy = socket.socket(fileno=fd)
        except OSError:
            os.close(fd)
            raise
        with copy:
            copy.shutdown(socket.SHUT_RDWR)


def redirected(e: Any) -> Redirected | None:
    """A 3xx that urllib raised as an HTTPError (300, 304, 305…), as ``Redirected``."""
    code = getattr(e, "code", None)
    if isinstance(code, int) and 300 <= code < 400:
        headers = getattr(e, "headers", None)
        return Redirected(code, headers.get("Location") if headers is not None else None)
    return None


def same_place(a: object, b: object) -> bool:
    """Whether two http(s) addresses lead to the same server: the same scheme, host and port
    (the scheme's own port when none is written), the case of the scheme and host aside."""
    here = _place(a)
    return here is not None and here == _place(b)


def _place(url: object) -> tuple[str, str, int] | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url.strip())
        port = parts.port
    except ValueError:  # a port that isn't a number, or a broken IPv6 address
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return None
    return scheme, parts.hostname, port or (443 if scheme == "https" else 80)
