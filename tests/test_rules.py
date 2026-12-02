# SPDX-License-Identifier: Apache-2.0
import codecs
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import wavescribe
from wavescribe.alerts import load_alerts
from wavescribe.rules import RuleSet
from wavescribe.rules.text import Matcher, fold


def spans(term: str, text: str, language: str = "pt-PT") -> list[str]:
    return [text[a:b] for a, b in Matcher(language).find(term, text)]


def test_matching_ignores_case_and_accents_and_matches_plurals() -> None:
    text = "INUNDAÇÕES em vários bairros; a protecao civil pede calma."
    assert spans("inundação", text) == ["INUNDAÇÕES"]
    assert spans("Proteção Civil", text) == ["protecao civil"]
    assert fold("Proteção Civil") == "protecao civil"


def test_matching_respects_word_boundaries() -> None:
    # bandwatch's lesson: substring matching made "freq" match inside "centerfreq".
    assert spans("água", "Vamos aguardar pela decisão.") == []
    assert spans("ataque", "O contra-ataque falhou.") == ["ataque"]
    assert spans("cheia", "A sala estava cheia de gente; cheias no Tejo.") == ["cheia", "cheias"]


def test_acronyms_match_exactly() -> None:
    text = "A REN confirmou. A renda subiu. Ren é um nome."
    assert spans("REN", text) == ["REN"]


def test_phrases_match_word_by_word() -> None:
    text = "Há falta de água na cidade, e falta  de  águas noutra."
    assert spans("falta de água", text) == ["falta de água", "falta  de  águas"]
    assert spans("falta de água", "falta de luz e água") == []


def test_languages_without_a_stemmer_match_whole_folded_words() -> None:
    assert Matcher("xx")._stem is None
    assert spans("Pëtrol", "petrol shortage", "xx") == ["petrol"]
    assert spans("petrol", "petrols", "xx") == []


def test_scripts_without_spaces_match_substrings() -> None:
    assert spans("停電", "東京で停電が発生", "ja") == ["停電"]


def test_marks_that_are_part_of_a_word_are_kept() -> None:
    # A Japanese voicing mark: gas is not dregs. Half-width kana still match.
    assert spans("ガス", "ｶﾞｽ漏れ、ガス漏れ。カスではない", "ja") == ["ｶﾞｽ", "ガス"]
    # A Thai tone mark: น้ำ (water) is not นำ (to lead). ำ folds into two characters, and
    # the spans still land on the words as written.
    text = "ประกาศด่วน น้ำท่วมสูง น้ำท่วมถนน"
    assert spans("น้ำท่วม", text, "th") == ["น้ำท่วม", "น้ำท่วม"]
    assert spans("นำ", text, "th") == []
    # Devanagari and Bengali vowel signs belong to their word: वन (forest) is not inside
    # चेतावनी (warning), কম (less) not inside ভূমিকম্প (earthquake), and highlights are whole.
    assert spans("वन", "बाढ़ की चेतावनी", "hi") == []
    assert spans("चेतावनी", "बाढ़ की चेतावनी", "hi") == ["चेतावनी"]
    assert spans("কম", "ভূমিকম্পের সতর্কতা", "bn") == []
    # Where marks are optional they still fold away: Arabic vowel points, written or not.
    assert spans("مدرسة", "هذه مَدْرَسَة قريبة", "ar") == ["مَدْرَسَة"]


def pack(tmp_path: Path) -> Path:
    d = tmp_path / "keywords"
    d.mkdir()
    (d / "pt.toml").write_text(
        'language = "pt"\n[topics]\nwater = ["corte de água", "sem água"]\n'
        'conflict = ["sabotagem"]\n[places]\nlocal = ["Vila Nova"]\n'
    )
    return d


RULES = {
    "rule": [
        {"id": "water", "topics": ["water"], "near": ["local"], "severity": "high"},
        {"id": "conflict", "topics": ["conflict"], "severity": "medium"},
    ]
}


def test_near_a_local_place_raises_the_severity(tmp_path: Path) -> None:
    rules = RuleSet.load(RULES, [pack(tmp_path)])
    [far] = rules.evaluate("Corte de água em Lisboa amanhã.", "pt-PT")
    [near] = rules.evaluate("Corte de água em Vila Nova amanhã.", "pt-PT")
    assert (far.rule_id, far.severity, far.places) == ("water", "high", [])
    assert (near.severity, near.places) == ("critical", ["Vila Nova"])
    text = "Corte de água em Vila Nova amanhã."
    assert [text[a:b] for a, b in near.spans] == ["Corte de água", "Vila Nova"]


