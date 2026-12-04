# SPDX-License-Identifier: Apache-2.0
"""The user guides ship inside the package and Wavescribe serves them, read-only, so they read
with no internet: which guides, how they are packaged, their sections and anchors (GitHub's),
the routes, and that every doc the page or a sentence of the program names is one of them."""

import ast
import http.client
import json
import re
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.support.build import ROOT, force_include
from tests.support.elsewhere import ElsewhereConnection
from tests.support.web import idle_server
from wavescribe import guides
from wavescribe.guides import GUIDES

TRACKED = [g for g in GUIDES if g.tracked]
FILES = {g.file for g in TRACKED}  # the guides in docs/
# Docs for the people who work on Wavescribe: never shipped or served. Nor is any file of docs/
# that git doesn't track (``untracked_docs``), such as notes kept only on one machine.
NOT_GUIDES = {"ARCHITECTURE.md", "DESIGN.md", "PRODUCT.md", "MEASUREMENTS.md", "PYTHON_PACKAGES.md"}


def tracked(*paths: str) -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "--", *paths], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return set(out.split())


def untracked_docs() -> list[str]:
    """Every file in docs/ that git doesn't track, ignored ones included, relative to docs/."""
    out = subprocess.run(
        ["git", "ls-files", "--others", "-z", "--", "docs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p.removeprefix("docs/") for p in out.split("\0") if p]


def guide_images() -> dict[str, list[str]]:
    """{guide file: the images it shows, as written}."""
    return {
        g.file: guides.images((ROOT / "docs" / g.file).read_text(encoding="utf-8")) for g in TRACKED
    }


# -- which guides, and the package ---------------------------------------------------------


def test_the_guides_are_listed_once_in_order_each_for_an_audience() -> None:
    assert [g.id for g in GUIDES] == [
        "mac-app",
        "getting-started",
        "features",
        "hardware",
        "radio",
        "terms",
        "feed",
        "commands",
        "models",
        "licensing",
        "agent-tools",
        "api",
    ]
    assert len({g.file for g in GUIDES}) == len(GUIDES)
    starting = {g.id for g in GUIDES if g.audience == "starting"}
    assert starting == {"mac-app", "getting-started", "features", "hardware", "radio", "terms"}
    assert [g.id for g in GUIDES if not g.tracked] == ["mac-app"]
    assert {g.audience for g in GUIDES} == {"starting", "developers"}
    assert not FILES & NOT_GUIDES


def test_every_guide_is_tracked_and_the_wheel_carries_it_under_wavescribe_guides() -> None:
    mapped = force_include()
    in_git = tracked("docs")
    for g in TRACKED:
        assert (ROOT / "docs" / g.file).is_file(), g.file
        assert f"docs/{g.file}" in in_git, f"{g.file} isn't tracked"
        assert mapped.get(f"docs/{g.file}") == f"wavescribe/docs/{g.file}"


def test_the_wheel_carries_no_other_doc() -> None:
    images = {
        f"docs/{r}"
        for found in guide_images().values()
        for s in found
        if (r := guides.relative(s)) is not None
    }
    allowed = {f"docs/{f}" for f in FILES} | images
    docs = {k for k in force_include() if not k.startswith("config/")}
    assert docs <= allowed, f"shipped but not a guide: {sorted(docs - allowed)}"
    for source in docs:
        assert force_include()[source] == "wavescribe/docs/" + source.removeprefix("docs/")
    assert not any(Path(k).name in NOT_GUIDES for k in force_include())
    assert not {f"docs/{p}" for p in untracked_docs()} & set(force_include())


def test_every_image_a_guide_shows_is_relative_tracked_and_shipped() -> None:
    mapped, in_git = force_include(), tracked("docs")
    for file, found in guide_images().items():
        for src in found:
            rel = guides.relative(src)
            assert rel is not None, f"{file} shows {src!r}: not a relative path inside docs/"
            assert (ROOT / "docs" / rel).is_file(), f"{file} shows {src!r}, which isn't there"
            assert f"docs/{rel}" in in_git, f"{file} shows {src!r}, which isn't tracked"
            assert mapped.get(f"docs/{rel}") == f"wavescribe/docs/{rel}", rel


def test_images_are_found_in_markdown_and_html_and_only_inside_the_folder_count() -> None:
    text = (
        '![a](img/wave.png) and ![b](<img/my wave.png> "title")\n'
        '<img alt="c" src="pic.svg"> `![nor](span.png)`\n```\n![not shown](code.png)\n```\n'
        "![d](https://example.org/x.png) ![e](../up.png) ![f](/abs.png)"
        " ![g](notes.md)\n"
    )
    found = guides.images(text)
    assert "code.png" not in found and "span.png" not in found
    assert [guides.relative(s) for s in found] == [
        "img/wave.png",
        "img/my wave.png",
        "pic.svg",
        None,
        None,
        None,
        None,
    ]
    assert guides.relative("img/a%20b.png") == "img/a b.png"
    assert guides.relative("%2e%2e/x.png") is None
    assert guides.relative("./img/./a.PNG") == "img/a.PNG"


# -- every doc the page or the program names ships -----------------------------------------


def test_every_doc_the_page_links_to_is_shipped() -> None:
    named: dict[str, set[str]] = {}
    for f in (ROOT / "frontend" / "src").rglob("*"):
        if f.suffix not in (".ts", ".tsx") or not f.is_file():
            continue
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"docUrl\(\s*[\"'`]([A-Za-z_]+\.md)|docs/([A-Za-z_]+\.md)", text):
            named.setdefault(m[1] or m[2], set()).add(f.name)
    assert named, "the page names no doc: has the pattern changed?"
    # The guides in docs/, and the one a packaged build adds (the page links to it only there).
    listed = {g.file for g in GUIDES}
    assert set(named) <= listed, {d: sorted(w) for d, w in named.items() if d not in listed}
    assert "MAC_APP.md" in named


# Sentences of the program that name a doc that doesn't ship, each with why that is right.
# None today.
NAMED_BUT_NOT_SHIPPED: dict[str, str] = {}


def docstrings(tree: ast.AST) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                out.add(id(first.value))
    return out


def test_every_doc_a_sentence_of_the_program_names_is_shipped() -> None:
    """Strings of the server, the CLI and doctor (not docstrings or comments) that name
    docs/X.md: a person reads them, so X must be one of the guides that come with it."""
    named: dict[str, list[str]] = {}
    for f in sorted((ROOT / "src" / "wavescribe").rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        skip = docstrings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) not in skip:
                for m in re.finditer(r"docs/([A-Z_]+)\.md", node.value):
                    where = f"{f.relative_to(ROOT)}:{node.lineno}"
                    named.setdefault(f"{m[1]}.md", []).append(where)
    assert "RADIO.md" in named, "no sentence names a doc: has the pattern changed?"
    missing = {d: w for d, w in named.items() if d not in FILES and d not in NAMED_BUT_NOT_SHIPPED}
    assert not missing, f"sentences name docs that don't ship: {missing}"


# -- sections and anchors ------------------------------------------------------------------

# Real headings of the guides, and the anchor GitHub gives each (read off github.com's rendering
# of the published guides).
GITHUB = [
    (
        "## Will it fit? (Settings → Languages and models)",
        "will-it-fit-settings--languages-and-models",
    ),
    ("### 2. The command line: `--json` and `follow`", "2-the-command-line---json-and-follow"),
    ("## Pull: `/feed/v1`", "pull-feedv1"),
    ("### Model registry rules (`models.toml`)", "model-registry-rules-modelstoml"),
    ("## Page dependencies (npm)", "page-dependencies-npm"),
    ("### `wavescribe models list`", "wavescribe-models-list"),
    ("## 10. What Wavescribe keeps, and why", "10-what-wavescribe-keeps-and-why"),
    ("## 9. Use a radio receiver (SDR)", "9-use-a-radio-receiver-sdr"),
    ("## What an agent can't do, and why", "what-an-agent-cant-do-and-why"),
    ("## Event format (version 1)", "event-format-version-1"),
    ("## Connecting it: the SMA trap", "connecting-it-the-sma-trap"),
    ("## Listen only, transcribe, or translate", "listen-only-transcribe-or-translate"),
]


@pytest.mark.parametrize(("heading", "anchor"), GITHUB)
def test_a_heading_gets_the_anchor_github_gives_it(heading: str, anchor: str) -> None:
    _, sections = guides.outline(heading + "\n")
    assert [s["anchor"] for s in sections] == [anchor]


def test_anchors_drop_punctuation_keep_letters_of_any_script_and_count_repeats() -> None:
    text = (
        "# Questions\n\n## Questions\n\n## Q&A & more\n\n### Été — résumé\n\n"
        "## Questions\n\n## See [the radio guide](RADIO.md) ##\n\n## snake_case *and* \\#1\n"
        "\n## Новини та оголошення\n"
    )
    title, sections = guides.outline(text)
    assert title == "Questions"
    assert [(s["anchor"], s["level"]) for s in sections] == [
        ("questions-1", 2),
        ("qa--more", 2),
        ("été--résumé", 3),
        ("questions-2", 2),
        ("see-the-radio-guide", 2),
        ("snake_case-and-1", 2),
        ("новини-та-оголошення", 2),
    ]
    assert sections[1]["title"] == "Q&A & more"
    assert sections[4]["title"] == "See the radio guide"


def test_headings_inside_fenced_code_are_not_sections() -> None:
    text = (
        '```toml\n# mode = "nfm"\n## not a heading\n```\n# Real title\n'
        "~~~~\n## nor this\n```\n~~~~\n## A section\n    ## indented code\n"
    )
    title, sections = guides.outline(text)
    assert title == "Real title"
    assert [s["title"] for s in sections] == ["A section"]


def anchors(file: str) -> set[str]:
    text = (ROOT / "docs" / file).read_text(encoding="utf-8")
    title, sections = guides.outline(text)
    return {s["anchor"] for s in sections} | {guides.slug(title or "")}


def test_every_link_to_a_section_of_a_guide_names_one() -> None:
    """The README's and the guides' own links (``docs/RADIO.md#looking-around``, ``#exit-codes``)
    name sections the outline has, so a reader can take them as GitHub does."""
    assert "looking-around" in anchors("RADIO.md")
    assert "finding-stations" in anchors("RADIO.md")
    link = re.compile(r"\]\((?:(?:docs/)?([A-Z_]+\.md))?#([^)\s]+)\)")
    sources = [("README.md", ROOT / "README.md")] + [(f, ROOT / "docs" / f) for f in FILES]
    broken = []
    for name, path in sources:
        for m in link.finditer(path.read_text(encoding="utf-8")):
            target = m[1] or (name if name in FILES else None)
            if target in FILES and m[2] not in anchors(target):
                broken.append(f"{name}: {target}#{m[2]}")
    assert not broken


def test_every_link_the_program_gives_to_a_section_of_a_guide_names_one() -> None:
    """The page's links into a guide (``docUrl("RADIO.md#the-law-where-you-are")``, Help's
    ``guide:`` lines) and the program's messages that cite one (``docs/RADIO.md#…``) name
    sections the guide has, so Help opens where it says."""
    link = re.compile(r"\b([A-Z][A-Z_]+\.md)#([a-z0-9][a-z0-9-]*)")
    sources = [
        *(ROOT / "frontend" / "src").rglob("*.ts*"),
        *(ROOT / "src" / "wavescribe").rglob("*.py"),
    ]
    found, broken = 0, []
    for path in sources:
        for m in link.finditer(path.read_text(encoding="utf-8")):
            if m[1] in FILES:
                found += 1
                if m[2] not in anchors(m[1]):
                    broken.append(f"{path.relative_to(ROOT)}: {m[1]}#{m[2]}")
    assert found > 40, "the program links to few sections: has the pattern changed?"
    assert not broken


def test_every_guide_has_a_title_and_unique_anchors() -> None:
    for g in TRACKED:
        one = guides.read(g.id)
        assert one is not None and one["title"] and one["title"] != g.id, g.file
        found = [s["anchor"] for s in one["sections"]]
        assert found and len(found) == len(set(found)), g.file


# -- reading once per change ---------------------------------------------------------------


def test_a_guide_is_read_once_and_again_when_it_changes(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "RADIO.md").write_text("# Radio\n\n## One\n", encoding="utf-8")
    monkeypatch.setattr(guides, "roots", lambda: [tmp_path])
    parsed = []
    real = guides._parse_guide
    monkeypatch.setattr(guides, "_parse_guide", lambda f: parsed.append(f) or real(f))
    assert guides.read("radio")["sections"][0]["anchor"] == "one"
    assert guides.read("radio")["title"] == "Radio"
    assert len(parsed) == 1
    (tmp_path / "RADIO.md").write_text("# Radio\n\n## One more\n", encoding="utf-8")
    assert guides.read("radio")["sections"][0]["anchor"] == "one-more"
    assert len(parsed) == 2


# -- the routes ----------------------------------------------------------------------------


def get(server, path: str, *, elsewhere: bool = False) -> tuple[int, str, bytes]:
    conn = (
        ElsewhereConnection(server)
        if elsewhere
        else http.client.HTTPConnection(*server.server_address, timeout=10)
    )
    conn.request("GET", path)
    resp = conn.getresponse()
    return resp.status, resp.getheader("Content-Type") or "", resp.read()


def raw_status(server, path: bytes) -> bytes:
    with socket.create_connection(server.server_address, timeout=10) as conn:
        conn.sendall(b"GET " + path + b" HTTP/1.0\r\n\r\n")
        return conn.makefile("rb").readline().split()[1]


def test_the_index_and_one_guide_as_shipped() -> None:
    server, hub = idle_server()
    try:
        status, kind, body = get(server, "/api/guides")
        assert status == 200 and kind.startswith("application/json")
        listed = json.loads(body)["guides"]
        assert [g["id"] for g in listed] == [g.id for g in TRACKED]
        for entry, g in zip(listed, TRACKED, strict=True):
            assert set(entry) == {"id", "file", "title", "audience", "sections"}
            assert entry["file"] == g.file and entry["audience"] == g.audience
            assert all(set(s) == {"anchor", "title", "level"} for s in entry["sections"])
        assert listed[0]["title"] == "Getting started"

        status, kind, body = get(server, "/api/guides/radio")
        one = json.loads(body)
        assert status == 200
        assert set(one) == {"id", "file", "title", "audience", "markdown", "sections"}
        assert one["markdown"] == (ROOT / "docs" / "RADIO.md").read_text(encoding="utf-8")
        assert one["audience"] == "starting"
        assert {"looking-around", "finding-stations"} <= {s["anchor"] for s in one["sections"]}
        assert json.loads(get(server, "/api/guides/feed")[2])["audience"] == "developers"
        api = json.loads(get(server, "/api/guides/api")[2])  # what the strings name: docs/API.md
        assert api["audience"] == "developers" and "tokens-that-make-tokens" in {
            s["anchor"] for s in api["sections"]
        }

        status, kind, body = get(server, "/api/guides/architecture")
        assert status == 404 and kind.startswith("application/json")
        assert json.loads(body) == {"error": "no such guide", "code": "not_found"}
        assert get(server, "/api/guides/radio/RADIO.md")[0] == 404  # not an image
        assert get(server, "/api/guides/radio/../ARCHITECTURE.md")[0] == 404
    finally:
        hub.close()
        server.shutdown()


def test_the_lan_reads_the_guides_and_a_proxy_needs_a_token() -> None:
    server, hub = idle_server(behind_proxy=True)
    try:
        assert get(server, "/api/guides")[0] == 401  # as the page's other data
    finally:
        hub.close()
        server.shutdown()
    server, hub = idle_server()
    try:
        assert get(server, "/api/guides/hardware", elsewhere=True)[0] == 200
    finally:
        hub.close()
        server.shutdown()


def test_no_untracked_file_of_docs_is_listed_or_served() -> None:
    """Files kept in docs/ on one machine only (git doesn't track them) are never listed or
    served. A clean clone has none; the stand-in in the next test is always there."""
    server, hub = idle_server()
    try:
        listed = json.loads(get(server, "/api/guides")[2])["guides"]
        for path in untracked_docs():
            name, stem = Path(path).name, Path(path).stem
            assert name not in FILES and all(g["file"] != name for g in listed), path
            for asked in (stem, stem.lower(), stem.lower().replace("_", "-"), name):
                assert get(server, f"/api/guides/{asked}")[0] == 404, path
            assert get(server, f"/api/guides/getting-started/{path}")[0] == 404, path
    finally:
        hub.close()
        server.shutdown()


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'


def test_images_a_guide_shows_are_served_and_nothing_else(tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / "docs"
    (folder / "img").mkdir(parents=True)
    (folder / "drafts").mkdir()
    (folder / "GETTING_STARTED.md").write_text(
        '# Start here\n\n## Look\n\n![a wave](img/wave.png)\n<img src="pic.svg" alt="">\n'
        "![up](../outside.png) ![doc](LOCAL_NOTES.md) ![link](img/link.png)\n",
        encoding="utf-8",
    )
    (folder / "img" / "wave.png").write_bytes(PNG)
    (folder / "pic.svg").write_bytes(SVG)
    (folder / "drafts" / "notes.png").write_bytes(PNG)
    (tmp_path / "outside.png").write_bytes(PNG)
    (folder / "img" / "link.png").symlink_to(tmp_path / "outside.png")
    # A file kept beside the guides on one machine only: never listed or served.
    (folder / "LOCAL_NOTES.md").write_text("# Local only\n\n## Private\n", encoding="utf-8")
    monkeypatch.setattr(guides, "roots", lambda: [folder])
    server, hub = idle_server()
    try:
        listed = json.loads(get(server, "/api/guides")[2])["guides"]
        assert [g["id"] for g in listed] == ["getting-started"]  # only what is there
        assert get(server, "/api/guides/getting-started/img/wave.png") == (200, "image/png", PNG)
        assert get(server, "/api/guides/getting-started/pic.svg") == (200, "image/svg+xml", SVG)
        for path in (
            "/api/guides/getting-started/../outside.png",
            "/api/guides/getting-started/%2e%2e/outside.png",
            "/api/guides/getting-started//etc/hosts.png",
            "/api/guides/getting-started/LOCAL_NOTES.md",
            "/api/guides/getting-started/drafts/notes.png",  # not shown by the guide
            "/api/guides/getting-started/img/link.png",  # points out of the folder
            "/api/guides/hardware/img/wave.png",  # a guide that isn't there
            "/api/guides/local-notes",
            "/api/guides/LOCAL_NOTES",
            "/api/guides/LOCAL_NOTES.md",
            "/api/guides/hardware",
        ):
            status, kind, body = get(server, path)
            assert status == 404 and kind.startswith("application/json"), path
            assert b"Private" not in body and b"Local only" not in body
        assert raw_status(server, b"/api/guides/getting-started/..%2fLOCAL_NOTES.md") == b"404"
    finally:
        hub.close()
        server.shutdown()


# -- the wheel -----------------------------------------------------------------------------


def test_the_built_wheel_carries_the_guides_and_reads_them_there(tmp_path: Path) -> None:
    """Builds the wheel offline (about a second) and reads the guides from it, as an installed
    package does. Skipped where uv is missing or can't build without the network."""
    if shutil.which("uv") is None:
        pytest.skip("needs uv")
    built = subprocess.run(
        ["uv", "build", "--wheel", "--offline", "--out-dir", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if built.returncode != 0:
        if re.search(r"offline|network|cache", built.stderr, re.IGNORECASE):
            pytest.skip("the wheel can't be built offline here: " + built.stderr[-300:])
        pytest.fail(built.stderr)
    wheel = next(tmp_path.glob("wavescribe-*.whl"))
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
        inside = {n for n in names if n.startswith("wavescribe/docs/")}
        assert inside == {f"wavescribe/docs/{f}" for f in FILES}
        for f in FILES:
            assert z.read(f"wavescribe/docs/{f}") == (ROOT / "docs" / f).read_bytes()
        assert not any(Path(n).name in NOT_GUIDES for n in names)
        assert not any(n.endswith(f"/{p}") for p in untracked_docs() for n in names)
        z.extractall(tmp_path / "site")
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import json; from wavescribe import guides; "
        "print(json.dumps([guides.__file__, str(guides.locate('RADIO.md')[1]), "
        "[g['id'] for g in guides.index()]]))"
    )
    ran = subprocess.run(
        [sys.executable, "-I", "-c", code, str(tmp_path / "site")],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    module, radio, ids = json.loads(ran.stdout)
    site = (tmp_path / "site").resolve()
    assert Path(module).resolve() == site / "wavescribe" / "guides.py"
    assert Path(radio).resolve() == site / "wavescribe" / "docs" / "RADIO.md"
    assert ids == [g.id for g in TRACKED]


def test_a_guide_a_packaged_build_adds_is_listed_first_from_the_package_only(
    tmp_path: Path, monkeypatch
) -> None:
    package, folder = tmp_path / "package", tmp_path / "folder"
    for root in (package, folder):
        root.mkdir()
        (root / "GETTING_STARTED.md").write_text("# Getting started\n\n## One\n")
    monkeypatch.setattr(guides, "roots", lambda: [package, folder])
    # Only in a Wavescribe folder's docs/, it is neither listed nor read.
    (folder / "MAC_APP.md").write_text("# Not this one\n\n## Two\n")
    assert [g["id"] for g in guides.index()] == ["getting-started"]
    assert guides.read("mac-app") is None
    # In the package's own folder, it comes first.
    (package / "MAC_APP.md").write_text("# The app\n\n## Removing it\n")
    listed = guides.index()
    assert [g["id"] for g in listed] == ["mac-app", "getting-started"]
    assert listed[0]["title"] == "The app" and listed[0]["audience"] == "starting"
    assert [s["anchor"] for s in listed[0]["sections"]] == ["removing-it"]
