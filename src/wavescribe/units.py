# SPDX-License-Identifier: Apache-2.0
"""Sizes in bytes. A gigabyte is counted two ways, and each size says which it means:

- decimal (``GB``, ``MB``): disk space and downloads, as Finder, the models' ``size_gb`` in
  models.toml, a download's progress, Health's disk figures and the audio archive's cap
  count them (``size_text``);
- binary (``GIB``, ``MIB``): memory, as Apple counts unified memory ("64 GB" is 64 GiB) and
  Activity Monitor shows it. A model's weights on disk are binary where they plan memory
  (``catalog.models.installed_size_gb`` and ``listing_size_gb``: what loading it takes).
"""

from __future__ import annotations

GB = 10**9
MB = 10**6
GIB = 2**30
MIB = 2**20


def size_text(n: float) -> str:
    """Bytes on a disk or in a download as a person reads them, decimal: 7.9 GB, 340 MB."""
    if n >= 0.95 * GB:
        return f"{n / GB:.1f} GB"
    return f"{max(1, round(n / MB))} MB" if n >= 0.5 * MB else "under 1 MB"