def test_text_heard_as_another_language_never_alarms(tmp_path: Path) -> None:
    # Parakeet sometimes answers in English, and "sabotage" stems like "sabotagem".
    rules = RuleSet.load(RULES, [pack(tmp_path)])
    [hit] = rules.evaluate("Nuclear sabotagem.", "pt-PT", flags=("lang:en",))
    assert (hit.severity, hit.capped) == ("low", "lang:en")


def test_stations_without_a_pack_get_no_keyword_hits(tmp_path: Path) -> None:
    rules = RuleSet.load(RULES, [pack(tmp_path)])
    assert rules.evaluate("Corte de água", "es-ES") == []
    assert rules.evaluate("Corte de água", "pt-BR")  # packs are per primary language


def test_real_pack_wins_over_its_example(tmp_path: Path) -> None:
    d = pack(tmp_path)
    (d / "pt.example.toml").write_text('language = "pt"\n[topics]\nwater = ["chuva"]\n')
    rules = RuleSet.load(RULES, [d])
    assert rules.evaluate("Corte de água", "pt-PT") and not rules.evaluate("chuva", "pt-PT")


def test_exact_terms_skip_stemming() -> None:
    # Why "=" exists: Snowball stems Portuguese "tornado" like "torna" ("becomes").
    assert spans("tornado", "A situação torna-se difícil.") == ["torna"]
    text = "O tornado levou telhados. A crise tinha tornado tudo difícil."
    assert spans("=o tornado", text) == ["O tornado"]
    assert spans("=água", "As águias ganharam. ÁGUA da torneira, águas.") == ["ÁGUA"]
    assert spans("=agua", "Sem água.") == ["água"]  # case and accents still don't matter


def tracked_example(tmp_path: Path):
    """The tracked example rules and pack (not a private pack that may sit next to them)."""
    kw = tmp_path / "tracked"
    kw.mkdir()
    shutil.copy("config/keywords/pt.example.toml", kw / "pt.example.toml")
    return load_alerts(Path("config/alerts.example.toml"), kw)


def test_words_joined_by_a_hyphen_match_only_joined_or_as_one_word() -> None:
    """Apart they can be other words: "E-Redes" (a company) is "e redes" ("and networks")."""
    text = "Na E-Redes; a luz e redes móveis falharam; a eredes respondeu; E\u2011Redes também."
    assert spans("E-Redes", text) == ["E-Redes", "eredes", "E\u2011Redes"]
    assert spans("=E-Redes", text) == ["E-Redes", "eredes", "E\u2011Redes"]
    assert spans("corte de energia", "corte-de-energia") == ["corte-de-energia"]  # spaces: any


def test_the_shipped_pack_tells_a_tap_from_a_turner(tmp_path: Path) -> None:
    rules = tracked_example(tmp_path).rules
    assert rules.evaluate("A torneira está seca.", "pt-PT")
    assert rules.evaluate("Torneiras secas no bairro.", "pt-PT")
    assert not rules.evaluate("O torneiro mecânico ganhou o prémio.", "pt-PT")


