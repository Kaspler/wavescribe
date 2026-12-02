# SPDX-License-Identifier: Apache-2.0
"""``wavescribe api``: the API's routes as commands, made from the route table, against a real
server in this process; the token from a file, and an exit code for each kind of answer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers import free_port
from tests.support.app import Running, make_app
from wavescribe.cli import main


@pytest.fixture
def node(tmp_path: Path):
    r = Running(make_app(tmp_path))
    yield r
    r.close()


def tokens(node: Running, tmp_path: Path, *scopes: str) -> Path:
    f = tmp_path / f"{'-'.join(scopes)}.token"
    f.write_text(node.app.create_token("cli", list(scopes))["token"] + "\n")
    f.chmod(0o600)
    return f


def api(capsys, tmp_path: Path, node: Running | None, *argv: str, token: Path | None = None):
    url = node.url if node is not None else f"http://127.0.0.1:{free_port()}"
    head = ["--home", str(tmp_path / "h"), "api", "--url", url]
    if token is not None:
        head += ["--token-file", str(token)]
    code = main([*head, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_the_operations_are_listed_from_the_table(tmp_path: Path, capsys) -> None:
    from wavescribe.web.v1 import ROUTES

    code = main(["--home", str(tmp_path / "h"), "api", "--json"])
    listed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert code == 0 and len(listed) == len(ROUTES)
    assert {
        "command": "list-stations",
        "operation": "list_stations",
        "method": "GET",
        "path": "/api/v1/stations",
        "scope": "read",
    } | {"summary": listed[0]["summary"]} in [x | {"summary": listed[0]["summary"]} for x in listed]
    code = main(["--home", str(tmp_path / "h"), "api", "no-such-thing"])
    assert code == 2 and "no operation 'no-such-thing'" in capsys.readouterr().err


def test_a_call_answers_json_and_takes_the_path_query_and_body_as_arguments(
    node: Running, tmp_path: Path, capsys
) -> None:
    read, admin = tokens(node, tmp_path, "read"), tokens(node, tmp_path, "admin")
    code, out, _ = api(capsys, tmp_path, node, "get-station", "a", token=read)
    assert code == 0 and json.loads(out)["id"] == "a" and out.startswith("{\n")
    code, out, _ = api(capsys, tmp_path, node, "set-node", "--name", "shed", "--json", token=admin)
    assert code == 0 and "\n" not in out.strip() and node.app.node()["name"] == "shed"
    body = '{"translate_to": ["fr"]}'
    code, out, _ = api(
        capsys,
        tmp_path,
        node,
        "set-home-language",
        "--body",
        body,
        "--translate-to",
        "fr",
        "sw",
        token=admin,
    )
    assert code == 0 and json.loads(out)["translate_to"] == ["fr", "sw"]  # options over --body
    code, out, _ = api(
        capsys, tmp_path, node, "plan-models", "--want", "read", "--languages", "auto", token=read
    )
    assert code == 0 and isinstance(json.loads(out), dict)  # a required query option


def test_each_kind_of_answer_has_its_exit_code(node: Running, tmp_path: Path, capsys) -> None:
    read, admin = tokens(node, tmp_path, "read"), tokens(node, tmp_path, "admin")
    code, _, err = api(capsys, tmp_path, node, "get-status")
    assert code == 5 and "no token" in err
    code, _, err = api(capsys, tmp_path, node, "set-node", "--name", "x")
    assert code == 5 and "token make --scope admin --out FILE`" in err  # the scope it needs
    code, _, err = api(capsys, tmp_path, node, "set-node", "--body", "[1]", token=admin)
    assert code == 2 and "--body takes a JSON object" in err
    code, out, err = api(capsys, tmp_path, node, "set-node", "--name", "x", "--json", token=read)
    assert code == 5 and json.loads(out)["needs"] == "admin" and "needs an admin" in err
    assert api(capsys, tmp_path, node, "get-station", "nowhere", token=read)[0] == 1
    code, out, _ = api(capsys, tmp_path, node, "add-station", "--json", token=admin)
    assert code == 2 and json.loads(out)["code"] == "bad_request"
    code, out, _ = api(
        capsys, tmp_path, node, "set-home-language", "--translate-to", "?", "--json", token=admin
    )
    assert code == 4 and json.loads(out)["code"] == "bad_language"
    code, _, err = api(capsys, tmp_path, None, "get-status", token=read)
    assert code == 3 and "no Wavescribe answers at" in err


def test_the_token_comes_from_a_file_and_a_file_others_can_read_is_warned_of(
    node: Running, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tokens(node, tmp_path, "read")
    monkeypatch.setenv("WAVESCRIBE_TOKEN_FILE", str(f))
    code, _, err = api(capsys, tmp_path, node, "get-status")
    assert (code, err) == (0, "")
    f.chmod(0o644)
    code, _, err = api(capsys, tmp_path, node, "get-status")
    assert code == 0 and "other users can read" in err
    empty = tmp_path / "empty.token"
    empty.write_text("")
    assert api(capsys, tmp_path, node, "get-status", token=empty)[0] == 2


def test_a_stream_is_written_line_by_line_until_it_ends(node: Running) -> None:
    import io
    import threading

    from tests.support.wait import wait_for
    from wavescribe.api_cli import send

    made = node.app.create_token("cli", ["read"])
    out = io.StringIO()
    done = threading.Event()

    def follow() -> None:
        send(
            node.url, "GET", "/events?events=status", made["token"], None, "text/event-stream", out
        )
        done.set()

    threading.Thread(target=follow, daemon=True).start()
    wait_for(lambda: out.getvalue().count("\n") >= 1)
    first = json.loads(out.getvalue().splitlines()[0])
    assert first["event"] == "status" and "stations" in first
    node.app.delete_token(made["id"])  # revoking it ends its streams
    assert done.wait(10)


def test_a_field_of_a_number_or_a_word_takes_either_as_typed() -> None:
    from wavescribe.api_cli import _value

    parse = _value({"type": ["number", "string"]})
    assert parse("3") == 3 and parse("keep") == "keep"


def test_an_answer_that_isnt_wavescribes_says_so_and_what_to_give(tmp_path: Path, capsys) -> None:
    import http.server
    import threading

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body>Not here</body></html>\n<p>more</p>")

        def log_message(self, *args: object) -> None:
            pass

    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{other.server_address[1]}"
        f = tmp_path / "t.token"
        f.write_text("wst_x")
        f.chmod(0o600)
        code = main(
            [
                "--home",
                str(tmp_path / "h"),
                "api",
                "--url",
                url,
                "--token-file",
                str(f),
                "get-status",
            ]
        )
        err = capsys.readouterr().err
    finally:
        other.shutdown()
        other.server_close()
    assert code == 1 and f"what answers at {url} isn't Wavescribe's API (HTTP 404: " in err
    assert "give its address with --url" in err and "more" not in err  # its first line only
