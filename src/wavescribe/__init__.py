# SPDX-License-Identifier: Apache-2.0
"""Wavescribe: an offline, language-agnostic radio listener."""

import os

# No third-party telemetry, ever (docs/LICENSING.md, "Hygiene"). Set before any library loads:
# onnxruntime reads its switch when it starts, and its own disable call comes too late.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

__version__ = "0.1.0a3"

# A test build of the Mac app carries its own version, this one with its commit (written there
# by macos/scripts/build-python.sh), so it never passes for the release: in its About, in
# /healthz, and in the data it writes, which names the version that last opened it.
try:
    from wavescribe import _test_build
except ImportError:
    pass
else:
    __version__ = _test_build.VERSION