def test_tracked_examples_load_and_match(tmp_path: Path) -> None:
    config = tracked_example(tmp_path)
    hits = config.rules.evaluate("Foi declarada situação de calamidade em todo o país.", "pt-PT")
    assert [(h.rule_id, h.severity) for h in hits] == [("civil-protection", "critical")]
    # Named in everyday news: stored, and raised only near home.
    hits = config.rules.evaluate("A Proteção Civil pede a evacuação das casas.", "pt-PT")
    assert [(h.rule_id, h.severity) for h in hits] == [("civil-protection-mention", "low")]
    hits = config.rules.evaluate("A Proteção Civil evacua casas na Vila Exemplo.", "pt-PT")
    assert [(h.rule_id, h.severity) for h in hits] == [("civil-protection-mention", "medium")]
    text = "A A1 continua cortada nos dois sentidos."
    [hit] = config.rules.evaluate(text, "pt-PT")
    assert (hit.rule_id, hit.severity) == ("motorway-closed", "low")
    assert hit.terms == ["A1 continua cortada"]
    assert config.rules.evaluate("A A1 está aberta. A ponte foi cortada.", "pt-PT") == []
    # No language is picked for the person: notifications keep the words as said until
    # notify_language is chosen, and the example speaks none.
    assert config.languages_for("critical", "pt-PT") == []
    assert config.languages_for("low", "pt-PT") == []
    [silent] = config.rules.station_rules
    assert (silent.id, silent.kind, silent.after_s, silent.level_db) == (
        "station-silent",
        "silence",
        300,
        -50,
    )


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        # A bare string would be read letter by letter: "o" matches most Portuguese sentences.
        ({"terms": {"pt": "fogo"}}, 'rule fire: terms.pt must be a list of strings, e.g. ["fogo"]'),
        ({"terms": ["fogo"]}, "rule fire: terms must be a table of lists, e.g. { pt = "),
        ({"terms": {"pt": ["fogo", 7]}}, "rule fire: terms.pt must be a list of strings"),
        ({"topics": "water"}, 'rule fire: topics must be a list of strings, e.g. ["water"]'),
        ({"topics": ["water"], "near": "local"}, "rule fire: near must be a list of strings"),
        ({"topics": ["water"], "stations": "tsf"}, "rule fire: stations must be a list of strings"),
        ({"topics": ["water"], "min_mentions": "two"}, "rule fire: min_mentions must be a whole"),
        ({"topics": ["water"], "min_mentions": True}, "rule fire: min_mentions must be a whole"),
        ({"topics": ["water"], "verify": "no"}, "rule fire: verify must be true or false"),
        ({"kind": "llm", "prompt": ["leave the area"]}, "rule fire: prompt must be text"),
    ],
)
def test_rule_values_of_the_wrong_shape_are_refused(tmp_path: Path, rule: dict, message: str):
    from wavescribe.alerts import parse_alerts
    from wavescribe.config import ConfigError

    path = Path("config/alerts.toml")
    with pytest.raises(ConfigError) as error:
        parse_alerts({"rule": [{"id": "fire", **rule}]}, path, pack(tmp_path))
    assert str(error.value).startswith(f"{path}: {message}")


def test_a_keyword_pack_of_the_wrong_shape_names_its_file(tmp_path: Path) -> None:
    d = pack(tmp_path)
    (d / "es.toml").write_text('language = "es"\n[topics]\nwater = "corte de agua"\n')
    with pytest.raises(ValueError, match=r"es\.toml: topics\.water must be a list of strings"):
        RuleSet.load(RULES, [d])
    (d / "es.toml").write_text('[topics]\nwater = ["corte de agua"]\n')
    with pytest.raises(ValueError, match=r"es\.toml: needs its language, e.g. language = \"pt\""):
        RuleSet.load(RULES, [d])


