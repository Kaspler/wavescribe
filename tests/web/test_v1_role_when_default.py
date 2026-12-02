# SPDX-License-Identifier: Apache-2.0
"""Each receiver's role, through the API, says which role the default is, as the page's does, so
that a program can tell a chosen role from the one null goes back to; the API's description
names that field where it gives a receiver (the first run's receiver step too) and where it sets
a role."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.radio.test_radio_keeper import A, B, radio_app, stations
from tests.support.v1 import call, token
from wavescribe.radio import service

ON_A = {"id": "x", "name": "X", "fm_mhz": 92.4, "device": "a"}


def test_the_api_says_which_role_is_the_default_and_describes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service.holders, "held_elsewhere", dict)  # never this Mac's dongles
    r = radio_app(tmp_path, stations(ON_A, devices=(A, B)), [])
    try:
        control = token(r, "control")
        devices = {d["id"]: d for d in call(r, "GET", "/receivers", control)[1]["devices"]}
        assert {k: d["role_when_default"] for k, d in devices.items()} == {
            "a": "stations",  # it writes station X
            "b": "both",
        }
        status, set_to, _ = call(r, "POST", "/receivers/a/role", control, body={"role": "look"})
        assert status == 200
        assert (set_to["role"], set_to["role_default"], set_to["role_when_default"]) == (
            "look",
            False,
            "stations",
        )

        described = call(r, "GET", "/openapi.json")[1]
        ok = described["paths"]["/api/v1/receivers"]["get"]["responses"]["200"]
        receiver = ok["content"]["application/json"]["schema"]["properties"]["devices"]["items"]
        assert "role_when_default" in receiver["properties"]
        step = described["paths"]["/api/v1/setup/receivers"]["get"]["responses"]["200"]
        row = step["content"]["application/json"]["schema"]["properties"]["receivers"]["items"]
        roles = {"role", "role_default", "role_when_default"}
        assert roles <= set(row["properties"])
        rows = call(r, "GET", "/setup/receivers", control)[1]["receivers"]
        assert rows and all(roles <= set(x) for x in rows)
        role = described["paths"]["/api/v1/receivers/{id}/role"]["post"]["responses"]["200"]
        assert "role_when_default" in role["content"]["application/json"]["schema"]["required"]
    finally:
        r.close()
