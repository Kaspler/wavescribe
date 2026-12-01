# SPDX-License-Identifier: Apache-2.0
"""How long what is heard is kept, in general: speech audio a number of days more than 0 or
"never" (not recorded), text a number of days more than 0 or "keep" (no age limit), wherever a
person or a program writes or reads them (serve's options, config/ui.toml, the page, the API).
0 days is refused, so a number never means something else. An earlier version's 0 in
config/ui.toml keeps its meaning: it is written "never" or "keep" when serve starts, and nothing
kept changes."""

from __future__ import annotations

import argparse
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_api_v1 import call, token
from tests.test_app import Running, make_app
from wavescribe import cli, service
from wavescribe.app import App
from wavescribe.cli import build_parser
from wavescribe.retention import (
    AUDIO_ZERO,
    TEXT_ZERO,
    given,
    spell,
    stored,
    view,
)
from wavescribe.settings import Settings
from wavescribe.store import AudioArchive, Store


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def test_never_and_keep_are_the_words_and_0_days_is_refused_with_a_plain_sentence() -> None:
    assert given("audio_days", "never") == "never" and given("text_days", "keep") == "keep"
    assert given("audio_days", " Never ") == "never"  # as typed
    assert given("audio_days", 2.5) == 2.5 and given("text_days", "30") == 30
    for zero in (0, 0.0, "0", -1):
        with pytest.raises(ValueError) as audio:
            given("audio_days", zero)
        with pytest.raises(ValueError) as text:
            given("text_days", zero)
        assert (str(audio.value), str(text.value)) == (AUDIO_ZERO, TEXT_ZERO)
    assert AUDIO_ZERO == ("Days kept must be more than 0, so nothing was changed. To record no "
                          'speech audio, say "never".')  # fmt: skip
    assert TEXT_ZERO == ("Days kept must be more than 0, so nothing was changed. To keep text "
                         'with no age limit, say "keep".')  # fmt: skip
    # Each word belongs to one field only: text "never" is --no-store, audio "keep" isn't one.
    with pytest.raises(ValueError, match=r'^Text days are a number or "keep", so nothing'):
        given("text_days", "never")
    with pytest.raises(ValueError, match=r'^Speech audio days are a number or "never"'):
        given("audio_days", "keep")
    for bad in (True, None, "soon", float("nan"), float("inf")):
        with pytest.raises(ValueError):
            given("audio_days", bad)
    with pytest.raises(ValueError, match="at most 3650 days"):
        given("audio_days", 4000)
    # A cap of 0 from the page or the API is refused (at start, --audio-max-gb 0 still means
    # no recording, as it always did).
    assert given("audio_max_gb", 2.5) == 2.5
    for bad in (0, -1, "soon"):
        with pytest.raises(ValueError, match="nothing was changed"):
            given("audio_max_gb", bad)
    with pytest.raises(ValueError, match='To record no speech audio, say "never"'):
        given("audio_max_gb", 0)


def test_a_start_option_refusing_0_says_what_to_type_without_saying_nothing_was_changed() -> None:
    import argparse

    from wavescribe.retention import _arg

    for key, word in (("audio_days", "never"), ("text_days", "keep")):
        with pytest.raises(argparse.ArgumentTypeError) as e:
            _arg(key)("0")
        assert str(e.value).startswith("Days kept must be more than 0. ")
        assert f'say "{word}"' in str(e.value) and "nothing was changed" not in str(e.value)


