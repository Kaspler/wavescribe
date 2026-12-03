# SPDX-License-Identifier: Apache-2.0
"""The HTTP server of a test's own stand-ins (a feed, a hook, a page that never answers):
http.server's threading one, bound as the program's own page is (``WebServer.server_bind``),
named by the address it was given. http.server asks the name service for that address's name,
and on some machines the first answer takes half a minute."""

from __future__ import annotations

import socketserver
from http.server import ThreadingHTTPServer


class LocalHTTPServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)
