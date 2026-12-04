# SPDX-License-Identifier: Apache-2.0
"""Fetching models for the tests: models small and big and a language model, a stand-in web and hub
that serve them, and a setup on them."""

from __future__ import annotations

import hashlib
import http.client
import io
import logging
import threading
import types
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import huggingface_hub.utils
import pytest
from huggingface_hub.errors import LocalEntryNotFoundError
from huggingface_hub.utils import filter_repo_objects

from wavescribe import modelfetch
from wavescribe.registry import Licenses, ModelEntry, ModelRegistry

REVISION = "0" * 40


def model(mid: str, capability: str, source: str, size_gb: float | None) -> ModelEntry:
    revision = REVISION if source.startswith("hf:") else None
    return ModelEntry(
        mid,
        capability,
        "fake",
        source,
        "u",
        "MIT",
        "https://licence.example",
        "default",
        False,
        ("*",),
        "",
        revision=revision,
        size_gb=size_gb,
    )


SMALL = model("small", "vad", "url:https://models.example/small.bin", 0.002)
BIG = model("big", "asr", "hf:example-org/big", 1.5)
LLM = model("llm", "translate", "hf:example-org/llm", 5.5)


def sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


class Answer(io.BytesIO):
    """An answer from the web: its status, and a body that breaks off after ``cut_after``."""

    def __init__(self, body: bytes, status: int = 200, cut_after: int | None = None) -> None:
        super().__init__(body)
        self.status, self.cut_after = status, cut_after

    def read(self, n: int | None = -1) -> bytes:
        if self.cut_after is None:
            return super().read(n)
        if self.tell() >= self.cut_after:
            raise http.client.IncompleteRead(b"", 0)
        return super().read(min(n if n and n > 0 else self.cut_after, self.cut_after - self.tell()))


class FakeWeb:
    """Stands in for urllib.request.urlopen. With ``body`` set it serves that file and honours a
    Range header (unless ``ranges`` is off), as a web server does."""

    def __init__(self) -> None:
        self.error: BaseException | None = None
        self.answer: io.BytesIO | None = None
        self.body: bytes | None = None
        self.ranges = True
        self.cut_after: int | None = None  # the answer breaks off after this many bytes
        self.opened: list[str] = []
        self.asked: list[str] = []  # each request's Range header ("" for none)
        self.contexts: list[object] = []

    def __call__(self, url, timeout: float | None = None, context: object = None):
        request = url if isinstance(url, urllib.request.Request) else None
        full = request.get_full_url() if request else url
        self.opened.append(full)
        self.contexts.append(context)
        if self.error is not None:
            raise self.error
        if self.body is None:
            return self.answer or io.BytesIO(b"small model")
        asked = request.get_header("Range", "") if request else ""
        self.asked.append(asked)
        start = int(asked.removeprefix("bytes=").rstrip("-")) if asked and self.ranges else 0
        if start and start >= len(self.body):
            raise urllib.error.HTTPError(full, 416, "Range Not Satisfiable", None, None)  # type: ignore[arg-type]
        return Answer(self.body[start:], 206 if start else 200, self.cut_after)


