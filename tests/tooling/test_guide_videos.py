# SPDX-License-Identifier: Apache-2.0
"""The short videos for each screen: listed from the manifest that comes with this version (none
listed without one, nothing fetched to list them), installed from the folder that comes with
Wavescribe or the downloaded copy only when each file's sha256 matches, downloaded as one set
over https only, removed from the downloaded copy only, and served from this Mac alone: one
range of bytes at most, only the files the list names, never through a link. The files are made
up here and the host is a stand-in on this machine."""

from __future__ import annotations

import hashlib
import http.client
import http.server
import json
import logging
import os
import sys
import threading
import urllib.error
from pathlib import Path
from typing import Any, ClassVar

import pytest

from tests.support.app import Running, make_app
from tests.support.http_server import LocalHTTPServer
from tests.support.wait import wait_for
from wavescribe import guide_videos as gv
from wavescribe import partfiles, platform, terms
from wavescribe.registry import ModelError, _OnlySchemes, fetch_pinned

FILES = {
    "listen.mp4": b"\x00\x00\x00\x18ftypmp42 not really a video " * 40,
    "listen.vtt": b"WEBVTT\n\n00:00.000 --> 00:02.000\nThe Listen screen.\n",
    "listen.jpg": b"\xff\xd8\xff\xe0 a still " * 10,
    "radio.mp4": b"\x00\x00\x00\x18ftypmp42 another made-up video " * 30,
    "radio.vtt": b"WEBVTT\n\n00:00.000 --> 00:02.000\nThe Radio screen.\n",
    "radio.jpg": b"\xff\xd8\xff\xe0 another still " * 10,
}


def pin(name: str, body: bytes | None = None) -> str:
    body = FILES[name] if body is None else body
    return f'{{ sha256 = "{hashlib.sha256(body).hexdigest()}", bytes = {len(body)} }}'


def manifest_text(base: str, *, radio_extra: str = "") -> str:
    def video(screen: str, extra: str = "") -> str:
        pins = "".join(f"{ext} = {pin(f'{screen}.{ext}')}\n" for ext in ("mp4", "vtt", "jpg"))
        return f'[[video]]\nscreen = "{screen}"\nduration_s = 38\n{extra}{pins}'

    return (
        f'made_on = "0.2.0"\nsource = "the project"\nlicence = "CC-BY-4.0"\n'
        f'licence_url = "https://licences.example/cc-by-4.0"\nbase = "{base}"\n\n'
        + video("listen")
        + "\n"
        + video("radio", radio_extra)
    )


@pytest.fixture
def listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A manifest naming two screens, published at a stand-in address that is never reached."""

    def write(base: str = "https://videos.example/0.2.0/", **kw: Any) -> Path:
        path = tmp_path / "guide_videos.toml"
        path.write_text(manifest_text(base, **kw), encoding="utf-8")
        monkeypatch.setattr(gv, "MANIFEST", path)
        return path

    monkeypatch.delenv(gv.SHIPPED_ENV, raising=False)
    write()
    return write


def put(folder: Path, *names: str, body: bytes | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(FILES[name] if body is None else body)


ALL_LISTEN = ("listen.mp4", "listen.vtt", "listen.jpg")
ALL_RADIO = ("radio.mp4", "radio.vtt", "radio.jpg")


# -- the list ---------------------------------------------------------------------------------


def test_with_no_list_nothing_is_offered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gv, "MANIFEST", tmp_path / "none.toml")
    out = gv.view(tmp_path / "data")
    assert out["videos"] == [] and out["total_mb"] == 0 and out["source"] is None
    with pytest.raises(gv.VideoError) as refused:
        gv.Videos(tmp_path / "data").start()
    assert refused.value.code == "not_listed"


@pytest.mark.parametrize(
    "wrong",
    [
        ("https://videos.example/", "http://videos.example/"),  # https only
        ("duration_s = 38\n", ""),  # a video with no length
        ('screen = "radio"', 'screen = "listen"'),  # a screen twice
        ('screen = "radio"', 'screen = "../radio"'),  # not a screen id
        ('made_on = "0.2.0"', 'made_on = "soon"'),  # not a version
    ],
)
def test_a_list_that_is_wrong_anywhere_offers_nothing(listed, wrong, caplog) -> None:
    path = listed()
    path.write_text(path.read_text().replace(*wrong, 1), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="wavescribe.guide_videos"):
        assert gv.load() is None
    assert "can't be read, so none is offered" in caplog.text


def test_each_video_says_whether_it_was_recorded_on_its_screen_as_it_is(listed) -> None:
    listed(radio_extra='made_on = "0.1.0"\nchanged_in = "0.2.0a1"\n')
    rows = {v["screen"]: v for v in gv.view(Path("unused"))["videos"]}
    assert (rows["listen"]["made_on"], rows["listen"]["current"]) == ("0.2.0", True)
    assert (rows["radio"]["made_on"], rows["radio"]["current"]) == ("0.1.0", False)
    assert gv.version_key("0.2.0a1") < gv.version_key("0.2.0") < gv.version_key("0.2.0.post1")
    assert gv.version_key("0.2.dev1") < gv.version_key("0.2a1") and gv.version_key(
        "1.0"
    ) == gv.version_key("1")


def test_the_command_line_says_where_each_is_calling_the_machine_what_it_is(
    listed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Here one that isn't a Mac: the listing and the help call it a computer."""
    from wavescribe.cli import build_parser, main

    monkeypatch.setattr(platform, "MACHINE", "computer")
    data = tmp_path / "data"
    put(data / "guides" / "videos", *ALL_LISTEN)
    assert main(["guides", "videos", "--data", str(data), "list"]) == 0
    out = capsys.readouterr().out
    assert "  listen: 38 s, " in out and "MB, on this computer (downloaded)\n" in out
    assert "MB, not on this computer\n" in out and "Mac" not in out
    with pytest.raises(SystemExit):
        build_parser().parse_args(["guides", "videos", "--help"])
    assert "which videos this version lists, and which are on this computer" in (
        " ".join(capsys.readouterr().out.split())
    )


