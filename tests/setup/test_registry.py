# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.fetch import Setup
from tests.support.fetch import setup as setup  # a fixture
from tests.support.serve import serve_env
from wavescribe.home import PATH_VARS
from wavescribe.registry import ModelEntry, ModelError, ModelRegistry, parse_entry


def entry(mid: str, languages: tuple[str, ...], source: str = "url:https://x/m.bin") -> ModelEntry:
    return ModelEntry(mid, "asr", "fake", source, "u", "MIT", "u", "default", False, languages, "")


def test_language_matching() -> None:
    e = entry("m", ("pt", "es-ES"))
    assert e.supports("pt-PT") and e.supports("pt-BR") and e.supports("PT")
    assert e.supports("es-ES") and not e.supports("es-MX")
    assert not e.supports("uk")
    assert entry("any", ("*",)).supports("zu")


def test_resolve_takes_first_installed_model_that_supports_the_language(tmp_path: Path) -> None:
    a, b, c = entry("a", ("uk",)), entry("b", ("pt",)), entry("c", ("*",))
    reg = ModelRegistry([a, b, c], {"asr": ["a", "b", "c"]}, models_dir=tmp_path)
    with pytest.raises(ModelError, match="wavescribe models fetch b"):
        reg.resolve("asr", "pt-PT")
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "m.bin").write_bytes(b"x")
    assert reg.resolve("asr", "pt-PT")[0].id == "c"  # b isn't installed, so fall through
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "m.bin").write_bytes(b"x")
    assert reg.resolve("asr", "pt-PT")[0].id == "b"


def test_packaged_registry_is_valid_and_pinned() -> None:
    reg = ModelRegistry.load(local=None)  # never the private local file
    for e in reg.entries():
        assert e.tier == "default"
        assert e.revision or e.sha256
        assert e.license and e.license_url.startswith("https://")
    for capability in ("vad", "asr", "translate"):
        assert reg.chain(capability)


def test_every_packaged_model_has_a_backend_for_its_job_and_one_not_known_is_refused(
    tmp_path: Path,
) -> None:
    """A model runs on the backend its entry names; a name Wavescribe doesn't know (a typo in
    the person's own file), or a backend for another job, is refused when the model is loaded,
    in the words a load's error has always had."""
    import dataclasses

    from wavescribe.asr import load_transcriber
    from wavescribe.models import backends
    from wavescribe.translate import load_translator, unsupported_targets

    for e in ModelRegistry.load(local=None).entries():
        backend = backends.named(e.backend)
        assert backend is not None and backend.capability == e.capability, e.id
    unknown = entry("m", ("pt",))  # its backend is "fake"
    with pytest.raises(ValueError, match=r"^m: no transcriber backend 'fake' on this platform$"):
        load_transcriber(unknown, tmp_path)
    speech = dataclasses.replace(unknown, capability="translate", backend="parakeet-mlx")
    with pytest.raises(ValueError, match=r"^m: no translator backend 'parakeet-mlx'$"):
        load_translator(speech, tmp_path)
    assert unsupported_targets(unknown, tmp_path, ["uk"]) == []  # no list of its own to check
    # A backend runs where its library is installed: MLX's only where pyproject installs it.
    assert not backends.Backend("x", "asr", "no_library_by_this_name", "cpu").runs_here()


def test_every_packaged_model_says_what_it_does_in_plain_words() -> None:
    """The page leads each model with its summary and size, under its name: a summary is one
    short sentence without a full stop or a size (the page adds the size)."""
    import re

    for e in ModelRegistry.load(local=None).entries():
        assert e.name and e.summary, f"{e.id} needs a name and a summary in models.toml"
        assert e.summary[0].isupper() and not e.summary.endswith((".", "!", "?")), e.id
        assert len(e.summary) <= 90, f"{e.id}: keep the summary to one short sentence"
        assert not re.search(r"\d\s*[kMG]B\b", e.summary), f"{e.id}: the page adds the size"
        counted = re.match(r"\D*?(\d+) (?:European )?languages", e.summary)
        if counted and "*" not in e.languages:  # a count of languages is the entry's own
            assert int(counted[1]) == len(e.languages), e.id