class FakeHub:
    """Stands in for the hub library: ``snapshot_download``, and what Wavescribe downloads a
    large file with itself (``list_repo_tree``, ``get_hf_file_metadata``, ``http_get``). The
    repository holds ``FILES``; a download takes those its ``allow_patterns`` name, as the
    library does. Files land in the cache the way the library lays them out: each first as a
    part-file among the blobs, then the whole blob, named by its sha256, and a link to it in the
    snapshot folder. A blob that is there already isn't transferred again.
    """

    FILES = {"config.json": b"c" * 2_000_000, "weights.bin": b"w" * 4096}  # noqa: RUF012

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self.transferred: list[str] = []  # what snapshot_download transferred
        self.ranges: list[tuple[str, int]] = []  # what http_get was asked for: file, first byte
        self.fail: dict[str, BaseException] = {}  # "repo/file" -> what its download raises
        self.stall = ""  # "repo/file" whose download hangs, its part-file on disk
        self.stalled = threading.Event()
        self.release = threading.Event()
        self.says: list[str] = []  # warnings logged as the library logs them

    def folder(self, repo: str) -> Path:
        return self.cache / ("models--" + repo.replace("/", "--"))

    def __call__(
        self,
        repo: str,
        *,
        revision: str | None = None,
        allow_patterns=None,
        local_files_only: bool = False,
    ) -> str:
        snapshot = self.folder(repo) / "snapshots" / str(revision)
        names = filter_repo_objects(self.FILES, allow_patterns=allow_patterns)
        files = {name: self.FILES[name] for name in names}
        if local_files_only:
            if all((snapshot / name).exists() for name in files):
                return str(snapshot)
            raise LocalEntryNotFoundError("not in the cache")
        for text in self.says:
            logging.getLogger("huggingface_hub.utils._http").warning(text)
        blobs = self.folder(repo) / "blobs"
        blobs.mkdir(parents=True, exist_ok=True)
        snapshot.mkdir(parents=True, exist_ok=True)
        for name, body in files.items():
            if (snapshot / name).exists():
                continue
            blob = blobs / sha(body)
            if not blob.exists():
                part = blobs / f"{sha(body)}.1a2b3c4d.incomplete"
                part.write_bytes(body[: len(body) // 2])
                key = f"{repo}/{name}"
                if key == self.stall:
                    self.stalled.set()
                    self.release.wait()
                    raise RuntimeError("the test is over")
                if key in self.fail:
                    part.unlink()  # the library removes the part of a download that failed
                    raise self.fail[key]
                part.write_bytes(body)
                part.rename(blob)
                self.transferred.append(key)
            (snapshot / name).symlink_to(blob)
        return str(snapshot)

    def tree(self, repo: str, *, revision=None, recursive=False) -> Iterator[object]:
        """``HfApi.list_repo_tree`` (a bound method on the class is called without the api): the
        library's own file entries, made from the Hub's answer for each."""
        from huggingface_hub.hf_api import RepoFile

        for name, body in self.FILES.items():
            lfs = {"size": len(body), "oid": sha(body), "pointerSize": 134}
            yield RepoFile(path=name, size=len(body), oid="0" * 40, lfs=lfs)

    def metadata(self, url: str) -> object:
        repo, name = url.removeprefix("https://huggingface.co/").split("/resolve/")
        name = name.split("/", 1)[1]
        return types.SimpleNamespace(
            etag=sha(self.FILES[name]),
            size=len(self.FILES[name]),
            location=f"https://cdn.example/{repo}/{name}",
        )

    def http_get(
        self,
        url: str,
        out,
        *,
        resume_size: int = 0,
        headers=None,
        expected_size=None,
        displayed_filename=None,
    ) -> None:
        key = url.removeprefix("https://cdn.example/")
        name = key.rsplit("/", 1)[1]
        assert "authorization" not in headers  # the token stays off another host
        self.ranges.append((name, resume_size))
        rest = self.FILES[name][resume_size:]
        if key == self.stall or key in self.fail:
            out.write(rest[: len(rest) // 2])
            out.flush()
            if key in self.fail:
                raise self.fail[key]
            self.stalled.set()
            self.release.wait()
            raise RuntimeError("the test is over")
        out.write(rest)


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.web = FakeWeb()
        self.hub = FakeHub(tmp_path / "hub")
        self.free = 500e9
        self.registry = ModelRegistry(
            [SMALL, BIG, LLM],
            {"vad": ["small"], "asr": ["big"], "translate": ["llm"]},
            models_dir=tmp_path / "models",
            licenses=Licenses(tmp_path / "accepted.json"),
        )


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    s = Setup(tmp_path)
    monkeypatch.chdir(tmp_path)  # the credits file goes to ./data
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    for name in ("HF_ENDPOINT", "SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", s.web)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", s.hub)
    monkeypatch.setattr(huggingface_hub.HfApi, "list_repo_tree", s.hub.tree)
    monkeypatch.setattr(huggingface_hub, "get_hf_file_metadata", s.hub.metadata)
    monkeypatch.setattr(huggingface_hub.file_download, "http_get", s.hub.http_get)
    monkeypatch.setattr(
        huggingface_hub.utils,
        "build_hf_headers",
        lambda: {"authorization": "Bearer hf_x", "user-agent": "x"},
    )
    monkeypatch.setattr(ModelRegistry, "load", classmethod(lambda cls, *a, **k: s.registry))
    monkeypatch.setattr(modelfetch, "free_bytes", lambda _path: int(s.free))
    yield s
    s.hub.release.set()
    for thread in threading.enumerate():  # a stopped download's thread, and the lock it holds
        if thread.name == "model-download":
            thread.join(5)
    huggingface_hub.utils.enable_progress_bars()  # a fetch whose output isn't a terminal