# -- where they are ---------------------------------------------------------------------------


def test_a_video_is_installed_from_either_place_only_when_its_files_match(
    listed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, shipped = tmp_path / "data", tmp_path / "app-videos"
    put(shipped, *ALL_LISTEN)
    put(shipped, *ALL_RADIO[1:])
    put(shipped, "radio.mp4", body=b"x" * len(FILES["radio.mp4"]))  # another version's: same size
    monkeypatch.setenv(gv.SHIPPED_ENV, str(shipped))
    rows = {v["screen"]: v for v in gv.view(data)["videos"]}
    assert (rows["listen"]["installed"], rows["listen"]["where"]) == (True, "shipped")
    assert rows["radio"]["installed"] is False
    out = gv.view(data)
    assert out["left_mb"] == gv.mb(len(FILES["radio.mp4"])) and out["removable"] is False

    put(gv.folder(data), "radio.mp4")
    out = gv.view(data)
    rows = {v["screen"]: v for v in out["videos"]}
    assert rows["radio"]["installed"] is True and out["left_mb"] == 0 and out["removable"]

    before = {p.name: p.read_bytes() for p in shipped.iterdir()}
    freed = gv.remove_downloaded(data)
    assert freed == len(FILES["radio.mp4"]) and not gv.folder(data).exists()
    assert {p.name: p.read_bytes() for p in shipped.iterdir()} == before  # never touched
    monkeypatch.setenv(gv.SHIPPED_ENV, str(shipped / "listen.mp4"))  # not a folder: not used
    assert gv.shipped() is None and not any(v["installed"] for v in gv.view(data)["videos"])


def test_a_link_in_the_downloaded_copy_is_never_counted_or_served(listed, tmp_path: Path) -> None:
    data, elsewhere = tmp_path / "data", tmp_path / "elsewhere"
    put(elsewhere, *ALL_LISTEN)
    here = gv.folder(data)
    here.mkdir(parents=True)
    for name in ALL_LISTEN:
        (here / name).symlink_to(elsewhere / name)
    assert not gv.view(data)["videos"][0]["installed"]
    assert gv.open_file(data, "listen.mp4") is None
    gv.remove_downloaded(data)  # the links go, what they pointed at stays
    assert not here.exists() and all((elsewhere / n).exists() for n in ALL_LISTEN)


def test_where_the_system_has_no_file_locks_a_download_goes_on_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "fcntl", None)  # as on Windows
    part = tmp_path / f"listen.mp4.0123456789abcdef{partfiles.SUFFIX}"
    with partfiles.held(part) as f, partfiles.held(part) as again:
        f.write(b"one")
        f.flush()
        again.write(b"two")
    assert part.read_bytes() == b"onetwo"