def test_a_model_without_a_name_or_summary_still_loads(tmp_path: Path) -> None:
    local = tmp_path / "models.local.toml"
    local.write_text(
        '[[model]]\nid = "mine"\ncapability = "asr"\nlanguages = ["fr"]\n'
        f'source = "local:{tmp_path}"\nbackend = "mlx-audio"\nlicense = "MIT"\n'
        '[[model]]\nid = "named"\nname = "My model"\nsummary = "Writes down French"\n'
        f'capability = "asr"\nlanguages = ["fr"]\nsource = "local:{tmp_path}"\n'
        'backend = "mlx-audio"\nlicense = "MIT"\n'
    )
    reg = ModelRegistry.load(tmp_path / "models", local=local, ledger=tmp_path / "a.json")
    assert (reg.get("mine").name, reg.get("mine").summary) == ("", "")  # the page shows its id
    assert (reg.get("named").name, reg.get("named").summary) == ("My model", "Writes down French")
    raw = {
        "id": "x",
        "capability": "asr",
        "backend": "b",
        "source": "hf:org/x",
        "revision": "abc",
        "upstream": "u",
        "license": "MIT",
        "license_url": "u",
        "tier": "default",
        "languages": ["*"],
    }
    assert (parse_entry(raw).name, parse_entry(raw).summary) == ("", "")


def test_a_model_is_a_whisper_by_its_family_or_an_id_that_says_so(tmp_path: Path) -> None:
    """``family`` says a model is a Whisper; an entry written without it (a person's own, one
    added from a search) is one when its id says so. The models' view names the family, and,
    not downloaded yet, says a Whisper run by mlx-audio that knows more than one language will
    tell languages apart."""
    from tests.support.app import Running, make_app

    local = tmp_path / "models.local.toml"
    own = (
        'capability = "asr"\nlanguages = ["de", "fr"]\nsource = "hf:org/x"\nrevision = "abc"\n'
        'backend = "mlx-audio"\nlicense = "MIT"\n'
    )
    local.write_text(
        f'[[model]]\nid = "my-fine-tune"\nfamily = "whisper"\n{own}'
        f'[[model]]\nid = "My-Whisper-Tune"\n{own}'
        f'[[model]]\nid = "my-other"\n{own}',
        encoding="utf-8",
    )
    r = Running(
        make_app(
            tmp_path,
            stations={},
            models=lambda root: ModelRegistry.load(
                root / "models", local=local, ledger=root / "a.json"
            ),
        )
    )
    try:
        listed = {
            m["id"]: (m["family"], m["tells_languages"])
            for m in r.call("GET", "/api/v1/models")[1]["models"]
        }
    finally:
        r.close()
    ids = ("my-fine-tune", "My-Whisper-Tune", "my-other", "whisper-large-v3-turbo")
    said = (("whisper", True), ("whisper", True), ("", False), ("whisper", True))
    assert {i: listed[i] for i in ids} == dict(zip(ids, said, strict=True))


def test_packaged_asr_chain_falls_back_to_whisper_for_languages_parakeet_lacks() -> None:
    chain = ModelRegistry.load(local=None).chain("asr")
    first = lambda lang: next(e.id for e in chain if e.supports(lang))  # noqa: E731
    assert first("pt-PT") == "parakeet-tdt-0.6b-v3"
    assert first("uk") == "parakeet-tdt-0.6b-v3"
    assert first("he") == "whisper-large-v3-turbo"


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"tier": "whatever"}, "unknown tier"),
        ({"revision": None}, "pinned revision"),
        ({"source": "url:https://x", "revision": None}, "sha256"),
    ],
)
def test_registry_rules_are_enforced(override: dict, message: str) -> None:
    raw = {
        "id": "x",
        "capability": "asr",
        "backend": "b",
        "source": "hf:org/x",
        "revision": "abc",
        "upstream": "u",
        "license": "MIT",
        "license_url": "u",
        "tier": "default",
        "languages": ["*"],
    }
    raw.update(override)
    raw = {k: v for k, v in raw.items() if v is not None}
    with pytest.raises(ModelError, match=message):
        parse_entry(raw)


