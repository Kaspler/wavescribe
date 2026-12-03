# SPDX-License-Identifier: Apache-2.0
"""A download that fails says why in plain words, one cause per case, the model by its name,
that nothing is broken and what is kept, and what to do: never the library's own text, an
address or a checksum, and never cut short. That text goes to the log only. And a download
started from the page counts what the downloads already running still have to write on the
same disk. The downloads are stand-in child processes: no network."""

from __future__ import annotations

import errno
import logging
import socket
import ssl
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tests.support.app import registry
from tests.support.wait import wait_for
from wavescribe import downloads, modelfetch, platform
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry

# What the designer saw on the page, walking the first start offline: the library's text with
# an address in it, cut off at 160 characters.
URLISH = (
    "Cannot reach https://huggingface.co/api/models/example-org/big/tree/abc?recursive=true&"
    "expand=false: offline mode is enabled. To disable it, please unset the `HF_HUB_OFFLINE` "
    "environment variable."
)


# Named as the hub library and its HTTP client name them, without importing them.
class OfflineModeIsEnabled(ConnectionError):
    pass


class LocalEntryNotFoundError(Exception):
    pass


class ConnectTimeout(Exception):
    pass


class ConnectError(Exception):
    pass


class RemoteProtocolError(Exception):
    pass


REACH = "this Mac couldn't reach x, as when it is offline. Nothing is broken"  # one plain cause


def chained(outer: BaseException, inner: BaseException) -> BaseException:
    try:
        try:
            raise inner
        except BaseException as e:
            raise outer from e
    except BaseException as e:  # noqa: BLE001 - the chained exception is what the test needs
        return e


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sentences here are checked as said on a Mac, on whatever system the tests run on; a
    test of another machine's word sets it itself."""
    monkeypatch.setattr(platform, "MACHINE", "Mac")


@pytest.fixture
def entry(tmp_path: Path) -> ModelEntry:
    return replace(registry(tmp_path).get("m"), name="Test Speech")


def plain(said: str) -> None:
    """The shape every one of them has, and nothing of the library's."""
    assert said.startswith("Couldn't download Test Speech: ")
    assert "://" not in said and "Errno" not in said and "Traceback" not in said
    assert said.endswith(".") and "…" not in said


def test_offline_with_an_address_in_the_librarys_text(entry: ModelEntry) -> None:
    located = LocalEntryNotFoundError("An error happened while trying to locate the files.")
    error = chained(located, OfflineModeIsEnabled(URLISH))
    said = modelfetch.explain(entry, error)
    plain(said)
    assert "downloads are switched off here (HF_HUB_OFFLINE is set)" in said
    assert "recursive" not in said and "Hub" not in said
    assert URLISH in modelfetch.detail(error)  # the log keeps the library's text, whole


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (OSError(socket.EAI_NONAME, "nodename nor servname provided"), None),
        (socket.gaierror(8, "nodename nor servname provided, or not known"), REACH),
        (ConnectTimeout("timed out connecting to https://huggingface.co/x"), REACH),
        (ConnectionRefusedError(61, "Connection refused"), REACH),
        (
            ConnectError("All connection attempts failed for https://huggingface.co/api/x?a=1"),
            REACH,
        ),
        (
            ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] at /etc/ssl/x"),
            "this Mac doesn't trust x's certificate",
        ),
        (
            RemoteProtocolError(
                "peer closed connection without sending complete message body "
                "(received 1 bytes, expected 9)"
            ),
            "the download from x was cut off",
        ),
        (OSError(errno.ENOSPC, "No space left on device"), "the disk is full"),
        (
            ValueError("bad thing at /Users/someone/models and https://example.com/x"),
            modelfetch.UNEXPECTED,
        ),
    ],
)
def test_each_cause_in_a_few_plain_words(entry: ModelEntry, error, cause) -> None:
    import urllib.error

    if isinstance(error, socket.gaierror | ConnectionRefusedError):
        error = urllib.error.URLError(error)
    said = modelfetch.explain(entry, error)
    if cause is None:  # an OSError that isn't one of the cases: still plain
        cause = modelfetch.UNEXPECTED
    plain(said)
    assert cause in said, said
    assert ". Nothing is broken; the files that finished are kept. " in said
    assert "/Users/" not in said and "example.com" not in said and "_ssl" not in said