def test_a_copy_being_downloaded_isnt_removed(listed, tmp_path: Path) -> None:
    data = tmp_path / "data"
    part = gv.folder(data) / f"listen.mp4.0123456789abcdef{partfiles.SUFFIX}"
    part.parent.mkdir(parents=True)
    held, release = threading.Event(), threading.Event()

    def hold() -> None:
        with partfiles.held(part):
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    try:
        assert held.wait(5)
        with pytest.raises(gv.VideoError) as refused:
            gv.remove_downloaded(data)
        assert refused.value.code == "downloading" and part.exists()
    finally:
        release.set()
        t.join()


# -- serving them -----------------------------------------------------------------------------


@pytest.fixture
def node(listed, tmp_path: Path):
    r = Running(make_app(tmp_path, stations={}))
    put(r.app.videos.data_dir / "guides" / "videos", *ALL_LISTEN)
    try:
        yield r
    finally:
        r.close()


def get(node: Running, path: str, rng: str | None = None) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection(*node.server.server_address, timeout=15)
    conn.request("GET", path, headers={"Range": rng} if rng else {})
    resp = conn.getresponse()
    resp.body = resp.read()  # type: ignore[attr-defined]
    return resp


def test_a_file_is_served_whole_or_one_range_with_fixed_types(node) -> None:
    video = FILES["listen.mp4"]
    whole = get(node, "/api/guides/video/listen.mp4")
    assert (whole.status, whole.body) == (200, video)  # type: ignore[attr-defined]
    assert whole.getheader("Content-Type") == "video/mp4"
    assert whole.getheader("X-Content-Type-Options") == "nosniff"
    assert whole.getheader("Accept-Ranges") == "bytes"
    part = get(node, "/api/guides/video/listen.mp4", "bytes=2-9")
    assert (part.status, part.body) == (206, video[2:10])  # type: ignore[attr-defined]
    assert part.getheader("Content-Range") == f"bytes 2-9/{len(video)}"
    tail = get(node, "/api/guides/video/listen.mp4", "bytes=-5")
    assert (tail.status, tail.body) == (206, video[-5:])  # type: ignore[attr-defined]
    rest = get(node, "/api/guides/video/listen.mp4", f"bytes={len(video) - 3}-")
    assert rest.body == video[-3:]  # type: ignore[attr-defined]
    beyond = get(node, "/api/guides/video/listen.mp4", f"bytes=1-{len(video) + 99}")
    assert beyond.body == video[1:]  # type: ignore[attr-defined]  # cut at the end
    captions = get(node, "/api/guides/video/listen.vtt")
    assert captions.getheader("Content-Type") == "text/vtt; charset=utf-8"
    assert get(node, "/api/guides/video/listen.jpg").getheader("Content-Type") == "image/jpeg"


@pytest.mark.parametrize(
    "rng", ["bytes=0-1,4-5", "bytes=x-", "bytes=5-2", "items=0-1", "bytes=-", "bytes = 0-1"]
)
def test_several_ranges_or_a_malformed_one_is_answered_whole(node, rng: str) -> None:
    resp = get(node, "/api/guides/video/listen.mp4", rng)
    assert (resp.status, resp.body) == (200, FILES["listen.mp4"])  # type: ignore[attr-defined]


@pytest.mark.parametrize("rng", ["bytes=999999-", "bytes=-0"])
def test_a_range_past_the_end_is_416(node, rng: str) -> None:
    resp = get(node, "/api/guides/video/listen.mp4", rng)
    assert resp.status == 416 and resp.body == b""  # type: ignore[attr-defined]
    assert resp.getheader("Content-Range") == f"bytes */{len(FILES['listen.mp4'])}"


@pytest.mark.parametrize(
    "name",
    [
        "radio.mp4",  # listed, not on this Mac
        "other.mp4",  # not listed
        "listen.mov",
        "listen.mp4.part",
        "LISTEN.mp4",
        "..%2Flisten.mp4",
        "%2e%2e/%2e%2e/guide_videos.toml",
        "listen%2Emp4",
        "a%2Flisten.mp4",
        "../../../guide_videos.toml",
        "listen.mp4%00",
        "/etc/hosts",
    ],
)
def test_anything_but_a_listed_file_on_this_mac_is_404_without_a_path(node, name: str) -> None:
    resp = get(node, f"/api/guides/video/{name}")
    assert resp.status == 404
    assert b"/" not in resp.body.replace(b"/api", b"")  # type: ignore[attr-defined]
    assert str(node.app.videos.data_dir).encode() not in resp.body  # type: ignore[attr-defined]