def gated(mid: str, tier: str, license: str = "Gemma") -> ModelEntry:
    return ModelEntry(
        mid,
        "asr",
        "fake",
        "url:https://x/m.bin",
        "u",
        license,
        "https://lic",
        tier,
        False,
        ("*",),
        "",
    )


def installed(tmp_path: Path, *ids: str) -> None:
    for mid in ids:
        (tmp_path / mid).mkdir()
        (tmp_path / mid / "m.bin").write_bytes(b"x")


def test_chains_skip_models_whose_licence_isnt_accepted(tmp_path: Path) -> None:
    from wavescribe.registry import LicenseError, Licenses

    licenses = Licenses(tmp_path / "accepted.json")
    opt, free = gated("opt", "opt-in"), entry("free", ("*",))
    reg = ModelRegistry([opt, free], {"asr": ["opt", "free"]}, tmp_path, licenses)
    installed(tmp_path, "opt", "free")
    assert reg.resolve("asr", "pt-PT")[0].id == "free"  # opt-in, not accepted: skipped
    with pytest.raises(LicenseError, match="wavescribe models accept opt --license 'Gemma'"):
        reg.installed("opt")  # named explicitly: the startup gate refuses
    licenses.accept(opt, "gemma")  # licence ids compare case-insensitively
    assert reg.resolve("asr", "pt-PT")[0].id == "opt"
    assert reg.installed("opt")[0].id == "opt"


def test_restricted_models_need_the_non_commercial_acknowledgement(tmp_path: Path) -> None:
    from wavescribe.registry import LicenseError, Licenses

    licenses = Licenses(tmp_path / "accepted.json")
    nc = gated("nllb", "restricted", "CC-BY-NC-4.0")
    with pytest.raises(LicenseError, match=r"not 'CC-BY-4\.0'"):
        licenses.accept(nc, "CC-BY-4.0")
    with pytest.raises(LicenseError, match="--non-commercial"):
        licenses.accept(nc, "CC-BY-NC-4.0")
    assert not licenses.accepted(nc)
    licenses.accept(nc, "CC-BY-NC-4.0", non_commercial=True)
    assert licenses.accepted(nc)
    # A licence change upstream voids the old acceptance.
    assert not licenses.accepted(gated("nllb", "restricted", "LicenseRef-New"))


def test_plan_names_its_non_commercial_models(tmp_path: Path) -> None:
    from wavescribe.pipeline import Plan

    free, nc = entry("free", ("*",)), gated("nllb", "restricted", "CC-BY-NC-4.0")
    plan = Plan(vad=(free, tmp_path), asr={"a": (free, tmp_path)}, mt=(nc, tmp_path))
    assert plan.noncommercial() == ["nllb"]


def test_bring_your_own_models_come_from_the_private_file(tmp_path: Path) -> None:
    local = tmp_path / "models.local.toml"
    weights = tmp_path / "my-model"
    weights.mkdir()
    local.write_text(
        '[[model]]\nid = "my-ep-whisper"\ncapability = "asr"\nlanguages = ["pt-PT"]\n'
        f'source = "local:{weights}"\nbackend = "mlx-audio"\nlicense = "unknown"\n'
    )
    reg = ModelRegistry.load(tmp_path / "models", local=local, ledger=tmp_path / "a.json")
    byo = reg.get("my-ep-whisper")
    assert byo.tier == "byo" and reg.local_path(byo) == weights
    assert reg.installed("my-ep-whisper", "pt-PT")[0] is byo  # no acceptance needed: it's theirs
    assert all(e.id != "my-ep-whisper" for e in reg.chain("asr"))  # never in our chains

    local.write_text(local.read_text().replace("my-ep-whisper", "parakeet-tdt-0.6b-v3"))
    with pytest.raises(ModelError, match="already in the registry"):
        ModelRegistry.load(tmp_path / "models", local=local)


def models(tmp_path: Path, home: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    """``wavescribe models ...`` run as a program in ``home``, away from the checkout's config/
    and from this machine's model folders."""
    env = {k: v for k, v in serve_env().items() if k not in PATH_VARS}
    env["HF_HOME"] = str(tmp_path / "hf")
    cmd = [sys.executable, "-m", "wavescribe", "models", *argv, "--home", str(home)]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=tmp_path, timeout=120)


