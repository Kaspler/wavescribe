# SPDX-License-Identifier: Apache-2.0
"""The terms of use: accepted only as shown, a changed text accepted again, and the gate: until
they are accepted nothing receives, downloads, processes or sends, what runs carries on when the
text changes, and serve, the page, the guides, doctor and the directory stay open."""

from __future__ import annotations

import argparse
import builtins
import hashlib
import re
import tomllib
from pathlib import Path

import pytest

from tests.support.app import BASE, Running, make_app
from tests.support.pause import EndlessSource
from tests.support.wait import wait_for
from wavescribe import cli, guides, home, outputs, terms
from wavescribe.agent import terms_cli
from wavescribe.cli import build_parser, main
from wavescribe.radio import scan
from wavescribe.web import feed

TEXT = "# Terms of use\n\nVersion 1 · 29 November 2026\n\n## What Wavescribe is\n\nA program.\n"


@pytest.fixture
def docs(tmp_path: Path, monkeypatch) -> Path:
    """The text read from a folder of the test's own."""
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "TERMS.md").write_text(TEXT)
    monkeypatch.setattr(guides, "roots", lambda: [folder])
    return folder / "TERMS.md"


@pytest.fixture
def gate(monkeypatch) -> None:
    """The gate as shipped: on, and no acceptance from the environment."""
    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def endless(st):
    """A station's source that goes on until stopped (the default ends with its audio)."""
    return EndlessSource(st.id)


def running(app) -> set[str]:
    return set(app.pipeline.status()["stations"])


def test_the_shipped_text_has_a_version_a_summary_and_the_gate_on() -> None:
    text = terms.current()
    assert text is not None and text.version == "2" and len(text.sha256) == 64
    assert guides.read("terms")["title"] == "Terms of use"
    assert "Version 2 · 30 November 2026" in text.markdown
    # A version after the first says what changed to whoever accepted an older one.
    assert len(terms.WHAT_CHANGED[text.version]) == 5
    # Each line is read alone: one that compares names the version, never "they".
    for line in terms.WHAT_CHANGED[text.version]:
        assert not re.search(r"\bthey (said|named)\b", line), line
    assert sum("where version 1 " in line for line in terms.WHAT_CHANGED["2"]) == 2
    # What exists today: each kind not meant for the public asks once to listen, keep more or send.
    said = " ".join(text.markdown.split())  # as it reads, across line breaks
    assert (
        "Wavescribe asks you once for each kind: the first time you listen to it, keep more "
        "of it than it keeps by default, or let it leave your computer."
    ) in said
    assert "ENFORCED = True" in Path(terms.__file__).read_text()  # the tests switch it off
    assert {"receiver", "station", "listen", "download", "assistant", "send"} == terms.GATED
    v = terms.view()
    assert v["heading"] == "Before you start" and len(v["summary"]) == 3
    assert v["summary"][0].startswith("Wavescribe runs on your computer.")
    assert v["question"] == "Have you read the terms of use, and do you accept them?"


def test_who_accepted_version_1_is_told_each_change_in_version_2(tmp_path: Path) -> None:
    """Whoever accepted the first text is told, above the summary, each of the five changes
    the shipped text makes, and each line says what that text says."""

    def first(d: dict) -> None:
        d["setup"] = {"terms": {"version": "1", "sha256": "0" * 64, "accepted_at": 1}}

    r = Running(make_app(tmp_path, stations={}))
    try:
        r.app.settings.update(first)
        status, v = r.call("GET", "/api/v1/terms")
        assert status == 200 and (v["version"], v["changed"], v["accepted"]) == ("2", True, False)
        assert v["heading"] == "The terms of use have changed" and len(v["summary"]) == 3
        assert v["what_changed"] == list(terms.WHAT_CHANGED["2"]) and len(v["what_changed"]) == 5
        said = " ".join(v["markdown"].split())
        for line, text in zip(
            v["what_changed"],
            (
                "your own and your household's use, where the law where you are allows it; work "
                "use can need the broadcaster's permission",
                "If you hear something not meant for you, don't share it or use it.",
                "keeps the words of aircraft and ship radio for 3 days and of amateur radio for 7, "
                "none of walkie-talkies and other private radio, and has no words of digital radio",
                "what Wavescribe keeps of them can fall under privacy law, such as the GDPR, "
                "most of all if you publish it or share it widely.",
                "This doesn't limit any liability that the law doesn't allow to be limited.",
            ),
            strict=True,
        ):
            assert text in said, line
    finally:
        r.close()


