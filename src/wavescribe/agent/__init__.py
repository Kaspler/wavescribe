# SPDX-License-Identifier: Apache-2.0
"""Wavescribe for scripts and AI agents (experimental; docs/AGENT_TOOLS.md).

``wavescribe follow`` prints the running server's live feed as JSON lines, and ``wavescribe
mcp`` offers the operations of the API for programs (``/api/v1``) that its token may use as
Model Context Protocol tools. Both talk to ``wavescribe serve`` over HTTP and decide nothing
themselves.
"""

DEFAULT_URL = "http://localhost:8765"  # `wavescribe serve` on this machine, on its default port
TOKEN_ENV = "WAVESCRIBE_TOKEN"  # a feed token, for a server on another machine
