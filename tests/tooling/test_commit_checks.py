# SPDX-License-Identifier: Apache-2.0
"""scripts/commit_checks.py: the built page and licence checks on every commit."""

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "commit_checks.py"
spec = importlib.util.spec_from_file_location("commit_checks", SCRIPT)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

LICENSING = "# Licensing\n\n| numpy | BSD-3-Clause | ✅ |\n| react | MIT | ✅ |\n"


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def write(root, path, text):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "core.excludesFile", "/dev/null")  # no global ignores
    write(tmp_path, "docs/LICENSING.md", LICENSING)
    write(tmp_path, "pyproject.toml", '[project]\nname = "x"\ndependencies = ["numpy>=2"]\n')
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "init")
    return cc.Repo(tmp_path)


def stage(repo, files):
    for path, text in files.items():
        write(repo.root, path, text)
    git(repo.root, "add", "-A")


def test_no_frontend_means_no_page_check(repo):
    assert cc.check_page(repo) == []


def test_page_must_be_built_from_the_committed_sources(repo):
    stage(repo, {"frontend/package.json": "{}", "frontend/src/main.tsx": "a"})
    assert "never built" in cc.check_page(repo)[0]

    cc.stamp(repo)
    write(repo.root, "src/wavescribe/web/dist/index.html", "<html>")
    assert any("isn't staged" in p for p in cc.check_page(repo))
    git(repo.root, "add", "-A")
    assert cc.check_page(repo) == []

    stage(repo, {"frontend/src/main.tsx": "b"})
    problems = cc.check_page(repo)
    assert "frontend/src/main.tsx" in problems[0]
    assert "npm --prefix frontend run build" in problems[-1]


def test_page_built_from_unstaged_sources_is_caught(repo):
    stage(repo, {"frontend/package.json": "{}"})
    write(repo.root, "frontend/src/new.tsx", "not staged")
    cc.stamp(repo)
    git(repo.root, "add", "src")
    assert "frontend/src/new.tsx" in cc.check_page(repo)[0]


@pytest.mark.parametrize(
    "path",
    [
        "frontend/lint/eslint.config.js",
        "frontend/flows/tool.mjs",
        "frontend/tests/journey.test.tsx",
    ],
)
def test_the_page_tool_packages_and_tests_are_no_page_source_and_need_no_rebuild(repo, path):
    stage(repo, {"frontend/package.json": "{}", "frontend/src/main.tsx": "a"})
    write(repo.root, path, "export default [];")
    cc.stamp(repo)
    git(repo.root, "add", "-A")
    assert cc.check_page(repo) == []
    assert path.rsplit("/", 1)[0] not in (repo.root / cc.SOURCES).read_text()

    stage(repo, {path: "export default [{}];"})
    assert cc.check_page(repo) == []


REFUSAL = {"$ref": "#/components/schemas/Refusal"}
DESCRIBED = {
    "openapi": "3.1.0",
    "paths": {
        "/api/v1/stations/{id}": {
            "get": {
                "operationId": "get_station",
                "summary": "One station",
                "x-scope": "read",
                "x-refusals": ["not_found"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "langs", "in": "query", "schema": {"type": "array", "items": {}}},
                ],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["id", "kind"],
                                    "properties": {
                                        "id": {"type": "string", "description": "its id */"},
                                        "kind": {"type": "string", "enum": ["stream", "sdr"]},
                                        "reason": {"type": ["string", "null"]},
                                        "tags": {"type": "array", "items": {"enum": ["a", "b"]}},
                                        "type": {"const": "station"},
                                        "extra": {
                                            "properties": {"a": {"type": "integer"}},
                                            "additionalProperties": True,
                                        },
                                        "per-day": {
                                            "type": "object",
                                            "additionalProperties": {"type": "integer"},
                                        },
                                    },
                                }
                            }
                        }
                    },
                    "default": {"content": {"application/json": {"schema": REFUSAL}}},
                },
            },
            "post": {
                "operationId": "update_station",
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
                ],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": {"properties": {"x": {}}}}},
                },
                "responses": {"200": {"content": {"text/event-stream": {}}}},
            },
        }
    },
    "components": {
        "schemas": {
            "Refusal": {
                "type": "object",
                "required": ["error"],
                "properties": {"error": {"type": "string"}},
            }
        }
    },
}