def listed(tmp_path: Path, home: Path) -> dict[str, dict]:
    """``models list --json``: each model by its id."""
    done = models(tmp_path, home, "list", "--json")
    assert done.returncode == 0, done.stderr
    return {r["id"]: r for r in map(json.loads, done.stdout.splitlines())}


OWN = """[[model]]
id = "my-own-asr"
capability = "asr"
languages = ["fr-FR"]
source = "local:{weights}"
backend = "mlx-audio"
license = "unknown"
"""


def test_the_command_lists_a_model_of_the_homes_own_as_its_own(tmp_path: Path) -> None:
    """`wavescribe models list --json`, run as a program in a home whose
    config/models.local.toml adds a model: listed as the person's own, installed while its
    folder is there."""
    home, weights = tmp_path / "h", tmp_path / "weights"
    (home / "config").mkdir(parents=True)
    (home / "config" / "models.local.toml").write_text(OWN.format(weights=weights))
    got = listed(tmp_path, home)["my-own-asr"]
    assert (got["tier"], got["capability"], got["languages"]) == ("byo", "asr", ["fr-FR"])
    assert (got["installed"], got["accepted"]) == (False, True)  # its folder isn't there yet
    weights.mkdir()
    assert listed(tmp_path, home)["my-own-asr"]["installed"] is True


def test_the_credits_name_each_installed_model_and_its_licence(tmp_path: Path) -> None:
    """`wavescribe models credits`: attribution for what is installed in the home, only that."""
    home, weights = tmp_path / "h", tmp_path / "weights"
    (home / "config").mkdir(parents=True)
    own = OWN.format(weights=weights) + 'attribution = "My own French model, made here."\n'
    (home / "config" / "models.local.toml").write_text(own)
    weights.mkdir()
    vad = home / "models" / "silero-vad-v6" / "silero_vad.onnx"  # as a download leaves it
    vad.parent.mkdir(parents=True)
    vad.write_bytes(b"")
    done = models(tmp_path, home, "credits")
    assert (done.returncode, done.stderr) == (0, ""), done.stderr
    text = done.stdout
    assert text.startswith("# Third-party models\n")
    named = [line.split("**")[1] for line in text.splitlines() if line.startswith("- **")]
    assert named == ["silero-vad-v6", "my-own-asr"]  # nothing else is installed
    assert "- **silero-vad-v6** (vad): Silero VAD v6.2.3 by Silero Team (MIT).  \n" in text
    assert "  Licence: MIT <" in text
    assert "- **my-own-asr** (asr): My own French model, made here.  \n  Licence: unknown" in text


TERMS = """[[model]]
id = "{id}"
capability = "asr"
backend = "mlx-audio"
source = "hf:example/{id}"
revision = "0123456789abcdef0123456789abcdef01234567"
upstream = "https://huggingface.co/example/{id}"
license = "{license}"
license_url = "https://example.org/{id}/terms"
tier = "{tier}"
languages = ["fr-FR"]
"""