def test_a_keyword_pack_is_read_as_utf_8_whatever_the_systems_default(tmp_path: Path) -> None:
    pack_file = tmp_path / "pt.toml"
    pack_file.write_text(
        'language = "pt"\n[topics]\nwater = ["corte de água"]\n[places]\nlocal = ["Évora"]\n',
        encoding="utf-8",
    )
    # A fresh interpreter whose default text encoding isn't UTF-8 (the "C" locale with the
    # UTF-8 mode off), as on a machine set up in another language.
    load = (
        "import json, locale, sys; from pathlib import Path; from wavescribe.rules import "
        "KeywordPack; p = KeywordPack.load(Path(sys.argv[1])); print(json.dumps("
        "{'encoding': locale.getpreferredencoding(False), 'topics': p.topics, "
        "'places': p.places}))"
    )
    src = Path(wavescribe.__file__).parents[1]
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0"}
    env |= {"PYTHONCOERCECLOCALE": "0", "PYTHONPATH": str(src)}
    done = subprocess.run(
        [sys.executable, "-c", load, str(pack_file)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    if codecs.lookup(got["encoding"]).name == "utf-8":
        pytest.skip("this system's default text encoding can't be set to another")
    assert got["topics"] == {"water": ["corte de água"]}
    assert got["places"] == {"local": ["Évora"]}


def regex_rules(tmp_path: Path, *patterns: str, **extra) -> RuleSet:
    rule = {"id": "roads", "severity": "medium", "regex": list(patterns), **extra}
    return RuleSet.load({"rule": [rule]}, [pack(tmp_path)])


def test_regex_rules_match_ignoring_case_and_mark_what_they_matched(tmp_path: Path) -> None:
    rules = regex_rules(tmp_path, r"\b[AN]-\d{1,3}\b", r"carretera cortada")
    text = "Atención: CARRETERA CORTADA en la a-7 y en la N-340 por la nieve."
    [hit] = rules.evaluate(text, "es-ES")  # no Spanish pack: regexes need none
    assert (hit.rule_id, hit.severity) == ("roads", "medium")
    assert [text[a:b] for a, b in hit.spans] == ["CARRETERA CORTADA", "a-7", "N-340"]
    assert hit.terms == ["a-7", "N-340", "CARRETERA CORTADA"]  # what was said, not the pattern
    assert rules.evaluate("La A-7000 sigue abierta.", "es-ES") == []


def test_regex_rules_work_in_scripts_without_spaces(tmp_path: Path) -> None:
    rules = regex_rules(tmp_path, r"停電|断水", r"\d+号線")
    text = "東京で停電が発生、3号線は運休"
    [hit] = rules.evaluate(text, "ja-JP")
    assert [text[a:b] for a, b in hit.spans] == ["停電", "3号線"]


def test_regex_rules_keep_to_their_stations_and_one_utterance(tmp_path: Path) -> None:
    from wavescribe.rules import REGEX_TEXT_CHARS

    rules = regex_rules(tmp_path, r"\bsturm\b", stations=["b"])
    assert rules.evaluate("Sturm über Hamburg", "de-DE", station="a") == []
    assert rules.evaluate("Sturm über Hamburg", "de-DE", station="b")
    late = "x" * REGEX_TEXT_CHARS + " Sturm"
    assert rules.evaluate(late, "de-DE", station="b") == []  # only an utterance's worth is read


class Working:
    """A regex that spends ``cpu_s`` matching after waiting ``wait_s``, as a thread waits for
    the CPU on a loaded machine: time passes on the clock while it does nothing."""

    pattern = "slow"

    def __init__(self, *, cpu_s: float = 0.0, wait_s: float = 0.0) -> None:
        self.cpu_s, self.wait_s = cpu_s, wait_s

    def finditer(self, text: str, pos: int, endpos: int):
        import time

        time.sleep(self.wait_s)
        end = time.thread_time() + self.cpu_s
        while time.thread_time() < end:
            pass
        return iter(())


def test_a_regex_is_named_as_slow_for_the_cpu_it_takes_not_for_waiting(tmp_path, caplog):
    # Seen in testing: the example regex was named as slow (139 ms) on a loaded machine. Its
    # thread was waiting for the CPU; matching took a few microseconds.
    rules = regex_rules(tmp_path, "x")
    with caplog.at_level("WARNING", logger="wavescribe.rules"):
        rules._search("roads", Working(wait_s=0.2), "A1 cortada")
        assert caplog.records == []
        rules._search("roads", Working(cpu_s=0.08), "A1 cortada")
    [warning] = caplog.records
    assert "rule roads: regex 'slow' took" in warning.getMessage()


def test_keyword_packs_are_found_beside_an_alerts_file_kept_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Run outside the repo folder with --alerts, every topic was "in no keyword pack": the
    packs were looked for in config/keywords under the working folder, not beside the file.
    The pack beside it takes the shipped one's place for its own language only."""
    cfg, elsewhere = tmp_path / "cfg", tmp_path / "elsewhere"
    (cfg / "keywords").mkdir(parents=True)
    elsewhere.mkdir()
    shutil.copy("config/alerts.example.toml", cfg / "alerts.toml")
    (cfg / "keywords" / "pt.toml").write_text(
        'language = "pt"\n[topics]\nwater = ["torneira seca"]\n', encoding="utf-8"
    )
    monkeypatch.chdir(elsewhere)
    with caplog.at_level("WARNING", logger="wavescribe.alerts"):
        alerts = load_alerts(cfg / "alerts.toml")
    pt = alerts.rules.pack_for("pt-PT")
    assert pt is not None and pt.topics == {"water": ("torneira seca",)}
    assert {"de", "en", "es", "uk"} <= set(alerts.rules.packs)  # the shipped packs of the others
    assert caplog.records == []


def test_topics_in_no_pack_are_said_once_with_where_the_packs_were_looked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    shutil.copy("config/alerts.example.toml", tmp_path / "alerts.toml")
    monkeypatch.chdir(tmp_path)  # no config/keywords here either
    monkeypatch.setattr("wavescribe.alerts.packaged", lambda _name: None)  # nor shipped ones
    monkeypatch.setattr("wavescribe.alerts._SAID_MISSING", set())
    with caplog.at_level("WARNING", logger="wavescribe.alerts"):
        alerts = load_alerts(tmp_path / "alerts.toml")
    assert alerts.rules.packs == {}
    [said] = [r.getMessage() for r in caplog.records]
    assert said.startswith(
        f"no keyword pack in {tmp_path / 'keywords'} or config/keywords has the topics of 10 "
        "alert rules, so they match nothing: civil_protection, "
    )
    caplog.clear()  # the page reloads the file on every rule saved: said once a run, not each
    with caplog.at_level("WARNING", logger="wavescribe.alerts"):
        load_alerts(tmp_path / "alerts.toml")
    assert caplog.records == []


def test_the_example_regexes_cost_next_to_nothing(tmp_path: Path) -> None:
    import time

    from wavescribe.rules import REGEX_TEXT_CHARS, SLOW_REGEX_MS

    alerts = load_alerts(Path("config/alerts.example.toml"), keywords_dir=pack(tmp_path))
    patterns = [p for r in alerts.rules.rules for p in r.regex]
    assert patterns
    # Long utterances that nearly match all along: motorway names, no closure word after them.
    near = ("Na A1, na A 25 e na A3 o trânsito segue. " * 40)[:REGEX_TEXT_CHARS]
    for pattern in patterns:
        t0 = time.thread_time()
        for _ in range(10):
            list(pattern.finditer(near, 0, REGEX_TEXT_CHARS))
        assert (time.thread_time() - t0) / 10 * 1000 < SLOW_REGEX_MS / 50, pattern.pattern


@pytest.mark.parametrize(
    ("patterns", "message"),
    [
        (["(unclosed"], r"regex '\(unclosed' isn't a valid regular expression \(missing \)"),
        (["(a+)+b"], r"regex '\(a\+\)\+b' repeats a group that itself repeats"),
        ([r"(\w+\s?)*!"], "repeats a group that itself repeats"),
        ([r"(?:x|y+)*z"], "repeats a group that itself repeats"),
        (["(a*?b)+"], "repeats a group that itself repeats"),
        (["a*"], "matches empty text, so it would match every utterance"),
        (["x" * 201], "is longer than 200 characters"),
        ([f"w{i}" for i in range(21)], "at most 20 regular expressions in one rule"),
        ("storm", r'regex must be a list of strings, e.g. \["storm"\]'),
    ],
)
def test_a_bad_regex_is_refused_at_load_naming_its_rule(
    tmp_path: Path, patterns, message: str
) -> None:
    from wavescribe.alerts import parse_alerts
    from wavescribe.config import ConfigError

    rule = {"id": "storm", "severity": "high", "regex": patterns}
    with pytest.raises(ConfigError, match=rf"^alerts\.toml: rule storm: .*{message}"):
        parse_alerts({"rule": [rule]}, Path("alerts.toml"), pack(tmp_path))


@pytest.mark.parametrize(
    "pattern",
    [r"(?>a+)+b", r"(a+)++b", r"(\d{3})+", r"(?:ab)+", r"\d+\s*km", r"[a+]+", r"(red|blue)? sky"],
)
def test_repeats_that_cannot_backtrack_are_allowed(tmp_path: Path, pattern: str) -> None:
    assert regex_rules(tmp_path, pattern).rules[0].regex[0].pattern == pattern


def test_a_rule_matches_only_the_languages_it_has_words_for(tmp_path: Path) -> None:
    """Settings -> Alerts says which languages each rule can match: a keyword rule only those it
    has words for (its own and its topics' in the packs); a pattern or a rule in words any."""
    raw = {
        "rule": [
            *RULES["rule"],
            {
                "id": "bridge",
                "topics": ["water"],
                "terms": {"fr-FR": ["pont fermé"]},
                "severity": "low",
            },
            {"id": "nowhere", "topics": ["fire"], "severity": "low"},  # no pack lists it
            {"id": "code", "regex": ["\\bP-?\\d{3}\\b"], "severity": "low"},
            {"id": "words", "kind": "llm", "prompt": "A road is closed.", "severity": "low"},
        ]
    }
    rules = RuleSet.load(raw, [pack(tmp_path)])
    said = {r.id: rules.languages(r) for r in [*rules.rules, *rules.llm_rules]}
    assert said == {
        "water": ["pt"],
        "conflict": ["pt"],
        "bridge": ["fr", "pt"],
        "nowhere": [],
        "code": None,
        "words": None,
    }


def test_station_languages_no_keyword_rule_covers(tmp_path: Path) -> None:
    raw = {
        "rule": [
            *RULES["rule"],
            {
                "id": "only-c",
                "terms": {"en": ["road closed"]},
                "stations": ["c"],
                "severity": "low",
            },
        ]
    }
    packs = pack(tmp_path)
    rules = RuleSet.load(raw, [packs])
    heard = [("a", "pt-PT"), ("b", "fr-FR"), ("c", "en-GB"), ("d", "en"), ("e", "fr")]
    assert rules.uncovered(heard) == {"fr": ["b", "e"], "en": ["d"]}
    assert RuleSet.load({"rule": []}, [packs]).uncovered([("a", "pt")]) == {"pt": ["a"]}