def test_the_page_api_types_say_what_each_operation_takes_and_answers():
    made = cc.openapi_types().types_ts(DESCRIBED)
    assert "export type Refusal = {\n  error: string;\n};" in made
    assert (
        "/** GET /api/v1/stations/{id} (read token): One station. Refusal codes: not_found */"
        in made
    )
    assert "export interface GetStation {\n  params: {\n    id: string;\n  };" in made
    assert "  query?: {\n    langs?: unknown[];\n  };" in made
    for line in (
        '    kind: "stream" | "sdr";',
        "    reason?: string | null;",
        '    tags?: Array<"a" | "b">;',
        '    type?: "station";',
        "    extra?: {\n      a?: number;\n      [field: string]: unknown;\n    };",
        '    "per-day"?: Record<string, number>;',
        "    /** its id *\\/ */",
    ):
        assert line in made, line
    assert "  body: {\n    x?: unknown;\n  };" in made
    assert "  /** the answer is text/event-stream, not JSON */\n  answer: unknown;" in made
    assert '  "/api/v1/stations/{id}": { GET: GetStation; POST: UpdateStation };' in made


def test_the_page_api_types_must_match_the_api_description(repo):
    types = cc.openapi_types().types_ts(DESCRIBED)
    stage(repo, {"frontend/package.json": "{}", "docs/openapi.json": json.dumps(DESCRIBED)})
    assert "doesn't match docs/openapi.json" in cc.check_api_types(repo)[0]
    stage(repo, {cc.API_TYPES: types})
    assert cc.check_api_types(repo) == []

    changed = json.loads(json.dumps(DESCRIBED))
    changed["paths"]["/api/v1/stations/{id}"]["get"]["summary"] = "A station"
    stage(repo, {"docs/openapi.json": json.dumps(changed)})
    problems = cc.check_api_types(repo)
    assert "python3 scripts/openapi_types.py" in problems[0]

    stage(
        repo,
        {cc.API_TYPES: types + "// edited by hand\n", "docs/openapi.json": json.dumps(DESCRIBED)},
    )
    assert cc.check_api_types(repo) != []


def answering(schema):
    """DESCRIBED with ``schema`` as the station's answer."""
    changed = json.loads(json.dumps(DESCRIBED))
    content = changed["paths"]["/api/v1/stations/{id}"]["get"]["responses"]["200"]["content"]
    content["application/json"]["schema"] = schema
    return changed


@pytest.mark.parametrize(
    ("schema", "why"),
    [
        ({"oneOf": [{"type": "string"}, {"type": "integer"}]}, "oneOf can't be typed"),
        ({"anyOf": [{"type": "string"}]}, "anyOf can't be typed"),
        ({"allOf": [{"type": "object"}]}, "allOf can't be typed"),
        ({"type": "object", "properties": {"x": {"not": {"type": "null"}}}}, "not can't be typed"),
        ({"type": "string", "nullable": True}, "nullable can't be typed"),
        ({"type": "array", "items": {"$ref": "#/components/responses/Refusal"}}, "a [$]ref names"),
        ({"$ref": "#/components/schemas/Missing"}, "a [$]ref names"),
        ({"$ref": "other.json#/Refusal"}, "a [$]ref names"),
        ({"type": "date"}, "isn't a JSON schema type"),
        ({"type": "array", "items": "string"}, "a schema is an object"),
    ],
)
def test_what_a_type_cant_say_is_refused_never_loosened_to_unknown(repo, schema, why):
    described = answering(schema)
    with pytest.raises(ValueError, match=why):
        cc.openapi_types().types_ts(described)
    stage(repo, {"frontend/package.json": "{}", "docs/openapi.json": json.dumps(described)})
    assert "can't be read to make the page's API types" in cc.check_api_types(repo)[0]


def test_a_schema_of_true_is_anything_and_false_is_nothing():
    made = cc.openapi_types().types_ts(answering({"properties": {"a": True, "b": False}}))
    assert "    a?: unknown;\n    b?: never;" in made


def test_the_page_api_types_are_no_page_source_and_need_no_rebuild(repo):
    stage(repo, {"frontend/package.json": "{}", "frontend/src/main.tsx": "a", cc.API_TYPES: "1"})
    cc.stamp(repo)
    git(repo.root, "add", "-A")
    assert cc.API_TYPES not in (repo.root / cc.SOURCES).read_text()
    stage(repo, {cc.API_TYPES: "2"})
    assert cc.check_page(repo) == []


