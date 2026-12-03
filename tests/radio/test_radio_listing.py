# SPDX-License-Identifier: Apache-2.0
"""A listing of the USB dongles that fails says why, in the radio and receivers views and once in
the log, instead of passing for "no receiver is plugged in"; and how many dongles macOS itself
sees, from the reading of the USB registry those views already make. rtl_test is the stand-in
(tests/support/fakes/rtl_test.py) on a PATH of its own; ioreg and ps are answered by a function,
never run."""

import logging
import os
import stat
import sys
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.fakes import FAKES_DIR
from tests.support.holders import OWN_PID, fake_run
from wavescribe.radio import holders, service
from wavescribe.radio.holders import IOREG
from wavescribe.radio.holders import held_elsewhere as read_registry  # before any stand-in
from wavescribe.sources import sdr

pytest_plugins = ["pytester"]  # a run of tests of its own, for what one test leaves the next

DYLD = "dyld[4242]: Library not loaded: @rpath/librtlsdr.0.dylib"
LIBUSB = (
    "libusb: error [darwin_init] could not create the USB notification port: LIBUSB_ERROR_ACCESS"
)


# Two tests run in order in a session of their own, with this suite's conftest: what the
# first lists of the dongles is not what the second, a few seconds later, is told.
ONE_THEN_ANOTHER = f"""
import os, stat, sys
from wavescribe.sources import sdr

def plugged(tmp_path, monkeypatch, serials):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "rtl_test"
    exe.write_text('#!/bin/sh\\nexec "{sys.executable}" "{FAKES_DIR / "rtl_test.py"}" "$@"\\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]))
    monkeypatch.setenv("FAKE_RTL_SERIALS", serials)
    return [d["serial"] for d in sdr.recent_dongles()]

def test_one_lists_two(tmp_path, monkeypatch):
    assert plugged(tmp_path, monkeypatch, "SN1,SN2") == ["SN1", "SN2"]

def test_a_later_one_sees_only_its_own(tmp_path, monkeypatch):
    assert plugged(tmp_path, monkeypatch, "SN9") == ["SN9"]
"""


def test_a_test_lists_the_dongles_afresh_not_as_an_earlier_test_did(
    pytester: pytest.Pytester,
) -> None:
    pytester.makeconftest('pytest_plugins = ["tests.conftest"]  # this suite\'s own fixtures')
    pytester.makepyfile(ONE_THEN_ANOTHER)
    pytester.runpytest_inprocess("-p", "no:xdist", "-p", "no:cacheprovider").assert_outcomes(
        passed=2
    )


@pytest.fixture
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in rtl_test first on the PATH, this Mac's own nowhere on it, and nothing
    failed before (conftest forgets the listing and its failure for each test)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "rtl_test"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES_DIR / "rtl_test.py"}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"]))
    monkeypatch.setenv("FAKE_RTL_SERIALS", "")
    monkeypatch.delenv("FAKE_RTL_TEST_FAIL", raising=False)
    monkeypatch.delenv("WAVESCRIBE_APP", raising=False)
    return bin_dir