def test_a_model_with_terms_is_accepted_only_with_its_own_licence(tmp_path: Path) -> None:
    """`wavescribe models accept`, run as a program, on models added from a search: an opt-in
    one with its licence named, a non-commercial one only with --non-commercial too."""
    home = tmp_path / "h"
    (home / "config").mkdir(parents=True)
    (home / "config" / "models.catalog.toml").write_text(
        TERMS.format(id="opt-asr", license="LicenseRef-Gemma", tier="opt-in")
        + "\n"
        + TERMS.format(id="nc-asr", license="CC-BY-NC-4.0", tier="restricted")
    )
    rows = listed(tmp_path, home)
    assert (rows["opt-asr"]["accepted"], rows["nc-asr"]["accepted"]) == (False, False)

    done = models(tmp_path, home, "accept", "opt-asr", "--license", "MIT")
    assert done.returncode == 2 and done.stderr.startswith("wavescribe: "), done.stderr
    done = models(tmp_path, home, "accept", "nc-asr", "--license", "CC-BY-NC-4.0")
    assert done.returncode == 2 and done.stderr.startswith("wavescribe: "), done.stderr
    rows = listed(tmp_path, home)
    assert (rows["opt-asr"]["accepted"], rows["nc-asr"]["accepted"]) == (False, False)

    done = models(tmp_path, home, "accept", "opt-asr", "--license", "LicenseRef-Gemma")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "opt-asr: LicenseRef-Gemma (https://example.org/opt-asr/terms)",
        "accepted (recorded in data/licenses-accepted.json)",
    ]
    nc = ("accept", "nc-asr", "--license", "CC-BY-NC-4.0", "--non-commercial")
    assert models(tmp_path, home, *nc).returncode == 0
    rows = listed(tmp_path, home)
    assert (rows["opt-asr"]["accepted"], rows["nc-asr"]["accepted"]) == (True, True)
    ledger = json.loads((home / "data" / "licenses-accepted.json").read_text())
    assert ledger["opt-asr"]["license"] == "LicenseRef-Gemma"
    assert ledger["nc-asr"]["non_commercial"] is True
    done = models(tmp_path, home, "accept", "silero-vad-v6", "--license", "MIT")
    assert (done.returncode, done.stdout) == (
        0,
        "silero-vad-v6 is tier default: nothing to accept\n",
    )


def test_a_failed_download_leaves_nothing_behind(tmp_path: Path, monkeypatch) -> None:
    import io
    import urllib.request

    e = entry("m", ("*",))
    reg = ModelRegistry([e], {"asr": ["m"]}, models_dir=tmp_path)

    class CutShort(io.BytesIO):
        def read(self, n: int = -1) -> bytes:
            if self.tell():
                raise ConnectionResetError("connection reset by peer")
            return super().read(8)

    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_k: CutShort(b"x" * 64))
    with pytest.raises(ConnectionResetError):
        reg.fetch(e)
    assert list((tmp_path / "m").iterdir()) == []  # no partial file next to the model


def test_a_model_download_checks_certificates_against_the_system_trust_store(
    tmp_path: Path, monkeypatch
) -> None:
    import io
    import ssl
    import urllib.request

    import truststore

    from wavescribe import httpclient

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    contexts: list = []

    def opened(url: str, timeout: float | None = None, context=None) -> io.BytesIO:
        contexts.append(context)
        return io.BytesIO(b"model")

    monkeypatch.setattr(urllib.request, "urlopen", opened)
    e = entry("m", ("*",))
    reg = ModelRegistry([e], {"asr": ["m"]}, models_dir=tmp_path)
    assert reg.fetch(e).read_bytes() == b"model"
    # Not Python's own certificate list, which a Python from python.org doesn't have.
    assert isinstance(contexts[0], truststore.SSLContext)
    assert contexts[0].verify_mode == ssl.CERT_REQUIRED and contexts[0].check_hostname
    # A certificate file named in the environment still decides (a proxy's own certificate).
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "proxy-ca.pem"))
    named = httpclient.trust_store()
    assert type(named) is ssl.SSLContext and named.verify_mode == ssl.CERT_REQUIRED


def test_a_download_that_isnt_the_model_says_so_and_installs_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    import dataclasses
    import io
    import urllib.request

    e = dataclasses.replace(entry("m", ("*",), "url:https://models.example/m.bin"), sha256="0" * 64)
    reg = ModelRegistry([e], {"asr": ["m"]}, models_dir=tmp_path)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(b"<html>sign in"))
    with pytest.raises(ModelError, match=r"what models\.example sent isn't the model") as failed:
        reg.fetch(e)
    assert str(failed.value).endswith("then run the same command again.")
    assert list((tmp_path / "m").iterdir()) == [] and reg.local_path(e) is None


def catalogued(mid: str, source: str = "hf:example-org/m") -> ModelEntry:
    import dataclasses

    return dataclasses.replace(entry(mid, ("*",), source), revision="0" * 40, origin="catalog")