def test_the_page_api_types_in_the_tree_are_made_from_the_committed_api_description():
    root = SCRIPT.parent.parent
    described = json.loads((root / cc.OPENAPI).read_text(encoding="utf-8"))
    made = cc.openapi_types().types_ts(described)
    assert (root / cc.API_TYPES).read_text(encoding="utf-8") == made, (
        "frontend/src/lib/api-types.ts is out of date: python3 scripts/openapi_types.py"
    )


def test_new_python_dependency_needs_an_entry(repo):
    stage(repo, {"pyproject.toml": '[project]\ndependencies = ["numpy", "left_pad>=1"]\n'})
    problems = cc.check_licences(repo)
    assert "left_pad (pyproject.toml)" in problems[0]
    stage(repo, {"docs/LICENSING.md": LICENSING + "| left-pad | MIT | ✅ |\n"})
    assert cc.check_licences(repo) == []


def test_transitive_python_packages_pass_only_with_a_tier_a_licence(repo):
    site = repo.root / ".venv/lib/python3.12/site-packages"
    write(repo.root, ".gitignore", ".venv/\n")
    write(site, "okpkg-1.0.dist-info/METADATA", "Name: okpkg\nLicense-Expression: MIT\n")
    write(
        site,
        "gplpkg-2.0.dist-info/METADATA",
        "Name: gplpkg\nClassifier: License :: OSI Approved :: GNU General Public License v3\n",
    )
    lock = "".join(f'[[package]]\nname = "{n}"\n\n' for n in ("okpkg", "gplpkg", "gone"))
    stage(repo, {"uv.lock": lock})
    problems = cc.check_licences(repo)
    assert len(problems) == 1
    assert "gplpkg" in problems[0] and "okpkg" not in problems[0]
    assert "gone (uv.lock, transitive; licence: unknown)" in problems[0]


def test_npm_dependencies(repo):
    package = {"dependencies": {"react": "^19"}, "devDependencies": {"vite": "^7"}}
    lock = {
        "packages": {
            "": {},
            "node_modules/react": {"license": "MIT"},
            "node_modules/vite": {"license": "MIT"},
            "node_modules/odd": {"license": "GPL-3.0-only"},
            "node_modules/dual": {"license": "(MIT OR GPL-3.0)"},
        }
    }
    stage(
        repo,
        {
            "frontend/package.json": json.dumps(package),
            "frontend/package-lock.json": json.dumps(lock),
        },
    )
    problems = cc.check_licences(repo)
    assert "vite (frontend/package.json)" in problems[0]
    assert "react" not in problems[0]
    assert "odd (frontend/package-lock.json" in problems[1]
    assert "dual" not in problems[1]


@pytest.mark.parametrize("tools", ["lint", "flows"])
def test_the_page_tool_packages_need_licence_entries_like_the_page(repo, tools):
    lock = {"packages": {"": {}, "node_modules/odd": {"license": "CC-BY-4.0"}}}
    stage(
        repo,
        {
            f"frontend/{tools}/package.json": json.dumps({"devDependencies": {"tool": "10"}}),
            f"frontend/{tools}/package-lock.json": json.dumps(lock),
        },
    )
    problems = cc.check_licences(repo)
    assert f"tool (frontend/{tools}/package.json)" in problems[0]
    assert (
        f"odd (frontend/{tools}/package-lock.json, transitive; licence: CC-BY-4.0)" in problems[1]
    )


def test_models_need_licensing_updated_in_the_same_commit(repo):
    model = '[[model]]\nid = "m"\nlicense = "MIT"\nlicense_url = "u"\ntier = "default"\n'
    stage(repo, {"src/wavescribe/models.toml": model})
    assert "Models added or re-pinned" in cc.check_licences(repo)[0]
    stage(repo, {"docs/LICENSING.md": LICENSING + "| m | MIT | ✅ | checked |\n"})
    assert cc.check_licences(repo) == []
    git(repo.root, "commit", "-qm", "model")
    stage(repo, {"src/wavescribe/models.toml": model + 'revision = "abc"\n'})
    assert "m" in cc.check_licences(repo)[0]