def test_only_the_text_shown_is_accepted_and_a_changed_one_asks_again(
    docs: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(terms, "WHAT_CHANGED", {})  # the test's own versions, none said yet
    r = Running(make_app(tmp_path, stations={}))
    try:
        status, v = r.call("GET", "/api/v1/terms")
        assert status == 200 and v["version"] == "1" and v["sha256"] == sha(TEXT)
        assert (v["accepted"], v["changed"], v["accepted_previous"]) == (False, False, None)
        assert v["what_changed"] is None
        assert [s["title"] for s in v["sections"]] == ["What Wavescribe is"]

        for body, code in (
            ({"version": "1", "sha256": "0" * 64}, "terms_changed"),
            ({"version": "2", "sha256": sha(TEXT)}, "terms_changed"),
            ({"version": "1"}, "bad_request"),
        ):
            status, out = r.call("POST", "/api/v1/terms/accept", body)
            assert out["code"] == code and status in (400, 409), out
        status, out = r.call("POST", "/api/v1/terms/accept", {"version": "1", "sha256": "0" * 64})
        assert (status, out["version"], out["sha256"]) == (409, "1", sha(TEXT))
        assert r.app.settings.get("setup") is None  # nothing recorded

        # How it was accepted is said only by the command on this machine, with its key.
        shown = {"version": "1", "sha256": sha(TEXT)}
        status, out = r.call("POST", "/api/v1/terms/accept", {**shown, "via": "cli"})
        assert (status, out["code"]) == (403, "scope") and "terms accept" in out["error"]
        assert r.app.settings.get("setup") is None
        # As the page accepts: through the API with no token, kept as the page's own.
        status, v = r.call("POST", "/api/v1/terms/accept", {"version": "1", "sha256": sha(TEXT)})
        assert status == 200 and v["accepted"] and v["accepted_at"] > 0 and v["via"] == "page"
        kept = r.app.settings.get("setup")["terms"]
        assert (kept["sha256"], kept["via"]) == (sha(TEXT), "page") and "token" not in kept
        assert r.call("GET", "/api/v1/setup")[1]["steps"][0]["state"] == "done"

        changed = TEXT.replace("Version 1 ·", "Version 2 ·") + "More.\n"
        docs.write_text(changed)
        v = r.call("GET", "/api/v1/terms")[1]
        assert (v["accepted"], v["changed"], v["version"]) == (False, True, "2")
        assert v["heading"] == "The terms of use have changed" and v["what_changed"] == []
        terms.WHAT_CHANGED["2"] = ("Outputs now ask first.",)
        try:
            v = r.call("GET", "/api/v1/terms")[1]
        finally:
            del terms.WHAT_CHANGED["2"]
        assert v["what_changed"] == ["Outputs now ask first."]
        assert v["accepted_previous"]["version"] == "1" and v["accepted_previous"]["at"] > 0
    finally:
        r.close()


def test_with_the_gate_off_nothing_waits(docs: Path, tmp_path: Path) -> None:
    r = Running(make_app(tmp_path, start=["a"], source=endless))
    try:
        assert all(terms.terms_needed(a) is None for a in terms.GATED)
        wait_for(lambda: running(r.app) == {"a"})
        r.app.start_station("b")
        wait_for(lambda: running(r.app) == {"a", "b"})
    finally:
        r.close()


def test_until_accepted_nothing_receives_downloads_processes_or_sends(
    docs: Path, gate, tmp_path: Path, monkeypatch
) -> None:
    r = Running(make_app(tmp_path, start=["a"], source=endless))
    try:
        app = r.app
        assert running(app) == set()  # serve itself started; "a" waits for the terms
        refused = (
            ("POST", "/api/manage/stations/b/start", {}),  # writes
            ("POST", "/api/manage/stations/b/start", {"listen_only": True}),  # plays
            ("POST", "/api/v1/stations/b/start", None),  # the page's
            ("POST", "/api/v1/stations/b/start", {"listen_only": True}),  # Hear it on the page
            ("POST", "/api/v1/hear", {"url": "http://example.org/a", "name": "A"}),
            ("POST", "/api/manage/radio/scan", {}),  # receivers
            ("POST", "/api/manage/receivers/rx/move", {"center_mhz": 100}),
            ("POST", "/api/v1/receivers/rx/monitor", {"on": True}),
            ("POST", "/api/v1/radio/receivers/rx/check", {}),
            ("POST", "/api/manage/radio/look", {}),
            ("POST", "/api/v1/radio/hand/rx/scan", {"freqs_mhz": [446.1]}),
            ("POST", "/api/v1/models/m/fetch", {}),  # downloads
            ("POST", "/api/v1/setup/downloads", {}),
            ("POST", "/api/v1/ask", {"question": "What was said?"}),  # processing
            ("POST", "/api/v1/digest", {}),
            ("POST", "/api/v1/stations/a/translate-later", {}),
            ("POST", "/api/v1/outputs/hook/test", None),  # sending, as the page asks it
        )
        for method, path, body in refused:
            status, out = r.call(method, path, body)
            assert (status, out.get("code")) == (409, "terms"), (path, out)
        assert out["error"].startswith("Wavescribe's terms of use haven't been accepted yet.")
        assert "terms accept --version 1" in out["error"] and terms.ENV in out["error"]
        # What was said leaves through a feed token only once they are accepted.
        real_grant = feed.grant
        monkeypatch.setattr(feed, "grant", lambda h, q, scope: feed.Grant("t1"))
        status, out = r.call("GET", "/feed/v1/utterances")
        assert (status, out["code"]) == (409, "terms")
        monkeypatch.setattr(feed, "grant", real_grant)
        assert outputs._may_send() is False  # webhooks, pushes and mesh messages wait

        # Open: serve, the page, the guides and the terms, the directory, the settings.
        for path in (
            "/api/state",
            "/api/guides",
            "/api/guides/terms",
            "/api/v1/setup",
            "/api/v1/terms",
            "/api/manage/stations",
            "/healthz",
            "/feed/v1/utterances",
        ):
            assert r.call("GET", path)[0] == 200, path
        assert r.call("GET", "/api/v1/catalog/stations?q=x")[1].get("code") != "terms"
        # Skipping the first run accepts nothing.
        r.call("POST", "/api/v1/setup/skip", {})
        assert terms.terms_needed("station") is not None
        assert "a" not in running(app)  # held until then

        status, _ = r.call("POST", "/api/v1/terms/accept", {"version": "1", "sha256": sha(TEXT)})
        assert status == 200
        wait_for(lambda: "a" in running(app))  # what was held starts
        assert all(terms.terms_needed(a) is None for a in terms.GATED)
        assert outputs._may_send() is True
        assert (
            r.call("POST", "/api/v1/ask", {"question": "What was said?"})[1].get("code") != "terms"
        )
    finally:
        r.close()


def test_a_refusal_reaches_the_page_with_its_code_whatever_route_it_passes(monkeypatch) -> None:
    """The page words a refusal by its code: the sentence, which may give the Terminal's advice,
    is never all a page request gets, whichever refusal it is."""
    import re

    from wavescribe.radio.watch import WatchError
    from wavescribe.refusal import Refusal
    from wavescribe.web import api

    class Elsewhere(Refusal):
        """A refusal no answer of the API names."""

    raised: list[Exception] = []

    def refusing(app, m, q, b):
        raise raised[-1]

    route = ("GET", re.compile("^/api/manage/refusing$"), refusing)
    monkeypatch.setattr(api, "ROUTES", [*api.ROUTES, route])
    for e, status, fields in (
        (terms.TermsNeeded("Accept the terms first.", "terms"), 409, {"code": "terms"}),
        (Elsewhere("Accept the terms first.", "terms"), 409, {"code": "terms"}),
        (
            WatchError("Too wide.", "too_wide", slice_mhz=[1, 2]),
            400,
            {"code": "too_wide", "slice_mhz": [1, 2]},
        ),
    ):
        raised.append(e)
        answer = api.dispatch(None, "GET", "/api/manage/refusing", {}, None)  # type: ignore[arg-type]
        assert answer == (status, {"error": str(e), **fields}), type(e)


def _gated(*names: str) -> str | None:
    """The ``terms_action`` a command's parser sets (None: the gate doesn't cover it)."""
    p = build_parser()
    for name in names:
        sub = next(a for a in p._actions if isinstance(a, argparse._SubParsersAction))
        p = sub.choices[name]
    return p._defaults.get("terms_action")


def test_the_commands_the_gate_covers() -> None:
    covered = {
        ("listen",): "station",
        ("record",): "listen",
        ("models", "fetch"): "download",
        **{("radio", c): "receiver" for c in ("scan", "spurs", "rds", "tune", "watch")},
    }
    for names, action in covered.items():
        assert _gated(*names) == action, names
    for names in (
        ("doctor",),
        ("serve",),
        ("terms",),
        ("setup",),
        ("stations",),
        ("radio", "heard"),
        ("radio", "bands"),
        ("search",),
        ("digest",),
    ):
        assert _gated(*names) is None, names


def test_a_changed_text_lets_what_runs_carry_on_and_resume_after_a_restart(
    docs: Path, gate, tmp_path: Path
) -> None:
    r = Running(make_app(tmp_path, start=[], source=endless))
    try:
        app = r.app
        terms.accept(app.settings, "1", sha(TEXT), via="api")
        app.start_station("a")
        wait_for(lambda: running(app) == {"a"})
        docs.write_text(TEXT.replace("Version 1 ·", "Version 2 ·"))
        with pytest.raises(Exception, match="changed since you accepted version 1") as e:
            app.start_station("b")
        assert getattr(e.value, "code", None) == "terms"
        assert running(app) == {"a"}  # carries on
        assert outputs._may_send() is True  # what was set up to send carries on too
        # The last guard lets an older acceptance carry on; a new start's entry refuses.
        scan._terms_guard()
        assert terms.terms_needed("receiver") is not None
        page = app.settings.snapshot()
    finally:
        r.close()

    again = Running(make_app(tmp_path, "again", start=["a"], page=page, source=endless))
    try:
        wait_for(lambda: running(again.app) == {"a"})  # resumed after the restart
    finally:
        again.close()


def test_nothing_accepted_stops_a_receiver_at_the_last_guard(docs: Path, gate, tmp_path) -> None:
    terms.bind(None)
    with pytest.raises(scan.ScanError, match="terms of use"):
        scan._terms_guard()


def test_an_unattended_install_accepts_from_the_environment(
    docs: Path, gate, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv(terms.ENV, "1")
    r = Running(make_app(tmp_path, start=["a"], source=endless))
    try:
        kept = r.app.settings.get("setup")["terms"]
        assert (kept["version"], kept["sha256"], kept["via"]) == ("1", sha(TEXT), "env")
        wait_for(lambda: running(r.app) == {"a"})
    finally:
        r.close()


def test_the_terminal_shows_the_terms_and_accepts_them_without_a_serve(
    docs: Path, gate, tmp_path: Path, capsys
) -> None:
    terms.bind(None)
    h = tmp_path / "h"
    h.mkdir()
    assert main(["--home", str(h), "terms"]) == 0
    out = capsys.readouterr().out
    assert out.startswith(TEXT.rstrip()) and "Version 1, not accepted:" in out
    assert "terms accept --version 1" in out
    # No terminal to ask in: it stops and says what to do.
    assert main(["--home", str(h), "listen", "a"]) == 1
    err = capsys.readouterr().err
    assert "Wavescribe's terms of use haven't been accepted yet. Read them with" in err
    assert f"or by setting {terms.ENV}=1." in err

    assert main(["--home", str(h), "terms", "accept", "--version", "2"]) == 1
    assert "version 1, not 2" in capsys.readouterr().err
    assert main(["--home", str(h), "terms", "accept", "--version", "1"]) == 0
    assert "Accepted the terms of use, version 1." in capsys.readouterr().out
    saved = tomllib.loads((h / "config" / "ui.toml").read_text())["setup"]["terms"]
    assert (saved["version"], saved["sha256"], saved["via"]) == ("1", sha(TEXT), "cli")
    assert main(["--home", str(h), "terms"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("Version 1: accepted.")


def test_the_terminal_says_what_changed_since_version_1(
    gate, tmp_path: Path, capsys, monkeypatch
) -> None:
    """`terms`, and the question asked before an action, say each change in the shipped text
    to whoever accepted version 1, as the page does above the summary."""
    terms.bind(None)
    h = tmp_path / "h"
    (h / "config").mkdir(parents=True)
    (h / "config" / "ui.toml").write_text(
        f'[setup.terms]\nversion = "1"\nsha256 = "{"0" * 64}"\naccepted_at = 1\n'
    )
    changes = list(terms.WHAT_CHANGED["2"])
    assert len(changes) == 5
    flat = lambda out: " ".join(out.split())  # noqa: E731 - as it reads, across line breaks

    assert main(["--home", str(h), "terms"]) == 0
    out = flat(capsys.readouterr().out)
    told = "They changed since you accepted version 1. What changed: - " + " - ".join(changes)
    assert told + " Version 2, not accepted:" in out

    monkeypatch.setattr(terms_cli, "interactive", lambda: True)
    monkeypatch.setattr(builtins, "input", lambda prompt: "")
    assert main(["--home", str(h), "listen", "a"]) == 1
    out = flat(capsys.readouterr().out)
    asked = "The terms of use have changed: Wavescribe's terms of use, version 2. What changed: - "
    assert out.startswith(asked + " - ".join(changes) + " - Wavescribe runs on your computer.")


def test_how_the_terms_were_accepted_is_kept_as_the_key_and_the_token_say(
    docs: Path, gate, tmp_path: Path, monkeypatch, capsys, caplog
) -> None:
    """Through the API: the command with this machine's key says cli (named cli in the audit
    line); run where the key isn't, it says where to run it and nothing is kept; a program with
    the key and no token, saying nothing, is kept as api with no token id, never as the page;
    a token sent with the key and `via` is refused and nothing is kept."""
    from tests.support.v1 import audited, token
    from wavescribe import control
    from wavescribe.control import KEY_HEADER, load_key

    caplog.set_level("INFO", logger="wavescribe.api.audit")
    r = Running(make_app(tmp_path, stations={}))
    there = tmp_path / "home"
    (there / "data").mkdir(parents=True)
    monkeypatch.chdir(there)
    monkeypatch.setenv("WAVESCRIBE_HOME", str(there))
    held = home.hold("serve")
    shown = {"version": "1", "sha256": sha(TEXT)}
    try:
        held.note(url=r.url + "/")
        key = r.server.control_key = load_key(there / "data", create=True)
        monkeypatch.setattr(control, "DATA_DIR", tmp_path / "elsewhere")  # no key here
        assert main(["terms", "accept", "--version", "1"]) == 1
        err = capsys.readouterr().err
        assert "said only with this machine's control key" in err and "its --home" in err
        assert r.app.settings.get("setup") is None

        admin = token(r, "admin")
        held_key = {KEY_HEADER: key, "Authorization": f"Bearer {admin}"}
        status, out = r.call("POST", "/api/v1/terms/accept", {**shown, "via": "cli"}, held_key)
        assert (status, out["code"]) == (403, "scope")  # judged by the token
        assert r.app.settings.get("setup") is None

        status, v = r.call("POST", "/api/v1/terms/accept", shown, {KEY_HEADER: key})
        assert status == 200 and v["via"] == "api", v
        kept = r.app.settings.get("setup")["terms"]
        assert kept["via"] == "api" and kept.get("token") is None

        monkeypatch.setattr(control, "DATA_DIR", there / "data")  # run in Wavescribe's folder
        assert main(["terms", "accept", "--version", "1"]) == 0
        assert r.app.settings.get("setup")["terms"]["via"] == "cli"
        wait_for(lambda: audited(caplog, "POST /api/v1/terms/accept 200", "token=cli", "act=terms"))
    finally:
        held.release()
        r.close()


def test_a_refusal_of_scope_is_said_in_the_servers_words(monkeypatch, capsys) -> None:
    """Only a refusal for want of the control key turns into where to run the command; a
    refusal of `scope` keeps the server's own sentence."""
    from wavescribe.agent import terms_cli
    from wavescribe.agent.client import Refused

    def refuse(code: str | None):
        def ask(*_a, **_k):
            raise Refused(403, "the server's own sentence", code)

        return ask

    view = {"version": "1", "sha256": "0" * 64}
    monkeypatch.setattr(terms_cli, "ask", refuse("scope"))
    with pytest.raises(Refused) as said:
        terms_cli._accept(object(), view, "cli")
    assert not isinstance(said.value, terms_cli.KeyRefused)
    assert said.value.message == "the server's own sentence"

    monkeypatch.setattr(terms_cli, "ask", refuse(None))
    with pytest.raises(terms_cli.KeyRefused) as said:
        terms_cli._accept(object(), view, "cli")
    assert said.value.message.startswith("the control key didn't match")


def test_a_person_at_a_terminal_is_asked(
    docs: Path, gate, tmp_path: Path, capsys, monkeypatch
) -> None:
    terms.bind(None)
    h = tmp_path / "h"
    h.mkdir()
    monkeypatch.setattr(terms_cli, "interactive", lambda: True)
    # Once accepted, listen would go on to its own work (and its logging): it stops there.
    monkeypatch.setattr(cli, "cmd_listen", lambda args: 0)
    answers = iter(["", "y"])
    monkeypatch.setattr(builtins, "input", lambda prompt: (print(prompt), next(answers))[1])
    assert main(["--home", str(h), "listen", "a"]) == 1  # Enter is no
    out = capsys.readouterr().out
    assert out.startswith("Before you start: Wavescribe's terms of use, version 1.")
    assert "- Wavescribe runs on your computer." in out and "The full terms: " in out
    assert "do you accept them? [y/N]" in out and "Not accepted: nothing was started." in out
    assert not (h / "config" / "ui.toml").exists()

    assert main(["--home", str(h), "listen", "a"]) == 0  # y: accepted, then listen goes on
    assert "Accepted version 1." in capsys.readouterr().out
    saved = tomllib.loads((h / "config" / "ui.toml").read_text())["setup"]["terms"]
    assert saved["via"] == "cli"


def test_the_page_says_what_keeps_running_in_the_servers_own_words() -> None:
    """The page's line while a newer text waits starts with the server's sentence, word for
    word, and neither says how long reading takes."""
    page = (Path(__file__).parents[2] / "frontend" / "src" / "terms" / "words.ts").read_text(
        "utf-8"
    )
    assert re.search(rf'carriesOn:\s*"{re.escape(terms.KEEP_RUNNING)} ', page)
    rec = {"version": "1", "sha256": "x", "accepted_at": 1, "via": "page", "token": None}
    assert terms.needed_words(rec).endswith(terms.KEEP_RUNNING)
    assert "three minutes" not in page and "carries on" not in terms.needed_words(rec)


def test_before_any_acceptance_nothing_goes_online_or_listens(
    docs: Path, gate, tmp_path: Path, monkeypatch
) -> None:
    """On a home where no version was ever accepted, nothing reaches out (the station
    directory, the model hub, a playlist's or a stream's address, another Wavescribe) and no
    receiver listens (the ear, a scan, a look around, a waterfall), whichever way it is asked:
    the page, the API (and so its tools), or the service itself. The directory saved here and
    the settings stay open. What an older acceptance covers carries on, as before."""
    from tests.support.v1 import call, token
    from wavescribe.catalog import models as model_hub
    from wavescribe.catalog import stations as directory
    from wavescribe.sources import sdr

    def online(*_a, **_k):
        raise AssertionError("went online before the terms of use were accepted")

    for module, name in (
        (directory, "search_online"),
        (directory, "refresh_snapshot"),
        (directory, "fetch_playlist"),
        (directory, "probe_stream"),
        (model_hub, "search_hf"),
        (model_hub, "model_at"),
        (sdr, "shared_device"),
    ):
        monkeypatch.setattr(module, name, online)
    monkeypatch.setattr("urllib.request.urlopen", online)
    receiver = {"id": "rx", "serial": "SIM00001", "center_mhz": 100.0, "gain_db": 30}
    r = Running(make_app(tmp_path, stations={**BASE, "device": [receiver]}))
    try:
        app = r.app
        refused = (
            ("GET", "/api/v1/catalog/stations?q=x&online=true", None),  # as the page asks
            ("POST", "/api/v1/catalog/stations/refresh", None),
            ("GET", "/api/v1/catalog/models?q=whisper", None),
            (
                "POST",
                "/api/v1/catalog/models",
                {"model": {"repo": "a/b", "sha": "0" * 40}, "capability": "asr"},
            ),
            ("POST", "/api/v1/playlist", {"url": "http://example.org/a.m3u"}),
            ("POST", "/api/v1/probe", {"url": "http://example.org/a"}),
            ("POST", "/api/v1/remote/probe", {"url": "http://example.org"}),
            ("POST", "/api/manage/ear", {"mhz": 156.8}),
            ("POST", "/api/v1/radio/ear/scan", {"freqs_mhz": [446.00625]}),
            ("POST", "/api/v1/rules/suggest", {"terms": ["fire"], "languages": ["en"]}),
        )
        for method, path, body in refused:
            status, out = r.call(method, path, body)
            assert (status, out.get("code")) == (409, "terms"), (path, out)
        control, admin = token(r, "control"), token(r, "admin")
        for method, path, tok, body in (
            ("GET", "/catalog/stations?q=x&online=1", control, None),
            ("POST", "/catalog/stations/refresh", control, {}),
            ("POST", "/probe", control, {"url": "http://example.org/a"}),
            ("POST", "/remote/probe", control, {"url": "http://example.org"}),
            ("POST", "/radio/scan", control, {"device": "rx"}),
            ("POST", "/radio/look", control, {}),
            ("POST", "/radio/ear", control, {"mhz": 100.0}),  # broadcast: given to it
            ("GET", "/catalog/models?q=whisper", control, None),
            (
                "POST",
                "/catalog/models",
                admin,
                {"model": {"repo": "a/b", "sha": "0" * 40}, "capability": "asr"},
            ),
        ):
            status, out, _ = call(r, method, path, tok, body)
            assert (status, out.get("code")) == (409, "terms"), (path, out)
        for start in (app.radio.start_scan, app.radio.start_look):  # however it is asked
            with pytest.raises(terms.TermsNeeded):
                start({})
        status, out = r.call("GET", "/api/manage/radio/receivers/rx/waterfall")
        assert status == 200 and not out["viewing"] and out["rows"] == []  # nothing opened
        # What another Wavescribe pushes waits at the sender.
        monkeypatch.setattr(feed, "grant", lambda h, q, scope: feed.Grant("t1"))
        status, out = r.call("POST", "/feed/v1/ingest", {"type": "batch", "events": []})
        assert (status, out["code"]) == (409, "terms")
        # Open: what stays on this Mac.
        status, out = r.call("GET", "/api/v1/catalog/stations?q=x")
        assert status == 200 and out["source"] in ("snapshot", "none")
        status, out = r.call("POST", "/api/v1/playlist", {"text": "#EXTM3U\nhttp://a/b\n"})
        assert status == 200 and out["entries"][0]["url"] == "http://a/b"

        # An older version accepted: what was set up under it carries on, as before.
        app.settings.update(
            lambda d: d.setdefault("setup", {}).update(
                terms={"version": "0", "sha256": "old", "accepted_at": 1, "via": "page"}
            )
        )
        assert terms.terms_needed("receiver", carrying_on=True) is None
        assert terms.terms_needed("receiver") is not None  # new starts on the page still ask
    finally:
        r.close()