def test_the_page_shows_the_sentence_and_logs_the_librarys_text(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    reg = registry(tmp_path)
    error = chained(LocalEntryNotFoundError("x"), OfflineModeIsEnabled(URLISH))
    sentence = modelfetch.explain(reg.get("m"), error)
    code = (
        "import os, sys\n"
        "if os.environ.get(sys.argv[1]): print('detail: ' + sys.argv[2], file=sys.stderr)\n"
        "print('wavescribe: ' + sys.argv[3], file=sys.stderr); sys.exit(1)\n"
    )
    failing = [
        sys.executable,
        "-c",
        code,
        modelfetch.FOR_SERVE_ENV,
        modelfetch.detail(error),
        sentence,
    ]
    monkeypatch.setattr(downloads, "fetch_command", lambda _model: failing)
    fetching = downloads.Downloads(reg)
    with caplog.at_level(logging.WARNING, logger="wavescribe.downloads"):
        fetching.start("m")
        wait_for(lambda: fetching.status()["m"]["state"] == "failed")
    shown = fetching.status()["m"]["error"]
    assert shown == sentence.replace(
        modelfetch.RETRY_ON_PAGE.replace("start the download", "run the same command"),
        modelfetch.RETRY_ON_PAGE,
    )
    assert "://" not in shown and "recursive" not in shown
    assert any(URLISH in r.getMessage() for r in caplog.records)  # the log has it, whole


def test_a_download_that_crashed_reads_as_something_unexpected(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    code = (
        "import sys; print('Traceback (most recent call last):', file=sys.stderr); "
        "print('KeyError: https://example.com/secret', file=sys.stderr); sys.exit(1)"
    )
    monkeypatch.setattr(downloads, "fetch_command", lambda _m: [sys.executable, "-c", code])
    fetching = downloads.Downloads(registry(tmp_path))
    with caplog.at_level(logging.WARNING, logger="wavescribe.downloads"):
        fetching.start("m")
        wait_for(lambda: fetching.status()["m"]["state"] == "failed")
    shown = fetching.status()["m"]["error"]
    assert shown == (
        "Couldn't download m: something unexpected went wrong; the log says what. Nothing is "
        "broken; the files that finished are kept. Start the download again."
    )
    assert any("KeyError: https://example.com/secret" in r.getMessage() for r in caplog.records)


def two_models(tmp_path: Path) -> ModelRegistry:
    def big(mid: str) -> ModelEntry:
        return ModelEntry(
            mid,
            "asr",
            "fake",
            f"url:https://models.example/{mid}.bin",
            "u",
            "MIT",
            "u",
            "default",
            False,
            ("*",),
            "",
            sha256="0" * 64,
            size_gb=0.6,
        )

    return ModelRegistry([big("one"), big("two")], {"asr": ["one", "two"]}, tmp_path / "models")


def test_the_room_check_counts_the_downloads_already_running(tmp_path: Path, monkeypatch) -> None:
    endless = [sys.executable, "-c", "import time; time.sleep(60)"]
    monkeypatch.setattr(downloads, "fetch_command", lambda _model: endless)
    monkeypatch.setattr(modelfetch, "free_bytes", lambda _path: int(1e9))  # room for one
    fetching = downloads.Downloads(two_models(tmp_path))
    try:
        assert fetching.start("one")["state"] == "running"
        with pytest.raises(ModelError) as refused:
            fetching.start("two")  # 0.6 GB more while 0.6 GB still comes for "one"
        said = str(refused.value)
        assert said.startswith(
            "Not enough room on the disk: 1.2 GB to download with the "
            "download already running and 1.0 GB free at "
        )
        assert said.endswith("start the download again.")
        assert "two" not in fetching.status()  # nothing started
        fetching.stop("one")
        assert fetching.start("two")["state"] == "running"  # room once that one stopped
    finally:
        fetching.close()


def test_a_search_of_hugging_face_that_fails_is_answered_in_plain_words(monkeypatch) -> None:
    """Before, the search let the error through and the connection closed with no answer; now
    it is a sentence /api/v1 answers as written (test_api_v1). The machine is called what it is:
    here, one that isn't a Mac."""
    from wavescribe import admin, platform
    from wavescribe.catalog import models as cat

    monkeypatch.setattr(platform, "MACHINE", "computer")

    def offline(*_a, **_k):
        raise cat.CatalogError(
            f"Hugging Face search failed (automatic-speech-recognition: {URLISH})"
        )

    monkeypatch.setattr(cat, "search_hf", offline)
    with pytest.raises(admin.AdminError) as refused:
        admin.search_models("whisper", "asr")
    assert str(refused.value) == (
        "Couldn't search for models on Hugging Face: this computer couldn't reach it, as when it "
        "is offline. Nothing is broken. Check the internet, then try again."
    )