def test_the_sections_a_licence_message_names_are_headings_of_licensing_md(repo):
    """A blocked commit sends people to sections of the real docs/LICENSING.md by name."""
    package = {"dependencies": {"left-pad": "1"}}
    lock = {"packages": {"": {}, "node_modules/odd": {"license": "GPL-3.0-only"}}}
    model = '[[model]]\nid = "m"\nlicense = "MIT"\nlicense_url = "u"\ntier = "default"\n'
    stage(
        repo,
        {
            "frontend/package.json": json.dumps(package),
            "frontend/package-lock.json": json.dumps(lock),
            "src/wavescribe/models.toml": model,
        },
    )
    problems = cc.check_licences(repo)
    assert len(problems) == 3
    named = set(re.findall(r"(?<!\w)'([A-Z][^']*)'(?!\w)", " ".join(problems)))
    text = (SCRIPT.parent.parent / cc.LICENSING).read_text(encoding="utf-8")
    headings = {
        re.sub(r"^#+\s*", "", line).strip() for line in text.splitlines() if line.startswith("#")
    }
    assert {"Policy", "Python dependencies", "Models"} <= named
    assert named <= headings, named - headings


def test_ci_checks_the_licences_of_everything_since_a_base_commit(repo):
    base = git(repo.root, "rev-parse", "HEAD").stdout.strip()
    stage(repo, {"pyproject.toml": '[project]\ndependencies = ["numpy", "left_pad>=1"]\n'})
    git(repo.root, "commit", "-qm", "a dependency, no entry")  # e.g. with the hook skipped
    stage(repo, {"README.md": "later\n"})
    git(repo.root, "commit", "-qm", "something else")
    assert cc.check_licences(repo) == []  # what CI sees without a base: a clean checkout
    assert "left_pad (pyproject.toml)" in cc.check_licences(cc.Repo(repo.root, base))[0]

    def check(*args):
        return subprocess.run(
            ["python3", "-I", str(SCRIPT), "check", *args],
            cwd=repo.root,
            capture_output=True,
            text=True,
        )

    assert check().returncode == 0
    found = check("--base", base)
    assert found.returncode == 1 and "left_pad (pyproject.toml)" in found.stderr
    assert check("--base", "HEAD").returncode == 0
    assert "no such commit" in check("--base", "0" * 40).stderr
    assert check("--base").returncode == 1  # the revision is missing


CLI = """
def build_parser() -> None:
    sub = parser.add_subparsers(dest="command")
    models = sub.add_parser("models", help="list and download models")
    models_sub = models.add_subparsers(dest="models_command")
    models_sub.add_parser("fetch", help="download models")
    alerts = sub.add_parser(
        "alerts",
        help="recent alerts",
    )
    add_agent_parser(sub)
"""
AGENT_CLI = """
def add_parser(sub: object) -> None:
    p = sub.add_parser("follow", help="the live feed")
    actions = p.add_subparsers(dest="action")
    actions.add_parser("once")
"""


def test_every_command_needs_its_line_in_the_feature_list(repo):
    assert cc.check_features(repo) == []  # no command line here
    features = "- Models, with `wavescribe models fetch`.\n- Alerts: `wavescribe\n  alerts`.\n"
    stage(
        repo,
        {
            "src/wavescribe/cli.py": CLI,
            "src/wavescribe/agent/cli.py": AGENT_CLI,
            "docs/FEATURES.md": features,
            "README.md": "- The live feed: `wavescribe follow`.\n",  # the README doesn't count
        },
    )
    problems = cc.check_features(repo)
    assert len(problems) == 1 and "`wavescribe follow`" in problems[0]
    # Named ones pass, and a command's own actions (fetch, once) aren't asked for.
    for name in ("models", "alerts", "fetch", "once"):
        assert f"`wavescribe {name}`" not in problems[0]
    assert "docs/FEATURES.md" in problems[0] and "how-to in docs/" in problems[0]
    assert cc.run_checks(repo) == problems

    # Its name alone, or as the start of another word, isn't its line.
    near = "`follow`, `wavescribe followers`, Wavescribe follow\n"
    stage(repo, {"docs/FEATURES.md": features + near})
    assert "`wavescribe follow`" in cc.check_features(repo)[0]
    stage(repo, {"docs/FEATURES.md": features + "- The live feed: `wavescribe follow`.\n"})
    assert cc.check_features(repo) == []

    # A commit that adds a command without its line is blocked, with what to add.
    git(repo.root, "commit", "-qm", "commands")
    token = 'def add_parser(sub: object) -> None:\n    sub.add_parser("token")\n'
    stage(repo, {"src/wavescribe/token_cli.py": token})

    def check():
        return subprocess.run(
            ["python3", "-I", str(SCRIPT), "check"], cwd=repo.root, capture_output=True, text=True
        )

    blocked = check()
    assert blocked.returncode == 1 and "`wavescribe token`" in blocked.stderr
    listed = (repo.root / "docs/FEATURES.md").read_text() + "`wavescribe token`\n"
    stage(repo, {"docs/FEATURES.md": listed})
    assert check().returncode == 0


