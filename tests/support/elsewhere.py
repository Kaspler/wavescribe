# SPDX-License-Identifier: Apache-2.0
"""A request from another machine, through the server's own door.

A socket server takes each connection together with the address it came from (``socketserver``'s
``process_request``). Here the connection is a real one on this machine, handed to the server
with an address from the documentation range (RFC 5737) instead, as a viewer's on the LAN would
come: the server judges, counts and limits it as another machine's, and nothing in it is
patched."""

import http.client
import socket
import socketserver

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
