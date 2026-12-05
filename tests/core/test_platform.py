# SPDX-License-Identifier: Apache-2.0
"""wavescribe.platform, what differs between operating systems: a program's output read from its
pipe as it comes, whether the system can wait on a pipe (``select``) or a thread reads ahead
(Windows), as a receiver's program (``programs.Program``) and the stream source read it; whether
a client hung up (the feed's streams) or nobody reads what serve writes any more (serve,
stopping); what a system program printed, as the resource monitor and doctor read it."""

from __future__ import annotations

import os
import socket
import subprocess
import sys

import pytest

from wavescribe import platform


@pytest.mark.parametrize("threaded", [False, True], ids=["select", "thread"])
def test_a_pipe_gives_what_came_none_while_nothing_does_and_empty_at_its_end(
    threaded: bool,
) -> None:
    read_fd, write_fd = os.pipe()
    try:
        pipe = platform.PipeReader(read_fd, 4, threaded=threaded)
        assert pipe.read(0.05) is None  # nothing yet
        os.write(write_fd, b"IQIQ")
        assert pipe.read(5) == b"IQIQ"
        os.write(write_fd, b"IQIQIQ")
        got = pipe.read(5)
        assert got == b"IQIQ"  # ``size`` at most
        assert pipe.read(5) == b"IQ"
        os.close(write_fd)
        write_fd = -1
        assert pipe.read(5) == b"" and pipe.read(5) == b""  # the end, for every read after
    finally:
        if write_fd >= 0:
            os.close(write_fd)
        os.close(read_fd)


def test_a_socket_is_readable_once_something_came_or_the_other_end_closed() -> None:
    ours, theirs = socket.socketpair()
    try:
        assert not platform.readable(ours)
        theirs.sendall(b"x")
        assert platform.readable(ours, 5) and ours.recv(1) == b"x"
        theirs.close()
        assert platform.readable(ours, 5) and ours.recv(1) == b""  # hung up
    finally:
        ours.close()


def test_nobody_reads_a_pipe_whose_reading_end_closed() -> None:
    read_fd, write_fd = os.pipe()
    try:
        assert not platform.unread(write_fd)
        os.close(read_fd)
        assert platform.unread(write_fd)
    finally:
        os.close(write_fd)


def test_a_program_read_through_a_thread_gives_all_it_wrote() -> None:
    code = "import sys\nfor _ in range(50): sys.stdout.buffer.write(b'x' * 1000)\n"
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    assert proc.stdout is not None
    pipe = platform.PipeReader(proc.stdout.fileno(), threaded=True)
    got = b""
    while data := pipe.read(10):
        got += data
    assert got == b"x" * 50_000 and proc.wait(10) == 0
    proc.stdout.close()


def test_a_programs_output_even_when_it_fails_and_none_when_missing_or_hung() -> None:
    # sysctl exits non-zero for a name this Mac lacks, yet prints the others.
    said = [sys.executable, "-c", "print('hw.ncpu: 10'); raise SystemExit(1)"]
    assert platform.output(said) == "hw.ncpu: 10\n"
    assert platform.output([sys.executable, "-c", "pass"]) is None  # printed nothing
    assert platform.output(["no-such-program-anywhere"]) is None
    hung = [sys.executable, "-c", "import time; time.sleep(30)"]
    assert platform.output(hung, timeout=0.2) is None