def test_the_commands_read_from_the_sources_are_the_real_ones_and_the_feature_list_names_them():
    """The check reads the sources instead of importing them: this holds it to the parser."""
    import argparse

    from wavescribe.cli import build_parser

    root = SCRIPT.parent.parent
    commands = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    found = [
        name
        for path in sorted((root / "src/wavescribe").rglob("*.py"))
        for name in cc.commands_in(path.read_text(encoding="utf-8"))
    ]
    assert sorted(found) == sorted(commands.choices)
    assert cc.unlisted(found, (root / cc.FEATURES).read_text(encoding="utf-8")) == []


# Built from parts, so this file doesn't trip the check it tests.
SKIP = "# fmt" + ": skip"
OFF = "# fmt" + ": off"


def test_the_formatter_is_never_skipped_and_switched_off_only_with_a_reason(repo):
    assert cc.check_formatting(repo) == []
    table = f"{OFF}  aligned table of numbers\nA = [1,  2]\n# fmt: on\n"
    stage(repo, {"src/a.py": table, "docs/NOTES.md": f"x = 1  {SKIP}\n"})
    assert cc.check_formatting(repo) == []  # a reason beside it; Markdown isn't checked

    stage(repo, {"src/b.py": f"x = 1  {SKIP}\ny = 2\nz = [1,  2]  {SKIP}  # aligned\n"})
    problems = cc.check_formatting(repo)
    assert len(problems) == 1 and "src/b.py:1, src/b.py:3" in problems[0]
    assert "ruff format" in problems[0]

    stage(repo, {"src/b.py": "y = 2\n", "src/c.py": f"{OFF}\nA = [1,  2]\n# fmt: on\n"})
    problems = cc.check_formatting(repo)
    assert len(problems) == 1 and "src/c.py:1" in problems[0] and "reason" in problems[0]
    assert cc.run_checks(repo) == problems


def baseline(*files):
    """A type checker's baseline listing one error per (path, code) pair given."""
    listed = {}
    for path, code in files:
        listed.setdefault(path, []).append({"code": code, "range": {"startColumn": 1}})
    return json.dumps({"files": listed}, indent=4)


def rename(repo, old, new):
    """Stage ``old`` renamed to ``new``, its text unchanged."""
    (repo.root / new).parent.mkdir(parents=True, exist_ok=True)
    git(repo.root, "mv", old, new)


PIPELINE = "src/wavescribe/pipeline.py"
FLOW = "src/wavescribe/flow/__init__.py"


def test_the_lists_of_older_faults_only_shrink(repo):
    layers = "# older ones\napp -> web.server\nstore -> pipeline\n"
    types = baseline(("./src/a.py", "reportX"), ("./src/a.py", "reportY"))
    module = "\n".join(f"step_{n} = {n}" for n in range(40)) + "\n"
    stage(repo, {cc.LAYER_LIST: layers, cc.TYPE_BASELINE: types, PIPELINE: module})
    assert cc.check_lists(repo) == []  # each list begins here
    git(repo.root, "commit", "-qm", "lists")

    stage(repo, {cc.LAYER_LIST: "app -> web.server\n", cc.TYPE_BASELINE: baseline()})
    assert cc.check_lists(repo) == []  # shorter

    moved_types = baseline(("./src/b.py", "reportX"), ("./src/b.py", "reportY"))
    moved = "app -> web.server\nstore -> flow\n"
    stage(repo, {cc.LAYER_LIST: moved, cc.TYPE_BASELINE: moved_types})
    assert "store -> flow" in cc.check_lists(repo)[0]  # no module was renamed
    rename(repo, PIPELINE, FLOW)
    assert repo.renamed() == {FLOW: PIPELINE}
    assert cc.check_lists(repo) == []  # a module that moved takes its lines along, bare
    git(repo.root, "reset", "-q", "--hard")

    with_reason = layers + "radio -> app  # a reason of its own\n"
    stage(repo, {cc.LAYER_LIST: with_reason, cc.TYPE_BASELINE: types})
    assert cc.check_lists(repo) == []

    stage(repo, {cc.LAYER_LIST: layers + "radio -> app\n", cc.TYPE_BASELINE: types})
    problems = cc.check_lists(repo)
    assert problems == [problems[0]] and "no reason of their own: radio -> app." in problems[0]
    assert "a -> b  # why" in problems[0] and "renames takes its lines" in problems[0]

    swapped = "app -> web.server\nradio -> app\n"  # one fixed, another added in its place
    stage(repo, {cc.LAYER_LIST: swapped, cc.TYPE_BASELINE: types})
    problems = cc.check_lists(repo)
    assert problems == [problems[0]] and "no reason of their own: radio -> app." in problems[0]

    grown = baseline(*[("./src/a.py", c) for c in ("reportX", "reportY", "reportZ")])
    stage(repo, {cc.LAYER_LIST: layers, cc.TYPE_BASELINE: grown})
    problems = cc.check_lists(repo)
    assert len(problems) == 1 and cc.TYPE_BASELINE in problems[0]
    assert "grew from 2 to 3 type errors" in problems[0] and "pyright: ignore" in problems[0]
    assert cc.run_checks(repo) == problems


