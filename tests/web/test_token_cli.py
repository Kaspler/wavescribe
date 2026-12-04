# SPDX-License-Identifier: Apache-2.0
"""The control key and ``wavescribe token``: feed tokens made from the Wavescribe machine,
also behind a proxy, where the page's controls are off."""

import json
import os
import stat
from pathlib import Path

import pytest

from tests.support.app import Running, make_app
from tests.support.v1 import audited
from tests.support.wait import wait_for
from wavescribe import token_cli
from wavescribe.cli import main
from wavescribe.control import KEY_HEADER, load_key


def test_the_key_is_made_once_and_only_the_user_can_read_it(tmp_path: Path) -> None:
    assert load_key(tmp_path) is None  # a command doesn't make one
    key = load_key(tmp_path, create=True)
    assert key and len(key) >= 40
    assert stat.S_IMODE((tmp_path / "control.key").stat().st_mode) == 0o600
    assert load_key(tmp_path, create=True) == key == load_key(tmp_path)  # every server shares it
    (tmp_path / "control.key").chmod(0o644)
    assert load_key(tmp_path, create=True) == key
    assert stat.S_IMODE((tmp_path / "control.key").stat().st_mode) == 0o600


def test_behind_a_proxy_only_the_key_makes_a_request_this_machines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe.web import server as web

    node = Running(make_app(tmp_path))
    try:
        node.server.behind_proxy = True  # serve --behind-proxy: loopback is no proof any more
        node.server.control_key = key = load_key(tmp_path / "data", create=True)
        body = {"label": "x", "scopes": ["read"]}
        assert node.call("POST", "/api/v1/tokens", body)[0] == 401  # nobody's: no page here
        wrong = {KEY_HEADER: key[:-1] + ("A" if key[-1] != "A" else "B")}
        assert node.call("POST", "/api/v1/tokens", body, headers=wrong)[0] == 401
        assert node.call("POST", "/api/v1/tokens", body, headers={KEY_HEADER: "é"})[0] == 401
        status, made = node.call("POST", "/api/v1/tokens", body, headers={KEY_HEADER: key})
        assert status == 201 and made["token"].startswith("wst_")
        # A proxy on this machine forwarding the key's header still needs the key itself.
        proxied = {"X-Forwarded-For": "203.0.113.5"}
        status, refused = node.call("GET", "/api/manage/stations", headers=proxied)
        assert status == 403 and "through a proxy" in refused["error"]
        assert "LAN" not in refused["error"] and "wavescribe token" in refused["error"]
        status, refused = node.call(
            "POST", "/api/notify/0b5f6a5e-0000-4000-8000-000000000000/shown", {}, headers=proxied
        )
        assert status == 403 and "through a proxy" in refused["error"]
        assert node.call("GET", "/api/v1/tokens", headers=proxied)[0] == 401
        assert node.call("GET", "/api/v1/tokens", headers={**proxied, KEY_HEADER: key})[0] == 200
        # The key counts from this machine's address only.
        monkeypatch.setattr(web, "_loopback", lambda _host: False)
        assert node.call("GET", "/api/v1/tokens", headers={KEY_HEADER: key})[0] == 401
    finally:
        node.close()


def test_token_make_list_and_revoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    node = Running(make_app(tmp_path))
    data = tmp_path / "data"
    monkeypatch.setattr(token_cli, "DATA_DIR", data)
    url = node.url.replace("127.0.0.1", "localhost")
    try:
        node.server.behind_proxy = True
        node.server.control_key = load_key(data, create=True)
        assert main(["token", "--url", url, "make", "--label", "kitchen screen"]) == 0
        out = capsys.readouterr()
        token = out.out.strip()
        assert token.startswith("wst_") and "kitchen screen (read)" in out.err
        [made] = node.app.tokens_view()
        assert node.app.check_token(token, "read") and made["label"] == "kitchen screen"

        assert main(["token", "list", "--url", url]) == 0  # --url after the action works too
        listed = capsys.readouterr().out
        assert made["id"] in listed and "kitchen screen" in listed and token not in listed

        with pytest.raises(SystemExit, match="no token 'ffff'"):
            main(["token", "revoke", "ffff", "--url", url])
        assert main(["token", "--url", url, "revoke", made["id"]]) == 0
        assert node.app.tokens_view() == [] and not node.app.check_token(token, "read")
    finally:
        node.close()


