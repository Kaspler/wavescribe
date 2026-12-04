# SPDX-License-Identifier: Apache-2.0
"""`wavescribe alerts check` answers with the rules the server runs, the page's included, and
`alerts cap` names stations as the server's CAP document does."""

import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.support.kept import alert_on
from tests.support.pipeline import result
from wavescribe.cli import main
from wavescribe.platform import mac
from wavescribe.store import Store


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config" / "keywords").mkdir(parents=True)
    (tmp_path / "config" / "keywords" / "pt.toml").write_text(
        'language = "pt"\n[topics]\nwater = ["corte de água"]\n', encoding="utf-8"
    )
    (tmp_path / "config" / "alerts.toml").write_text(
        '[[rule]]\nid = "water"\ntopics = ["water"]\nseverity = "medium"\n', encoding="utf-8"
    )
    return tmp_path


def test_alerts_check_uses_the_rules_made_on_the_page(project: Path, capsys) -> None:
    (project / "config" / "ui.toml").write_text(
        '[[alerts.rule]]\nid = "bridge"\nseverity = "high"\n'
        '[alerts.rule.terms]\nes = ["puente cerrado"]\n'
        '[alerts]\ndisabled_rules = ["water"]\n',
        encoding="utf-8",
    )
    assert main(["alerts", "check", "--language", "es", "El", "puente", "cerrado", "hoy"]) == 0
    out = capsys.readouterr()
    assert "bridge" in out.out and "[puente cerrado]" in out.out
    assert "pack" not in out.err  # no word about topic lists when a rule matched
    # A file rule switched off on the page is off here too.
    assert main(["alerts", "check", "--language", "pt", "Corte de água amanhã"]) == 1
    assert "no rule matches" in capsys.readouterr().err


def test_alerts_check_says_plainly_when_a_language_has_no_topic_words(
    project: Path, capsys
) -> None:
    assert main(["alerts", "check", "--language", "sv", "Vattnet", "stängs", "av"]) == 1
    err = capsys.readouterr().err
    assert "no rule matches" in err and "Swedish" in err and "config/keywords/sv.toml" in err


def test_listen_counts_every_kind_of_rule_as_serve_does(project: Path, capsys) -> None:
    import argparse

    from wavescribe.cli import open_alerter

    with (project / "config" / "alerts.toml").open("a", encoding="utf-8") as f:
        f.write(
            '[[rule]]\nid = "leave"\nkind = "llm"\nprompt = "people are told to leave"\n'
            '[[rule]]\nid = "quiet"\nkind = "silence"\nafter_minutes = 5\n'
        )
    args = argparse.Namespace(no_alerts=False, alerts=None)
    alerter = open_alerter(args, {}, None)
    assert alerter is not None
    try:
        err = capsys.readouterr().err
        assert "# alerts: 1 keyword, 1 LLM and 1 station rules (" in err
        assert "LLM rules are checked under serve only" in err  # listen runs no LLM for them
    finally:
        alerter.close()


def test_check_and_replay_read_the_page_settings_serve_was_given(project: Path, capsys) -> None:
    """serve --settings elsewhere: check and replay take the same option, so they answer with
    that page's rules, not the default file's."""
    from tests.support.pipeline import result
    from wavescribe.store import Store

    elsewhere = project / "other-ui.toml"
    elsewhere.write_text(
        '[[alerts.rule]]\nid = "bridge"\nseverity = "high"\n'
        '[alerts.rule.terms]\nes = ["puente cerrado"]\n',
        encoding="utf-8",
    )
    said = ["alerts", "check", "--language", "es", "El puente cerrado"]
    assert main(said) == 1  # config/ui.toml has no such rule
    assert main([*said, "--settings", str(elsewhere)]) == 0
    assert "bridge" in capsys.readouterr().out

    (project / "data").mkdir()
    store = Store(project / "data" / "wavescribe.db")
    store.add_transcript(result("a", "El puente cerrado hasta mañana", 1000.0, lang="es"))
    store.close()
    capsys.readouterr()
    assert main(["alerts", "replay", "--settings", str(elsewhere)]) == 0
    assert "1 high" in capsys.readouterr().out