def debt_list(imports: dict, reads: dict | None = None) -> str:
    """scripts/debt_baseline.json listing these imports inside functions and page reads."""
    counts = {"imports inside functions": imports, "page source read by tests": reads or {}}
    return json.dumps(counts, indent=2) + "\n"


APP = "src/wavescribe/app.py"
ONE_IMPORT = "def run() -> None:\n    from wavescribe import store\n"
TWO_IMPORTS = ONE_IMPORT + "    from wavescribe import pipeline\n"


def test_a_commit_may_not_add_to_older_code_s_counted_faults(repo):
    stage(repo, {cc.DEBT_LIST: debt_list({APP: 1}), APP: ONE_IMPORT})
    assert cc.check_debt(repo) == []  # the list begins here
    git(repo.root, "commit", "-qm", "list")

    stage(repo, {APP: TWO_IMPORTS})
    problems = cc.check_debt(repo)
    assert len(problems) == 1 and f"{APP}, imports of Wavescribe's own" in problems[0]
    assert ": 2, 1 listed (CONTRIBUTING.md, Layers and state)" in problems[0]
    assert cc.run_checks(repo) == problems

    stage(repo, {cc.DEBT_LIST: debt_list({APP: 2})})  # raised beside the code that needs it
    problems = cc.check_debt(repo)
    assert len(problems) == 1 and f"for {APP} (imports inside functions)" in problems[0]
    assert "debt: baseline after" in problems[0]
    git(repo.root, "reset", "-q", "--hard")

    stage(repo, {APP: "def run() -> None:\n    pass\n", cc.DEBT_LIST: debt_list({})})
    assert cc.check_debt(repo) == []  # fewer, and the list lowered with them


def test_older_code_s_counts_rise_alone_after_a_merge_and_move_on_rename(repo):
    stage(repo, {cc.DEBT_LIST: debt_list({APP: 1}), APP: ONE_IMPORT})
    git(repo.root, "commit", "-qm", "list")
    write(repo.root, APP, TWO_IMPORTS)
    git(repo.root, "commit", "-qam", "older code merged")  # no hook here, as with a pick

    stage(repo, {cc.DEBT_LIST: debt_list({APP: 2})})
    assert cc.check_debt(repo) == []  # the list raised in a commit of its own
    git(repo.root, "commit", "-qm", "debt: baseline after the merge")

    counted = json.loads(debt_list({APP: 2}))
    counted["private names in tests"] = {"tests/test_app.py": 2}  # not in debt_list
    stage(repo, {cc.DEBT_LIST: json.dumps(counted), "README.md": "x\n"})
    assert cc.check_debt(repo) == []  # a rule the list didn't have begins here
    git(repo.root, "reset", "-q", "--hard")

    rename(repo, APP, "src/wavescribe/core.py")
    problems = cc.check_debt(repo)  # CI would find no line for it
    assert len(problems) == 1 and "under its old name" in problems[0]
    assert f"{APP} (now src/wavescribe/core.py)" in problems[0]
    stage(repo, {cc.DEBT_LIST: debt_list({"src/wavescribe/core.py": 2})})
    assert cc.check_debt(repo) == []  # and the list may follow it