def test_an_earlier_0_in_the_pages_settings_is_written_as_its_word_and_keeps_its_meaning(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ui.toml"
    path.write_text("[retention]\naudio_days = 0\naudio_max_gb = 2\ntext_days = 0\n\n"
                    "[radio.policy.utility]\ntext_days = 3\n")  # fmt: skip
    settings = Settings(path)

    def kept(r: dict) -> tuple[bool, float | None, int]:
        """What a store does with ``r`` (config/ui.toml's [retention]), as serve applies it."""
        archive = AudioArchive(tmp_path / "audio", max_age_days=7)
        store = Store(tmp_path / "w.db", archive=archive)
        try:
            App._apply_retention(SimpleNamespace(store=store), r)  # type: ignore[arg-type]
            shown = App.retention_view(SimpleNamespace(store=store, _audio_off=lambda: None))  # type: ignore[arg-type]
            assert (shown["audio_days"], shown["text_days"]) == ("never", "keep")
            return archive.enabled, store.max_text_age_s, archive.max_bytes
        finally:
            store.close()

    before = kept(settings.get("retention"))
    assert before == (False, None, 2 * 1024**3)  # not recording; text with no age limit
    App._spell_retention(SimpleNamespace(settings=settings))  # type: ignore[arg-type]
    saved = tomllib.loads(path.read_text())
    assert saved["retention"] == {"audio_days": "never", "audio_max_gb": 2, "text_days": "keep"}
    assert saved["radio"] == {"policy": {"utility": {"text_days": 3}}}  # nothing else touched
    assert kept(settings.get("retention")) == before  # the same behaviour before and after
    mtime = path.stat().st_mtime_ns
    App._spell_retention(SimpleNamespace(settings=Settings(path)))  # type: ignore[arg-type]
    assert path.stat().st_mtime_ns == mtime  # once: nothing more to write
    assert not spell({"retention": {"audio_days": 3, "text_days": "keep"}})
    words = stored({"audio_days": "never", "text_days": "keep"})
    assert stored({"audio_days": 0, "text_days": 0}) == words == {"audio_days": 0, "text_days": 0}
    assert stored({"audio_days": "keep", "text_days": "never"}) == {}  # neither: left as it is


def test_serve_writes_an_earlier_0_as_its_word_when_it_starts(tmp_path: Path) -> None:
    app = make_app(tmp_path, page={"retention": {"audio_days": 0, "text_days": 0}})
    try:
        assert app.settings.get("retention") == {"audio_days": "never", "text_days": "keep"}
        assert app.store.max_text_age_s is None  # text with no age limit, as 0 kept it
        shown = app.retention_view()
        assert shown["text_days"] == "keep" and shown["audio_days"] is None  # no archive here
    finally:
        app.pipeline.stop()
        app.store.close()


def test_serves_options_take_never_and_keep_and_refuse_0(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for flag, sentence in (("--audio-days", AUDIO_ZERO), ("--text-days", TEXT_ZERO)):
        with pytest.raises(SystemExit) as e:
            build_parser().parse_args(["serve", flag, "0"])
        # As the page and the API say it, but without "nothing was changed": serve didn't start.
        said = sentence.replace(", so nothing was changed", "")
        assert e.value.code == 2 and said in capsys.readouterr().err
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--text-days", "never"])  # that is --no-store
    assert 'Text days are a number or "keep".' in capsys.readouterr().err
    ns = build_parser().parse_args(["serve", "--audio-days", "never", "--text-days", "keep"])
    assert (ns.audio_days, ns.text_days) == ("never", "keep")
    # The background service writes them back as typed, and serve takes them again.
    ns = build_parser().parse_args(["service", "install", "--audio-days", "never",
                                    "--text-days", "keep"])  # fmt: skip
    helped = " ".join(ns.serve_parser.format_help().split())
    assert 'or "never": speech audio is not recorded' in helped
    assert 'or "keep": no age limit' in helped
    argv = service.serve_argv(ns.serve_parser, ns)
    assert argv == ["--audio-days", "never", "--text-days", "keep"]
    back = service.check_serve_args(argv)
    assert (back.audio_days, back.text_days) == ("never", "keep")
    # What the store does with them: no archive, and text with no age limit.
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    for days, gb, text, off in (("never", 2.0, "keep", "--audio-days never"),
                                (0.0, 2.0, 0.0, "--audio-days never"),  # as a program says it
                                (7.0, 0.0, 30.0, "--audio-max-gb 0"),
                                (7.0, 2.0, 30.0, None)):  # fmt: skip
        ns = argparse.Namespace(no_store=False, audio_days=days, audio_max_gb=gb, text_days=text)
        store = cli.open_store(ns)
        assert store is not None and store.audio_off == off
        assert store.max_text_age_s == (None if text in ("keep", 0.0) else 30 * 86400)
        assert (store.archive is None) == (off is not None)
        store.close()


def test_the_page_and_the_api_refuse_0_and_round_trip_never_and_keep(
    node: Running, tmp_path: Path
) -> None:
    store = node.app.store
    store.archive = AudioArchive(tmp_path / "audio", max_age_days=7)  # as serve records
    before = node.app.settings.get("retention")
    for body, sentence in (({"audio_days": 0}, AUDIO_ZERO), ({"text_days": 0}, TEXT_ZERO),
                           ({"text_days": 30, "audio_days": 0}, AUDIO_ZERO)):  # fmt: skip
        status, err = node.call("POST", "/api/manage/retention", body)
        assert (status, err["error"]) == (400, sentence), err
        status, err, _ = call(node, "POST", "/retention", token(node, "admin"), body)
        assert (status, err["code"], err["error"]) == (409, "refused", sentence), err
    assert node.app.settings.get("retention") == before  # nothing was changed
    assert store.archive.enabled and store.max_text_age_s is None

    status, got, _ = call(node, "POST", "/retention", token(node, "admin"),
                          {"audio_days": "never", "text_days": "keep"})  # fmt: skip
    assert status == 200 and (got["audio_days"], got["text_days"]) == ("never", "keep")
    assert got["recording"] is False and not store.archive.enabled
    assert node.app.settings.get("retention") == {"audio_days": "never", "text_days": "keep"}
    shown = node.call("GET", "/api/manage/status")[1]["store"]["retention"]
    assert (shown["audio_days"], shown["text_days"], shown["audio_off"]) == ("never", "keep", None)

    status, got = node.call("POST", "/api/manage/retention", {"audio_days": 3, "text_days": 30})
    assert status == 200 and (got["audio_days"], got["text_days"]) == (3, 30) and got["recording"]
    assert store.max_text_age_s == 30 * 86400 and store.archive.max_age_s == 3 * 86400
    status, got = node.call("POST", "/api/manage/retention", {"audio_days": "never"})
    assert status == 200 and got["audio_days"] == "never" and got["text_days"] == 30
    assert node.app.settings.get("retention") == {"audio_days": "never", "text_days": 30}


def test_recording_off_at_start_is_said_as_never(
    node: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started with ``--audio-days never``: there is no recording on this run, the page and the
    API say which option and how to have it, and only a number of days asks for it."""
    monkeypatch.delenv("XPC_SERVICE_NAME", raising=False)
    node.app.store.audio_off = "--audio-days never"  # as cli.open_store marks it
    said = ("Recording was switched off when Wavescribe started (--audio-days never), so it "
            "can't be switched on here: start Wavescribe again without --audio-days "
            "never.")  # fmt: skip
    shown = node.call("GET", "/api/manage/status")[1]["store"]["retention"]
    assert shown["audio_off"] == said and shown["audio_days"] is None
    assert shown["recording"] is False
    status, err = node.call("POST", "/api/manage/retention", {"audio_days": 3})
    assert (status, err["error"], err.get("code")) == (400, said, "audio_off")
    status, got = node.call("POST", "/api/manage/retention", {"audio_days": "never"})
    assert status == 200 and got["audio_off"] == said  # what it is already: nothing to switch


def test_the_view_spells_what_the_store_holds() -> None:
    assert view({"recording": True, "audio_days": 7, "audio_max_gb": 2, "text_days": 365}) == {
        "recording": True, "audio_days": 7, "audio_max_gb": 2, "text_days": 365}  # fmt: skip
    assert view({"recording": False, "audio_days": 7, "audio_max_gb": 2, "text_days": 0}) == {
        "recording": False, "audio_days": "never", "audio_max_gb": 2,
        "text_days": "keep"}  # fmt: skip
    assert view({"recording": False, "audio_days": None, "audio_max_gb": None,
                 "text_days": 30})["audio_days"] is None  # fmt: skip
