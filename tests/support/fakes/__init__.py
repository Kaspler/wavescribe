# SPDX-License-Identifier: Apache-2.0
"""Stand-ins for the outside things: models, sources, and the programs Wavescribe runs."""

from pathlib import Path

# The stand-in programs (rtl_test.py, mac.py, meshtastic.py) run as scripts, found by path.
FAKES_DIR = Path(__file__).resolve().parent