def test_code_moved_to_another_file_takes_its_count_along(repo):
    stage(repo, {cc.DEBT_LIST: debt_list({APP: 2}), APP: TWO_IMPORTS})
    git(repo.root, "commit", "-qm", "list")
    new = "src/wavescribe/runner.py"

    stage(repo, {APP: "from wavescribe import pipeline\n" + ONE_IMPORT, new: ONE_IMPORT})
    problems = cc.check_debt(repo)  # moved, but the list still says where it was
    assert len(problems) == 1 and f"{new}, imports of" in problems[0]
    assert "moved here from another file" in problems[0] and "--write" in problems[0]

    stage(repo, {cc.DEBT_LIST: debt_list({APP: 1, new: 1})})
    assert cc.check_debt(repo) == []  # the list carries both lines

    stage(repo, {cc.DEBT_LIST: debt_list({APP: 1, new: 2})})
    assert "for src/wavescribe/runner.py" in cc.check_debt(repo)[0]  # more than moved


def test_a_line_left_high_pays_for_no_new_fault_elsewhere(repo):
    stage(repo, {cc.DEBT_LIST: debt_list({APP: 2}), APP: TWO_IMPORTS})
    git(repo.root, "commit", "-qm", "list")
    write(repo.root, APP, "def run() -> None:\n    pass\n")
    git(repo.root, "commit", "-qam", "both fixed, the list left at 2")

    new = "src/wavescribe/runner.py"
    stage(repo, {new: TWO_IMPORTS, cc.DEBT_LIST: debt_list({new: 2})})
    problems = cc.check_debt(repo)  # app.py's old line lowered to pay for two new ones
    assert len(problems) == 1 and f"for {new} (imports inside functions)" in problems[0]


def test_a_test_may_not_start_reading_another_page_file(repo):
    page_test = "frontend/tests/list.test.mjs"
    reads = 'import { readFileSync } from "node:fs";\nreadFileSync("../src/radio/List.tsx");\n'
    stage(
        repo,
        {
            "frontend/src/radio/List.tsx": "export {};\n",
            "frontend/src/radio/Map.tsx": "export {};\n",
            page_test: reads,
            cc.DEBT_LIST: debt_list({}, {page_test: ["radio/List.tsx"]}),
        },
    )
    git(repo.root, "commit", "-qm", "list")
    stage(repo, {page_test: reads + 'readFileSync("../src/radio/Map.tsx");\n'})
    problems = cc.check_debt(repo)
    assert len(problems) == 1 and f"{page_test}, page files whose text it reads" in problems[0]
    assert "also radio/Map.tsx (CONTRIBUTING.md, Tests)" in problems[0]


def ruff_ignores(*lines):
    """The fixture's pyproject.toml with ruff's per-file ignores given line by line."""
    project = '[project]\nname = "x"\ndependencies = ["numpy>=2"]\n'
    table = "".join(f"{line}\n" for line in lines)
    return f"{project}\n[tool.ruff.lint.per-file-ignores]\n{table}\n[tool.other]\nx = 1\n"


def test_ruff_ignores_take_no_file_or_code_without_a_reason_of_its_own(repo):
    code = "\n".join(f"value_{n} = {n}" for n in range(40)) + "\n"
    stage(
        repo, {"pyproject.toml": ruff_ignores('"src/a.py" = ["BLE001", "C901"]'), "src/a.py": code}
    )
    assert cc.check_lists(repo) == []  # the table begins here
    git(repo.root, "commit", "-qm", "ignores")

    stage(repo, {"pyproject.toml": ruff_ignores('"src/a.py" = ["C901"]')})
    assert cc.check_lists(repo) == []  # one fixed

    stage(repo, {"pyproject.toml": ruff_ignores('"src/a.py" = ["BLE001", "C901", "PT011"]')})
    problems = cc.check_lists(repo)
    assert problems == [problems[0]] and "src/a.py (PT011)." in problems[0]
    assert "# noqa: <code>" in problems[0] and "renames takes its line" in problems[0]

    swapped = ruff_ignores('"src/a.py" = ["C901"]', '"src/b.py" = ["BLE001"]')
    stage(repo, {"pyproject.toml": swapped})  # one fixed, another file added in its place
    problems = cc.check_lists(repo)
    assert problems == [problems[0]] and "src/b.py (BLE001)." in problems[0]

    with_reason = ruff_ignores('"src/c.py" = ["BLE001", "C901"]  # a reason of its own [1]')
    stage(repo, {"pyproject.toml": with_reason})
    assert cc.check_lists(repo) == []
    assert cc.ruff_ignores(with_reason)["src/c.py"][1] == "a reason of its own [1]"

    moved = ruff_ignores('"src/c.py" = ["BLE001", "C901"]')
    stage(repo, {"pyproject.toml": moved})  # a new path that no file was renamed to
    assert "src/c.py (BLE001), src/c.py (C901)" in cc.check_lists(repo)[0]
    assert cc.run_checks(repo) == cc.check_lists(repo)

    rename(repo, "src/a.py", "src/c.py")  # the file renamed: its line follows it, bare
    assert cc.check_lists(repo) == []
    grown = ruff_ignores('"src/c.py" = ["BLE001", "C901", "PT011"]')
    stage(repo, {"pyproject.toml": grown})  # but takes no code it didn't have
    assert "src/c.py (PT011)." in cc.check_lists(repo)[0]


