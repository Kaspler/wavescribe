# SPDX-License-Identifier: Apache-2.0
"""Other machines: a request from one, through the server's own door, and a guard that refuses
reaching one (``no_outside``).

A socket server takes each connection together with the address it came from (``socketserver``'s
``process_request``). Here the connection is a real one on this machine, handed to the server
with an address from the documentation range (RFC 5737) instead, as a viewer's on the LAN would
come: the server judges, counts and limits it as another machine's, and nothing in it is
patched."""

import http.client
import ipaddress
import os
import socket
import socketserver
import threading
from typing import Any

import pytest

ADDRESS = "192.0.2.7"


class ElsewhereConnection(http.client.HTTPConnection):
    """An HTTP connection to ``server`` that it takes as coming from ``address``."""

    def __init__(
        self, server: socketserver.BaseServer, address: str = ADDRESS, timeout: float = 15
    ) -> None:
        host, port = server.server_address[:2]
        super().__init__(host, port, timeout=timeout)
        self._server = server
        self._address = address

    def connect(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as door:
            self.sock = socket.create_connection(door.getsockname(), timeout=self.timeout)
            taken, _ = door.accept()
        self._server.process_request(taken, (self._address, self.sock.getsockname()[1]))


def _outside(addr: Any) -> bool:
    """Whether a socket address leads off this machine (a Unix socket's path never does)."""
    if not isinstance(addr, tuple):
        return False
    host = str(addr[0]).split("%")[0]
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host != "localhost"


@pytest.fixture
def no_outside(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every attempt to reach off this machine, refused and kept for the test to read. No proxy
    is read, from the environment or the system's settings, so a request goes to the address
    itself, and is refused here, never through a proxy on this machine."""
    for name in [k for k in os.environ if k.lower().endswith("_proxy")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("no_proxy", "*")
    tried: list[Any] = []
    lock = threading.Lock()
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    sendto = socket.socket.sendto
    getaddrinfo = socket.getaddrinfo

    def keep(what: Any) -> None:
        with lock:
            tried.append(what)

    def guarded_connect(self: socket.socket, addr: Any) -> None:
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return connect(self, addr)

    def guarded_connect_ex(self: socket.socket, addr: Any) -> int:
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return connect_ex(self, addr)

    def guarded_sendto(self: socket.socket, data: bytes, *args: Any) -> int:
        addr = args[-1]
        if _outside(addr):
            keep(addr)
            raise OSError(f"a test reached outside this Mac: {addr!r}")
        return sendto(self, data, *args)

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and _outside((host if isinstance(host, str) else host.decode(), 0)):
            keep(("name", host))
            raise socket.gaierror(socket.EAI_NONAME, "a test looked up a name outside this Mac")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    return tried