def test_only_the_person_on_the_machine_makes_an_admin_or_a_remote_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`wavescribe token` (no token, this machine's control key) gives full trust and use from
    other machines, named `cli` in the audit line; the page without the key, and a token sent
    with the key, never do."""
    node = Running(make_app(tmp_path))
    data = tmp_path / "data"
    monkeypatch.setattr(token_cli, "DATA_DIR", data)
    url = node.url.replace("127.0.0.1", "localhost")
    caplog.set_level("INFO", logger="wavescribe.api.audit")
    try:
        key = node.server.control_key = load_key(data, create=True)
        args = ["token", "--url", url, "make", "--scope", "admin", "--remote", "--label", "mine"]
        assert main(args) == 0
        admin = capsys.readouterr().out.strip()
        [made] = node.app.tokens_view()
        assert (
            made["scopes"] == ["admin"] and made["remote"] and node.app.check_token(admin, "admin")
        )
        wait_for(lambda: audited(caplog, "POST /api/v1/tokens 201", "token=cli", "act=token"))

        wide = {"label": "w", "scopes": ["admin"], "remote": True}
        status, refused = node.call("POST", "/api/v1/tokens", wide)  # the page: no key
        assert (status, refused["code"]) == (403, "scope"), refused
        status, refused = node.call("POST", "/api/v1/tokens", {"remote": True})
        assert (status, refused["code"]) == (403, "scope"), refused
        assert refused["error"].startswith("without a token, remote is given only")
        assert "this token" not in refused["error"] and "token make --remote" in refused["error"]
        _, control = node.call("POST", "/api/v1/tokens", {"scopes": ["control"]})
        held = {KEY_HEADER: key, "Authorization": f"Bearer {control['token']}"}
        for body in (wide, {"scopes": ["control"], "remote": True}):
            status, refused = node.call("POST", "/api/v1/tokens", body, headers=held)
            assert (status, refused["code"]) == (403, "scope"), refused  # judged by its token
        assert len(node.app.tokens_view()) == 2

        assert main(["token", "--url", url, "revoke", made["id"]]) == 0  # and revokes it
        assert not node.app.check_token(admin, "admin")
    finally:
        node.close()


def test_a_label_is_at_most_60_characters_and_the_server_says_why_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    node = Running(make_app(tmp_path))
    data = tmp_path / "data"
    monkeypatch.setattr(token_cli, "DATA_DIR", data)
    url = node.url.replace("127.0.0.1", "localhost")
    try:
        node.server.control_key = load_key(data, create=True)
        with pytest.raises(SystemExit) as refused:
            main(["token", "--url", url, "make", "--label", "x" * 61])
        assert "60" in str(refused.value) and "control key" not in str(refused.value)
        assert node.app.tokens_view() == []  # nothing made
        assert main(["token", "--url", url, "make", "--label", "x" * 60]) == 0
        assert [t["label"] for t in node.app.tokens_view()] == ["x" * 60]
    finally:
        node.close()


def test_without_url_token_goes_to_the_serve_of_this_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --url, a token is made by the serve running in this home, at the address its
    page has, as the other commands find it; never the default address."""
    monkeypatch.setattr("wavescribe.agent.DEFAULT_URL", "http://localhost:9")  # nothing there
    node = Running(make_app(tmp_path))
    monkeypatch.chdir(tmp_path)
    data = Path("data")
    data.mkdir(exist_ok=True)
    try:
        node.server.behind_proxy = True
        node.server.control_key = load_key(data, create=True)
        url = node.url.replace("127.0.0.1", "localhost")
        ready = {"pid": os.getpid(), "url": url}
        (data / "serve.json").write_text(json.dumps(ready), encoding="utf-8")
        assert main(["token", "make", "--label", "found here"]) == 0
        assert capsys.readouterr().out.strip().startswith("wst_")
        assert [t["label"] for t in node.app.tokens_view()] == ["found here"]
        assert main(["token", "make", *["--scope", "read"] * 5]) == 0  # each scope once
        assert capsys.readouterr().out.strip().startswith("wst_")
    finally:
        node.close()


def test_token_refuses_another_machine_and_a_missing_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(token_cli, "DATA_DIR", tmp_path)
    for args in (["--url", "http://192.0.2.7:8765", "list"], ["list", "--url", "http://192.0.2.7"]):
        with pytest.raises(SystemExit, match="isn't this machine"):
            main(["token", *args])  # the key never leaves
    with pytest.raises(SystemExit, match="no control key"):
        main(["token", "list"])
    load_key(tmp_path, create=True)
    with pytest.raises(SystemExit, match="no Wavescribe answers"):
        main(["token", "--url", "http://localhost:9", "list"])


def test_the_key_goes_to_this_machine_only(tmp_path: Path) -> None:
    from wavescribe.control import headers_for

    key = load_key(tmp_path, create=True)
    for url in ("http://localhost:8765", "http://127.0.0.1:8790/", "http://[::1]:8765"):
        assert headers_for(url, tmp_path) == {KEY_HEADER: key}, url
    for url in (
        "http://192.0.2.7:8765",
        "http://localhost.example.org:8765",
        "http://127.0.0.1@example.org/",
        "https://kitchen-mac.local:8765",
    ):
        assert headers_for(url, tmp_path) == {}, url
    assert headers_for("http://localhost:8765", tmp_path / "elsewhere") == {}


def test_agent_tools_reach_the_controls_behind_a_proxy_with_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wavescribe import control
    from wavescribe.agent.client import Client, Refused

    node = Running(make_app(tmp_path))
    data = tmp_path / "data"
    url = node.url.replace("127.0.0.1", "localhost")
    try:
        node.server.behind_proxy = True
        node.server.control_key = load_key(data, create=True)
        with pytest.raises(Refused) as refused:  # run from a folder without the key
            Client(url).open("GET", "/api/v1/outputs", control=True)
        assert refused.value.status == 401
        monkeypatch.setattr(control, "DATA_DIR", data)  # run from Wavescribe's folder
        with Client(url).open("GET", "/api/v1/outputs", control=True) as resp:
            assert resp.status == 200
    finally:
        node.close()


@pytest.mark.parametrize("port", ["99999", "0", "-1", "http"])
def test_serve_refuses_a_port_that_isnt_one(port: str, capsys) -> None:
    with pytest.raises(SystemExit) as e:
        main(["serve", "--port", port])
    assert e.value.code == 2 and "port" in capsys.readouterr().err
