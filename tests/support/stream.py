# SPDX-License-Identifier: Apache-2.0
"""A stream for the tests: what ffmpeg says of a host that is not there."""

# What ffmpeg and ffprobe wrote for a host that doesn't exist and a port nobody listens on.
DEAD_HOST = (
    "[tcp @ 0x7b8ec40080] Failed to resolve hostname dead.invalid: nodename nor servname "
    "provided, or not known\n[in#0 @ 0x7b8f03c000] Error opening input: Input/output error\n"
    "Error opening input file http://dead.invalid/live.mp3.\n"
    "Error opening input files: Input/output error\n"
)