def test_replay_says_what_its_rate_counts() -> None:
    from wavescribe.cli import _announced_per_day

    actions = {"high": ("notify", "speak:en", "log"), "medium": ("notify",), "low": ("log",)}
    by_severity = {"critical": 0, "high": 2, "medium": 1, "low": 5}
    said = _announced_per_day(actions, by_severity, 24 / 6)
    assert said == "announced: 12.0 alerts a day (high, medium); only logged: low"
    assert "[" not in said


def test_alerts_check_refuses_a_key_the_file_does_not_take(project: Path, capsys) -> None:
    alerts = project / "config" / "alerts.toml"
    rule = '[[rule]]\nid = "water"\ntopics = ["water"]\n'
    for text, said in (
        (rule + "min_mention = 3\n", "rule water: unknown keys ['min_mention']; a keyword rule"),
        (rule + '[delivery]\nnotfy_language = "en"\n', "[delivery]: unknown keys ['notfy_"),
        (
            rule + '[speak.en]\nvoice = "Daniel"\nfallback = "Attention."\nintros = "Hear:"\n',
            "[speak.en]: unknown keys ['intros']",
        ),
        (rule + "[digest]\nevery_minuts = 30\n", "[digest]: unknown keys ['every_minuts']"),
        (rule + '[[rule]]\nid = "quiet"\nkind = "silense"\n', "rule quiet: kind is keyword, llm"),
    ):
        alerts.write_text(text, encoding="utf-8")
        assert main(["alerts", "check", "--language", "pt", "Corte de água amanhã"]) == 1
        out = capsys.readouterr()
        assert out.out == "" and out.err.startswith("wavescribe: config/alerts.toml"), out.err
        assert said in out.err
    # A rule the page keeps is checked the same way, whoever wrote it there.
    alerts.write_text(rule, encoding="utf-8")
    (project / "config" / "ui.toml").write_text(
        '[[alerts.rule]]\nid = "bridge"\nterms = { es = ["puente cerrado"] }\nseverty = "high"\n',
        encoding="utf-8",
    )
    assert main(["alerts", "check", "--language", "pt", "Corte de água amanhã"]) == 1
    assert "rule bridge: unknown keys ['severty']" in capsys.readouterr().err


def test_alerts_cap_names_the_station_as_the_server_does(project: Path, capsys) -> None:
    (project / "config" / "stations.toml").write_text(
        '[[station]]\nid = "a"\nname = "Rádio A"\nlanguage = "pt-PT"\n'
        'stream = "http://example.test/a"\n',
        encoding="utf-8",
    )
    store = Store(project / "data" / "wavescribe.db")
    seg = store.add_transcript(result("a", "Corte de água amanhã", time.time() - 60))
    alert_on(store, "a", "Corte de água amanhã", seg, ["broadcast"])
    [alert] = store.alerts()
    store.close()

    assert main(["alerts", "cap", str(alert["id"])]) == 0
    info = ET.fromstring(capsys.readouterr().out).find("{urn:oasis:names:tc:emergency:cap:1.2}info")
    said = {el.tag.split("}")[1]: el.text for el in info}
    assert said["senderName"].endswith(": Rádio A")
    assert said["headline"] == "water: Rádio A"


def test_replay_raises_nothing_and_changes_nothing_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``alerts replay`` reads everything kept and says what the rules would raise: no alert is
    stored, none is notified or spoken, and what was kept stays as it was."""

    def acted(*_a, **_k):
        raise AssertionError("a replay notified, spoke or played")

    for name in ("notify", "play", "speak", "speak_until"):
        monkeypatch.setattr(mac, name, acted)
    db = project / "data" / "wavescribe.db"
    db.parent.mkdir()
    store = Store(db)
    for t in (1000.0, 1100.0):
        store.add_transcript(result("a", "Corte de água amanhã", t, lang="pt-PT"))
    before = store.counts()
    store.close()
    assert main(["alerts", "replay"]) == 0
    out = capsys.readouterr().out
    assert "alerts: 1 medium\n" in out and " hits 2 " in out  # a story said twice: one alert
    store = Store(db)
    try:
        assert store.alerts() == []
        assert store.counts() == before
    finally:
        store.close()
