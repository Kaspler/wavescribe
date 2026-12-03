# SPDX-License-Identifier: Apache-2.0
"""The model cache for the tests: a file as the library caches it."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from huggingface_hub.utils import _shared_blobs


def put(
    cache: Path,
    repo: str,
    revision: str,
    name: str,
    data: bytes,
    *,
    shared: bool = False,
    ref: str | None = None,
) -> Path:
    """A file as the library caches it: a blob (or a link into the shared store, as for Xet
    files), and a link to it in the revision's snapshot."""
    folder = cache / ("models--" + repo.replace("/", "--"))
    etag = hashlib.sha256(data).hexdigest()
    blob = folder / "blobs" / etag
    blob.parent.mkdir(parents=True, exist_ok=True)
    if not blob.is_symlink() and not blob.exists():
        blob.write_bytes(data)
        if shared:
            assert _shared_blobs.publish_blob_to_shared_store(
                blob_path=str(blob), xet_hash=etag, cache_dir=cache, expected_size=len(data)
            )
    link = folder / "snapshots" / revision / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(os.path.relpath(blob, link.parent))
    if ref:
        (folder / "refs").mkdir(exist_ok=True)
        (folder / "refs" / ref).write_text(revision)
    return link
