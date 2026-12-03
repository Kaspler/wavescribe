# SPDX-License-Identifier: Apache-2.0
"""What every test shares: nothing taken from the machine the tests run on."""

import os
import subprocess
from collections.abc import Iterator

import pytest

from wavescribe import home
from wavescribe.radio import bandplan
from wavescribe.sources import sdr

# The helpers the tests share show a failed assert's values as a test's own asserts do.
pytest.register_assert_rewrite("tests.support")

_DEFAULT_REGION = bandplan.default_region  # tests may swap it; its cache is this one's
_ASSUMED = bandplan.assumed_country  # and the country it comes from, cached with it


@pytest.fixture(autouse=True)
def _the_folder_the_tests_started_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """`main` changes into the home and names it in WAVESCRIBE_HOME for the programs it starts:
    each test starts again in the folder and environment the run started with, with no home
    named, whatever the machine's environment says."""
    monkeypatch.chdir(os.getcwd())  # given back after the test
    monkeypatch.setenv(home.ENV, "")  # so that what was there before comes back
    monkeypatch.delenv(home.ENV)
    monkeypatch.setattr(home, "_current", None)
    monkeypatch.setattr(home, "_held", None)


@pytest.fixture(autouse=True)
def _keys_in_the_test_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key a test keeps for an outside model goes to its home's config/keys, never to this
    Mac's Keychain (outside/keys.py)."""
    monkeypatch.setenv("WAVESCRIBE_KEY_STORE", "file")


@pytest.fixture(autouse=True)
def _terms_of_use_out_of_the_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """The terms of use's gate off here (tests/setup/test_terms.py switches it on), and accepted by
    a child process in its own home (WAVESCRIBE_ACCEPT_TERMS), so other tests run as before."""
    from wavescribe import terms

    monkeypatch.setattr(terms, "ENFORCED", False)
    monkeypatch.setenv(terms.ENV, "1")


@pytest.fixture(autouse=True)
def _a_fixed_country(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """With no radio region chosen, the band plan follows the computer's time zone, else its
    region setting. Tests get no time zone and the same region setting on every machine, a CEPT
    country, and a test about another sets its own. WAVESCRIBE_TEST_COUNTRY runs them all as a
    computer set to another country would."""
    country = os.environ.get("WAVESCRIBE_TEST_COUNTRY", "DE")
    monkeypatch.setattr(bandplan, "system_country", lambda: country)
    monkeypatch.setattr(bandplan, "zone_country", lambda: None)
    _DEFAULT_REGION.cache_clear()  # kept for a run: each test starts from its own
    _ASSUMED.cache_clear()
    yield
    _DEFAULT_REGION.cache_clear()
    _ASSUMED.cache_clear()


@pytest.fixture(autouse=True)
def _no_damaged_file_noted() -> Iterator[None]:
    """A file a test made unreadable is noted for the process (damaged.py): each test starts
    with none, and leaves none for the next."""
    from wavescribe import damaged

    damaged.clear()
    yield
    damaged.clear()


@pytest.fixture(autouse=True)
def _no_tuner_known(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tuners read from the stand-in rtl_sdr are kept for the process, by serial, and the
    stand-in serials repeat from test to test: each test starts knowing none. Nor does it start
    with the listing of the dongles an earlier test had of the last few seconds, or why it
    failed."""
    monkeypatch.setattr(sdr, "_tuners", {})
    sdr.forget_listing()
    sdr.forget_failure()


@pytest.fixture(autouse=True)
def _no_trouble_known_and_no_usb_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dongle's trouble (and what the log said of it) and whether it has sent samples are kept
    by serial for the process, and the stand-in serials repeat: each test starts knowing none.
    This Mac's USB registry is never read for them (it would say the stand-ins aren't plugged
    in): the keeper's calm check can't tell, and tries."""
    from wavescribe.radio import holders

    monkeypatch.setattr(sdr, "_troubles", {})
    monkeypatch.setattr(sdr, "_spells", {})
    monkeypatch.setattr(sdr, "_said_last", {})
    monkeypatch.setattr(sdr, "_sent", set())
    monkeypatch.setattr(holders, "on_usb", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _nothing_shown_or_played(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test puts a notification on the screen or plays a sound: `osascript` and `afplay` are
    answered as if they had worked, and never run. A test that checks those commands replaces
    subprocess.run with its own."""
    real = subprocess.run

    def run(cmd, *args, **kwargs):
        program = os.path.basename(str(cmd[0])) if isinstance(cmd, list | tuple) and cmd else ""
        if program in ("osascript", "afplay"):
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture(autouse=True)
def _nothing_confirmed_and_the_default_policies() -> Iterator[None]:
    """What was confirmed for each kind of radio (radio/confirmations.py) and the policies in
    effect are the process's, loaded from a home's settings: each test starts with none
    confirmed and the defaults, as a new home does."""
    from wavescribe.radio import bandplan, confirmations

    def reset() -> None:
        for kept in (confirmations.CONFIRMED, confirmations.HELD, confirmations.CHOSEN):
            kept.clear()
        bandplan.put_in_effect(bandplan.DEFAULT_POLICIES)

    reset()
    yield
    reset()
