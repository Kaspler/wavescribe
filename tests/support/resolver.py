# SPDX-License-Identifier: Apache-2.0
"""A name service that never answers, for a program in a process of its own: each lookup of a
name, or of an address's name, is written down and then waits, as a lookup does where a name
server is set but out of reach, until it fails. An address written as numbers is read without
asking anyone, as the system's own resolver reads it."""

from __future__ import annotations

import ipaddress
import socket
import time
from pathlib import Path
from typing import Any

# Longer than any test waits for the program: a lookup that is made holds up what made it.
HANG_S = 600.0


def _numeric(host: Any) -> bool:
    if host is None:
        return True
    text = host.decode() if isinstance(host, bytes) else str(host)
    try:
        ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return False
    return True


def install(log: Path, hang_s: float = HANG_S) -> None:
    """From now on in this process, every lookup is written to ``log`` (``function argument``,
    one a line) and fails after ``hang_s`` seconds."""
    real_getaddrinfo, real_gethostbyname = socket.getaddrinfo, socket.gethostbyname
    real_getnameinfo = socket.getnameinfo

    def stall(function: str, argument: Any) -> socket.gaierror:
        with log.open("a") as f:
            f.write(f"{function} {argument}\n")
        time.sleep(hang_s)
        return socket.gaierror(socket.EAI_AGAIN, "no answer from the name server")

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if _numeric(host):
            return real_getaddrinfo(host, *args, **kwargs)
        raise stall("getaddrinfo", host)

    def gethostbyname(host: str) -> str:
        if _numeric(host):
            return real_gethostbyname(host)
        raise stall("gethostbyname", host)

    def gethostbyname_ex(host: str) -> Any:
        raise stall("gethostbyname_ex", host)

    def gethostbyaddr(address: str) -> Any:
        raise stall("gethostbyaddr", address)

    def getnameinfo(address: Any, flags: int) -> Any:
        if flags & socket.NI_NUMERICHOST:
            return real_getnameinfo(address, flags)
        raise stall("getnameinfo", address[0])

    socket.getaddrinfo = getaddrinfo
    socket.gethostbyname = gethostbyname
    socket.gethostbyname_ex = gethostbyname_ex
    socket.gethostbyaddr = gethostbyaddr
    socket.getnameinfo = getnameinfo