def test_a_model_from_the_catalogue_downloads_no_code_files(setup: Setup) -> None:
    import dataclasses

    taken = [
        "config.json",
        "tokenizer_config.json",
        "model-00001-of-00002.safetensors",
        "weights.npz",
        "merges.txt",
        "tokenizer.model",
        "chat_template.jinja",
    ]
    left = ["tokenization_x.py", "modeling.py", "pytorch_model.bin", "model.pt", "x.pkl"]
    setup.hub.FILES = {name: name.encode() for name in [*taken, *left]}
    added = catalogued("added")
    ours = dataclasses.replace(catalogued("ours", "hf:example-org/ours"), origin="registry")
    reg = ModelRegistry([added, ours], {}, models_dir=setup.tmp / "models")
    assert sorted(p.name for p in reg.fetch(added).iterdir()) == sorted(taken)
    # A pinned model of the registry's own takes its whole revision.
    assert sorted(p.name for p in reg.fetch(ours).iterdir()) == sorted([*taken, *left])


def test_a_model_from_the_catalogue_that_asks_to_run_code_of_its_own_is_not_loaded(
    tmp_path: Path, setup: Setup
) -> None:
    import dataclasses
    import json

    from wavescribe.asr import load_transcriber
    from wavescribe.registry import refuse_own_code
    from wavescribe.translate import load_translator

    folder = tmp_path / "snapshot"
    folder.mkdir()
    (folder / "config.json").write_text(json.dumps({"model_type": "qwen3_asr"}))
    refuse_own_code(catalogued("added"), folder)  # nothing to run: loads as before
    (folder / "tokenizer_config.json").write_text(json.dumps({"auto_map": {"AutoTokenizer": "x"}}))
    (folder / "tokenization_x.py").write_text("raise SystemExit('never run')\n")  # an old download
    added = catalogued("added")
    for load in (load_transcriber, load_translator):
        with pytest.raises(ModelError, match="Can't use added: it came from the Hugging") as no:
            load(added, folder)
    said = str(no.value)
    assert "Nothing is broken" in said and "config/models.local.toml" in said
    assert len(said) <= 300  # the Health page shows a load's error up to 300 characters
    # The same model in the person's own file is theirs to run.
    refuse_own_code(dataclasses.replace(added, origin="local"), folder)
    refuse_own_code(dataclasses.replace(added, origin="registry"), folder)

    # A download that turns out to ask for it says so at once.
    setup.hub.FILES = {p.name: p.read_bytes() for p in folder.iterdir()}
    reg = ModelRegistry([added], {}, models_dir=tmp_path / "models")
    with pytest.raises(ModelError, match="asks to run a program of its own"):
        reg.fetch(added)


# Languages of Europe, by the tags the catalogue uses: the EU's official ones and their neighbours'.
EUROPE = {
    "bg",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "es",
    "et",
    "fi",
    "fr",
    "ga",
    "hr",
    "hu",
    "it",
    "lt",
    "lv",
    "mt",
    "nl",
    "pl",
    "pt",
    "ro",
    "sk",
    "sl",
    "sv",
    "be",
    "bs",
    "ca",
    "cy",
    "eu",
    "gl",
    "is",
    "lb",
    "mk",
    "nb",
    "nn",
    "no",
    "ru",
    "sq",
    "sr",
    "uk",
}


def test_the_default_speech_model_takes_25_european_languages_and_whisper_about_100(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The README's "25 European languages with the default model and about 100 with Whisper",
    as ``models list --json`` lists the shipped catalogue."""
    import json

    from wavescribe.cli import main

    shipped = ModelRegistry.load(
        tmp_path / "models", local=None, catalog=None, ledger=tmp_path / "licenses.json"
    )
    monkeypatch.setattr(ModelRegistry, "load", classmethod(lambda cls, *a, **k: shipped))
    monkeypatch.chdir(tmp_path)
    assert main(["models", "list", "--json"]) == 0
    rows = {r["id"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())}
    default = rows[shipped.chain("asr")[0].id]["languages"]
    assert len(default) == 25 and set(default) <= EUROPE, default
    whisper = [
        r for r in rows.values() if r["id"].startswith("whisper") and r["languages"] != ["*"]
    ]
    assert whisper and all(90 <= len(r["languages"]) <= 110 for r in whisper)
