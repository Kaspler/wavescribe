# SPDX-License-Identifier: Apache-2.0
"""Wavescribe: an offline, language-agnostic radio listener."""

import importlib
import os
from importlib import metadata

# No third-party telemetry, ever (docs/LICENSING.md, "Hygiene"). Set before any library loads:
# onnxruntime reads its switch when it starts, and its own disable call comes too late.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

try:  # pyproject.toml's, as installed (the wheel's metadata, or the checkout's when editable)
    __version__ = metadata.version("wavescribe")
except metadata.PackageNotFoundError:  # a checkout run without installing it: no version to say
    __version__ = "0+unknown"

# A test build of the Mac app carries its own version, this one with its commit (written there
# by macos/scripts/build-python.sh), so it never passes for the release: in its About, in
# /healthz, and in the data it writes, which names the version that last opened it.
try:  # by name: the module exists only in a test build, so the checker can't see it
    _test_build = importlib.import_module("wavescribe._test_build")
except ImportError:
    pass
else:
    __version__ = _test_build.VERSION