@pytest.fixture
def radio(tmp_path: Path, tools: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def fresh_view(radio: Running) -> dict:
    sdr.forget_listing()  # listed again, not the listing of the last few seconds
    status, view = radio.call("GET", "/api/manage/radio")
    assert status == 200, view
    return view


@pytest.mark.parametrize(
    ("fail", "app", "error", "detail"),
    [
        (
            "dyld",
            False,
            "a part of the radio tools is missing; the rtl-sdr library isn't installed properly",
            DYLD,
        ),
        ("dyld", True, "a part of the radio tools is missing; reinstall Wavescribe", DYLD),
        ("libusb", False, "macOS didn't let it reach USB", LIBUSB),
        ("hang", False, "the receiver listing took longer than 0.8 seconds", ""),
        ("silent", False, "the listing tool failed", ""),
        ("segv", False, "the radio tool stopped unexpectedly", "SIGSEGV (signal 11)"),
    ],
)
def test_a_listing_that_fails_says_why_in_place_of_no_receiver(
    radio: Running, monkeypatch: pytest.MonkeyPatch, fail: str, app: bool, error: str, detail: str
) -> None:
    monkeypatch.setenv("FAKE_RTL_TEST_FAIL", fail)
    if fail == "hang":  # the stand-in that hangs ends sooner; the others answer at once
        monkeypatch.setattr(sdr, "LISTING_TIMEOUT_S", 0.8)
    if app:
        monkeypatch.setenv("WAVESCRIBE_APP", "1")
    view = fresh_view(radio)
    assert view["dongles"] == [] and view["listing"] == {"error": error, "detail": detail}
    # Settings → Receivers and My setup ask the receivers view: the same words, and whether
    # the app carries its own tools (no brew command there).
    status, rx = radio.call("GET", "/api/v1/receivers?scan=1")
    assert status == 200 and rx["listing"] == view["listing"] and rx["mac_app"] is app
    if fail == "dyld":
        assert "brew" not in error


def test_a_tool_that_cant_run_at_all_says_so(radio: Running, tools: Path) -> None:
    (tools / "rtl_test").write_text("not a program\x00\x01")  # executable, but no Mac can run it
    listing = fresh_view(radio)["listing"]
    assert listing["error"] == "the listing tool failed"
    assert listing["detail"].startswith("[Errno 8] Exec format error")


def test_a_listing_that_works_says_nothing_of_how_it_went(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RTL_SERIALS", "WS00AB01")
    view = fresh_view(radio)
    assert [d["serial"] for d in view["dongles"]] == ["WS00AB01"] and "listing" not in view
    monkeypatch.setenv("FAKE_RTL_SERIALS", "")  # "No supported devices found.": none plugged in
    view = fresh_view(radio)
    assert view["dongles"] == [] and "listing" not in view
    assert "listing" not in radio.call("GET", "/api/v1/receivers?scan=1")[1]
    # A failure is said only while it lasts.
    monkeypatch.setenv("FAKE_RTL_TEST_FAIL", "dyld")
    assert "listing" in fresh_view(radio)
    monkeypatch.delenv("FAKE_RTL_TEST_FAIL")
    assert "listing" not in fresh_view(radio)


def test_what_is_no_listing() -> None:
    assert sdr.listing_failure("No supported devices found.\n", []) is None
    found = "Found 1 device(s):\n  0:  RTLSDRBlog, Blog V4, SN: WS00AB01\n\nNo matching devices"
    assert sdr.listing_failure(found, sdr.parse_dongles(found)) is None
    # rtl_test counts a dongle none of whose names it could read: no listing, and the line
    # that shows it, not rtl_test's heading.
    unread = "Found 1 device(s):\n  0:  , , SN: \n\nNo matching devices found.\n"
    assert sdr.listing_failure(unread, sdr.parse_dongles(unread)) == sdr.ListingFailure(
        "the listing tool failed", "0:  , , SN:"
    )
    # "None found" beside libusb's error: it couldn't look, so it is no word that none is there.
    assert sdr.listing_failure(f"{LIBUSB}\nNo supported devices found.\n", []) == (
        sdr.ListingFailure("macOS didn't let it reach USB", LIBUSB)
    )
    late = sdr.listing_failure("", [], late=3.0)
    assert late == sdr.ListingFailure("the receiver listing took longer than 3 seconds", "")
    gone = sdr.listing_failure("dyld: Library not loaded\n  image not found", [], in_app=True)
    assert gone is not None and gone.error.endswith("; reinstall Wavescribe")
    # Killed by a signal: a crash, with what it said, even after "none found"; a library dyld
    # can't load ends it by SIGABRT, and is said as the missing part it is.
    crashed = sdr.listing_failure("No supported devices found.\nbus error at 0x0\n", [], killed=11)
    assert crashed == sdr.ListingFailure(
        "the radio tool stopped unexpectedly", "SIGSEGV (signal 11): No supported devices found."
    )
    assert sdr.listing_failure("", [], killed=99) == sdr.ListingFailure(
        "the radio tool stopped unexpectedly", "signal 99"
    )
    aborted = sdr.listing_failure(f"{DYLD}\n", [], killed=6)
    assert aborted is not None and aborted.error.startswith("a part of the radio tools is missing")
    listed = "Found 1 device(s):\n  0:  RTLSDRBlog, Blog V4, SN: WS00AB01\n"
    assert sdr.listing_failure(listed, sdr.parse_dongles(listed), killed=11) is None


def test_the_log_says_each_new_failure_once_and_its_end_once(
    tools: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def said() -> list[tuple[str, dict]]:
        names = ("sdr_listing_failed", "sdr_listing_ok")
        return [
            (r.getMessage(), getattr(r, "fields", {}))
            for r in caplog.records
            if r.getMessage() in names
        ]

    with caplog.at_level(logging.INFO, logger="wavescribe.sources.sdr"):
        monkeypatch.setenv("FAKE_RTL_TEST_FAIL", "dyld")
        for _ in range(3):  # the page asks every few seconds
            assert sdr.list_dongles() == []
        assert said() == [
            (
                "sdr_listing_failed",
                {
                    "reason": "a part of the radio tools is missing; the rtl-sdr library isn't "
                    "installed properly",
                    "detail": DYLD,
                },
            )
        ]
        monkeypatch.setenv("FAKE_RTL_TEST_FAIL", "libusb")  # another reason: said once more
        sdr.list_dongles()
        sdr.list_dongles()
        assert [f.get("reason") for _, f in said()][1:] == ["macOS didn't let it reach USB"]
        monkeypatch.delenv("FAKE_RTL_TEST_FAIL")
        monkeypatch.setenv("FAKE_RTL_SERIALS", "WS00AB01")
        for _ in range(3):
            assert [d["serial"] for d in sdr.list_dongles()] == ["WS00AB01"]
        assert [name for name, _ in said()] == ["sdr_listing_failed"] * 2 + ["sdr_listing_ok"]
    assert sdr.last_listing_error() is None


# -- how many dongles macOS itself sees ----------------------------------------------------------


def test_the_views_say_what_macos_sees_from_the_one_reading_they_share(
    radio: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry (tests/radio/test_radio_holders.py's LISTING) has four dongles: one this
    Wavescribe's own tool streams from, one sdrpp holds, one another Wavescribe's scan holds,
    and one free; a hub and a security key, which aren't dongles."""
    calls: list[list[str]] = []
    run = fake_run(calls)
    monkeypatch.setattr(holders, "held_elsewhere", lambda: read_registry(run, own_pid=OWN_PID))
    readings = lambda: sum(1 for c in calls if c == IOREG)  # noqa: E731
    view = fresh_view(radio)
    assert view["usb_seen"] == 4 and view["dongles"] == []
    # Listed by neither the tools nor a receiver: what holds each, so the page can say it.
    assert sorted(h["program"] for h in view["usb_held"]) == ["rtl_power", "sdrpp"]
    # The page polls both views: the registry is read once for them, as for the radio view alone.
    radio.call("GET", "/api/manage/radio")
    status, rx = radio.call("GET", "/api/v1/receivers?scan=1")
    assert status == 200 and rx["usb_seen"] == 4 and readings() == 1
    # One the tools list is offered, with what holds it, and isn't among those held unlisted.
    monkeypatch.setenv("FAKE_RTL_SERIALS", "00002345")
    view = fresh_view(radio)
    assert view["dongles"][0]["held_elsewhere"]["program"] == "sdrpp"
    assert [h["program"] for h in view["usb_held"]] == ["rtl_power"]


def test_where_the_registry_cant_be_read_macos_count_is_unknown(radio: Running) -> None:
    view = fresh_view(radio)  # the fixture's stand-in: a plain dict, as off macOS
    assert view["usb_seen"] is None and view["usb_held"] == []