def test_spdx_expressions():
    assert cc.spdx_ok("MIT")
    assert cc.spdx_ok("(MIT OR GPL-3.0-or-later)")
    assert cc.spdx_ok("Apache-2.0 WITH LLVM-exception")
    assert not cc.spdx_ok("MIT AND GPL-2.0-only")
    assert not cc.spdx_ok("LGPL-2.1-or-later")
    assert not cc.spdx_ok(None)


def test_installed_hook_blocks_a_stale_page_and_runs_local_checks(repo):
    (repo.root / "scripts").mkdir()
    shutil.copy(SCRIPT, repo.root / "scripts/commit_checks.py")
    (repo.root / ".git/info").mkdir(exist_ok=True)
    (repo.root / ".git/info/exclude").write_text("scripts/\n")
    assert all(n.startswith("installed") for n in cc.install(repo))

    def commit(*args):
        return subprocess.run(
            ["git", "commit", "-q", *args], cwd=repo.root, capture_output=True, text=True
        )

    # `git commit -a`: the hook sees the temporary index with every tracked change.
    stage(repo, {"frontend/package.json": "{}", "frontend/a.ts": "1"})
    cc.stamp(repo)
    git(repo.root, "add", "-A")
    assert commit("-m", "page").returncode == 0
    write(repo.root, "frontend/a.ts", "2")
    assert "frontend/a.ts" in commit("-am", "edit").stderr
    cc.stamp(repo)
    assert commit("-am", "edit").returncode == 0

    # A clone's own checks, in .git/hooks/pre-commit.local, run after these and can block.
    local = repo.root / ".git/hooks/pre-commit.local"
    local.write_text("#!/bin/sh\necho 'local check says no' >&2\nexit 1\n")
    local.chmod(0o755)
    stage(repo, {"b.md": "x\n"})
    blocked = commit("-m", "b")
    assert blocked.returncode != 0 and "local check says no" in blocked.stderr
    local.unlink()
    assert commit("-m", "b").returncode == 0


def test_the_package_page_lists_exactly_the_locked_packages(repo):
    assert cc.check_package_page(repo) == []  # no lock, nothing to hold
    lock = (
        '[[package]]\nname = "x"\nversion = "0.1"\nsource = { editable = "." }\n\n'
        '[[package]]\nname = "Left_Pad"\nversion = "1.0"\n\n'
        '[[package]]\nname = "right-pad"\nversion = "2.0"\n'
    )
    stage(repo, {"uv.lock": lock})
    problem = cc.check_package_page(repo)[0]
    assert "not on it: left-pad 1.0, right-pad 2.0" in problem
    assert "scripts/licence_table.py" in problem
    head = "| Package | Version | Licence |\n|---|---|---|\n"
    stage(
        repo,
        {"docs/PYTHON_PACKAGES.md": head + "| left-pad | 1.0 | MIT |\n| right-pad | 1.9 | MIT |\n"},
    )
    problem = cc.check_package_page(repo)[0]
    assert (
        "not on it: right-pad 2.0" in problem and "on it but not locked: right-pad 1.9" in problem
    )
    stage(
        repo,
        {"docs/PYTHON_PACKAGES.md": head + "| left_pad | 1.0 | MIT |\n| right-pad | 2.0 | MIT |\n"},
    )
    assert cc.check_package_page(repo) == []


def test_a_device_product_or_an_issue_number_is_caught(repo):
    stage(repo, {"tests/test_x.py": 'NAME = "Someone\'s AirPods"\n# kept (B999)\nB49 = 1\n'})
    problems = cc.check_public_words(repo)
    assert len(problems) == 2
    assert "tests/test_x.py:1" in problems[0] and "product" in problems[0]
    assert "tests/test_x.py:2" in problems[1] and "issue number" in problems[1]


def test_generic_device_names_pass(repo):
    stage(repo, {"tests/test_x.py": 'NAME = "Built-in Microphone"\nB41 = band("sw-41m")\n'})
    assert cc.check_public_words(repo) == []