def test_a_video_not_here_says_so_calling_the_machine_what_it_is(
    node, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(platform, "MACHINE", "computer")
    resp = get(node, "/api/guides/video/radio.mp4")  # listed, not here
    assert resp.status == 404
    assert json.loads(resp.body) == {  # type: ignore[attr-defined]  # get() keeps the body read
        "error": "no such video on this computer",
        "code": "not_found",
    }


def test_a_token_in_a_videos_address_is_refused_and_logs_keep_no_query(node) -> None:
    from wavescribe.web.server import VIDEO_NO_URL_TOKEN, _without_secrets

    resp = get(node, "/api/guides/video/listen.mp4?token=wsk_secret")
    assert resp.status == 401 and VIDEO_NO_URL_TOKEN.encode() in resp.body  # type: ignore[attr-defined]
    assert b"wsk_secret" not in resp.body  # type: ignore[attr-defined]
    line = '"GET /api/guides/video/listen.mp4?ticket=wsk_t&x=1 HTTP/1.1" 206 -'
    assert _without_secrets(line) == '"GET /api/guides/video/listen.mp4 HTTP/1.1" 206 -'
    assert _without_secrets('"GET /api/events?ticket=wsk_t&since=4 HTTP/1.1" 200 -') == (
        '"GET /api/events?ticket=…&since=4 HTTP/1.1" 200 -'
    )
    assert "wsk_a" not in _without_secrets('"GET /feed/v1/events?x=1&token=wsk_a HTTP/1.1" 200 -')


def test_a_link_placed_in_the_downloaded_copy_is_404(node, tmp_path: Path) -> None:
    here = node.app.videos.data_dir / "guides" / "videos"
    secret = tmp_path / "secret.mp4"
    secret.write_bytes(FILES["listen.mp4"])
    (here / "listen.mp4").unlink()
    (here / "listen.mp4").symlink_to(secret)
    assert get(node, "/api/guides/video/listen.mp4").status == 404


def test_listing_and_serving_them_reach_nothing_outside_this_mac(node) -> None:
    from tests.support.elsewhere import _outside

    tried: list[Any] = []
    connect = __import__("socket").socket.connect

    def guarded(sock: Any, addr: Any) -> Any:
        if _outside(addr):
            tried.append(addr)
            raise OSError("outside")
        return connect(sock, addr)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(__import__("socket").socket, "connect", guarded)
        status, out = node.call("GET", "/api/v1/guides/videos")
        assert status == 200 and out["videos"][0]["installed"]
        assert get(node, "/api/guides/video/listen.mp4").status == 200
    assert tried == []


# -- downloading them -------------------------------------------------------------------------


class Host(http.server.BaseHTTPRequestHandler):
    """The stand-in for where the files are published: ``/v/<name>``, ``/moved/<name>`` sends
    it on to ``to`` + name."""

    files: ClassVar[dict[str, bytes]] = {}
    to = ""
    agents: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.agents.append(self.headers.get("User-Agent", ""))
        name = self.path.rsplit("/", 1)[-1]
        if self.path.startswith("/moved/"):
            self.send_response(302)
            self.send_header("Location", self.to + name)
            self.end_headers()
            return
        body = self.files.get(name)
        if body is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a: Any) -> None:
        pass


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch):
    Host.files, Host.agents = dict(FILES), []
    server = LocalHTTPServer(("127.0.0.1", 0), Host)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(gv, "SCHEMES", ("https", "http"))  # the stand-in has no certificate
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_the_set_downloads_each_file_checked_with_a_plain_client_name(
    listed, host: str, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    m = gv.parse(__import__("tomllib").loads(listed(f"{host}/v/").read_text()))
    registry = gv.SetRegistry(data, m)
    entry = registry.get(gv.SET_ID)
    assert registry.local_path(entry) is None
    registry.fetch(entry)
    assert registry.local_path(entry) == gv.folder(data)
    assert all(v["where"] == "downloaded" for v in gv.view(data)["videos"])
    assert set(Host.agents) == {"Wavescribe"}


def test_a_file_that_isnt_what_the_list_pins_is_never_installed(
    listed, host: str, tmp_path: Path
) -> None:
    Host.files["radio.jpg"] = b"<html>sign in to the Wi-Fi</html>"
    data = tmp_path / "data"
    m = gv.parse(__import__("tomllib").loads(listed(f"{host}/v/").read_text()))
    registry = gv.SetRegistry(data, m)
    with pytest.raises(ModelError) as refused:
        registry.fetch(registry.get(gv.SET_ID))
    said = str(refused.value)
    assert said.startswith(
        "Couldn't download the screen videos: what 127.0.0.1 sent isn't the "
        "video, as happens when a Wi-Fi sign-in page"
    )
    assert not (gv.folder(data) / "radio.jpg").exists()
    assert gv.open_file(data, "radio.jpg") is None


def test_only_https_is_used_redirects_included(
    listed, host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = gv.set_entry(gv.load(), tmp_path)  # type: ignore[arg-type]
    monkeypatch.setattr(gv, "SCHEMES", ("https",))
    with pytest.raises(urllib.error.URLError, match="over http was refused"):
        fetch_pinned(
            entry, f"{host}/v/listen.vtt", "0" * 64, tmp_path / "x.vtt", schemes=gv.SCHEMES
        )
    assert Host.agents == []  # refused before anything was asked
    handler = _OnlySchemes(("https",))
    with pytest.raises(urllib.error.URLError, match="redirect to http was refused"):
        handler.redirect_request(None, None, 302, "Found", {}, "http://videos.example/x.mp4")
    # The download's own redirects go through it: the stand-in (plain http, allowed here) sends
    # it on to a scheme that isn't, and that is refused before anything is asked there.
    Host.to = "https://videos.example/v/"
    with pytest.raises(urllib.error.URLError, match="redirect to https was refused"):
        fetch_pinned(
            entry, f"{host}/moved/listen.vtt", "0" * 64, tmp_path / "y.vtt", schemes=("http",)
        )
    assert Host.agents == ["Wavescribe"]


CHILD = (
    "import sys, argparse; from pathlib import Path\n"
    "from wavescribe import guide_videos as g, guide_videos_cli as c\n"
    "g.MANIFEST = Path(sys.argv[1]); g.SCHEMES = ('https', 'http')\n"
    "sys.exit(c._download(argparse.Namespace(json=False), Path(sys.argv[2])))\n"
)


def test_the_page_downloads_the_set_as_one_and_removes_it(
    listed, host: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = listed(f"{host}/v/")
    r = Running(make_app(tmp_path, stations={}))
    r.app.videos.command = lambda data: [sys.executable, "-c", CHILD, str(manifest), str(data)]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    monkeypatch.setattr(os, "environ", env)
    try:
        status, out = r.call("GET", "/api/v1/guides/videos")
        assert status == 200 and out["left_mb"] == out["total_mb"] and out["download"] is None
        assert len(out["videos"]) == 2 and not any(v["installed"] for v in out["videos"])
        status, out = r.call("POST", "/api/v1/guides/videos/download", {})
        assert status == 200 and out["download"]["state"] in ("running", "done")
        wait_for(
            lambda: r.call("GET", "/api/v1/guides/videos")[1]["download"]["state"] == "done",
            timeout=30,
        )
        out = r.call("GET", "/api/v1/guides/videos")[1]
        assert (
            out["left_mb"] == 0 and out["removable"] and all(v["installed"] for v in out["videos"])
        )
        assert get(r, "/api/guides/video/radio.vtt").body == FILES["radio.vtt"]  # type: ignore[attr-defined]
        status, out = r.call("POST", "/api/v1/guides/videos/stop", {})
        assert (status, out["code"]) == (409, "not_downloading")
        status, out = r.call("DELETE", "/api/v1/guides/videos")
        assert status == 200 and "freed_mb" in out and not out["removable"]
        assert out["download"] is None and not any(v["installed"] for v in out["videos"])
    finally:
        r.close()


def test_the_listing_answers_before_the_terms_and_the_download_waits_for_them(
    listed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(terms, "ENFORCED", True)
    monkeypatch.delenv(terms.ENV, raising=False)
    r = Running(make_app(tmp_path, stations={}))
    try:
        status, out = r.call("GET", "/api/v1/guides/videos")
        assert status == 200 and len(out["videos"]) == 2  # sizes are not a download
        status, out = r.call("POST", "/api/v1/guides/videos/download", {})
        assert (status, out["code"]) == (409, "terms")
    finally:
        r.close()
