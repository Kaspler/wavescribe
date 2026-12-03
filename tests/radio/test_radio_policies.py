# SPDX-License-Identifier: Apache-2.0
"""The policies and the confirmations read as one snapshot (radio/policies.py): what a reader
holds stays whole while a change lands, so it never sees a policy from before a change beside a
confirmation from after it."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from tests.pipeline.test_store import result
from tests.support.app import Running, make_app
from tests.support.v1 import call, token
from wavescribe.radio import bandplan, confirmations
from wavescribe.radio.policies import Policies, Snapshot
from wavescribe.store import Store

CHOSEN = {"utility": {"export": True}}
GIVEN = {"confirmed": {"utility": {"send_out": {"at": 1.0, "by": "page"}}}}


def test_a_snapshot_taken_before_a_change_keeps_what_was_in_effect_then() -> None:
    policies = Policies()
    before = policies.now()
    policies.put_in_effect({}, GIVEN, None, CHOSEN)
    after = policies.now()
    assert not before.policy("utility").export and not before.confirmed("utility", "send_out")
    assert after.policy("utility").export and after.confirmed("utility", "send_out")
    assert "utility" not in before.exports([]).classes
    assert "utility" in after.exports([]).classes and "utility" not in after.exports([]).silent


def test_what_a_reader_holds_is_whole_while_changes_land() -> None:
    # Letting utility radio leave and confirming it go in together, and out together: every
    # snapshot either has both or neither, however the reads and the changes interleave.
    policies, stop = Policies(), threading.Event()

    def change() -> None:
        while not stop.is_set():
            policies.put_in_effect({}, GIVEN, None, CHOSEN)
            policies.put_in_effect({}, {}, None, None)

    changer = threading.Thread(target=change, daemon=True)
    changer.start()
    seen: set[tuple[bool, bool]] = set()
    try:
        for _ in range(3000):
            snap = policies.now()
            exports = snap.exports([])
            seen.add(("utility" in exports.classes, "utility" in exports.silent))
    finally:
        stop.set()
        changer.join(5)
    # Leaving with its alerts said to stay is a mix of two moments: never seen.
    assert seen <= {(True, False), (False, True)}, seen


def test_the_module_readers_say_what_the_snapshot_says() -> None:
    confirmations.put_in_effect({}, GIVEN, None, {"utility": {"export": True, "text_days": 30}})
    snap: Snapshot = Policies().now()
    assert bandplan.where_days("utility") == snap.where_days("utility") == 3  # not confirmed
    assert confirmations.held("utility") == snap.held("utility") == {"text_days": 30}
    assert confirmations.lines() == snap.lines()
    assert confirmations.view() == snap.view()
    assert bandplan.exports([]) == snap.exports([])


class Seen(Policies):
    """The app's policies, saying each change put through them."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, ...]] = []

    def put_in_effect(self, file, page, *layers) -> None:
        self.seen.append(("in effect",))
        super().put_in_effect(file, page, *layers)

    def record(self, update, kind: str, act: str, by: str) -> bool:
        self.seen.append(("given", kind, act))
        return super().record(update, kind, act, by)

    def withdraw(self, update, kind: str, act: str, by: str) -> bool:
        self.seen.append(("taken back", kind, act))
        return super().withdraw(update, kind, act, by)


def test_what_is_confirmed_and_chosen_over_the_api_goes_through_the_app_s_policies(
    tmp_path: Path,
) -> None:
    node = Running(make_app(tmp_path))
    try:
        node.app.policies = seen = Seen()
        admin = token(node, "admin")
        assert call(node, "POST", "/radio/confirmations/utility/send_out", admin)[0] == 200
        assert seen.seen[0] == ("given", "utility", "send_out")
        seen.seen.clear()
        assert call(node, "POST", "/radio/policy/utility", admin, body={"export": True})[0] == 200
        assert seen.seen and set(seen.seen) == {("in effect",)}
        seen.seen.clear()
        assert call(node, "DELETE", "/radio/confirmations/utility/send_out", admin)[0] == 200
        assert seen.seen[0] == ("taken back", "utility", "send_out")
        assert node.app.policies.now().policy("utility").export is False  # clamped again
    finally:
        node.close()


class Given(Policies):
    """Policies that say what is given for each kind (its policy's fields), and the defaults
    for the others, whatever the process's tables say."""

    def __init__(self, **kinds: dict[str, object]) -> None:
        table = {
            kind: replace(p, **kinds.get(kind, {}))  # type: ignore[arg-type]
            for kind, p in bandplan.DEFAULT_POLICIES.items()
        }
        self.snapshot = Snapshot(table, {}, {}, {})

    def now(self) -> Snapshot:
        return self.snapshot


def heard(privacy: str, age_days: float):
    """A line heard on ``privacy`` radio ``age_days`` ago."""
    r = result(privacy, f"{privacy}, {age_days} days ago", time.time() - age_days * 86400)
    r.station = replace(r.station, privacy=privacy)
    return r


def test_the_store_keeps_and_prunes_by_the_policies_it_is_given(tmp_path: Path) -> None:
    # Given: no words of utility radio, private radio's for 30 days. The process's tables have
    # the defaults, which keep utility radio's 3 days and none of private radio's.
    store = Store(
        tmp_path / "w.db", policies=Given(utility={"text_days": 0}, private={"text_days": 30})
    )
    try:
        assert store.add_transcript(heard("utility", 0.5)) is None
        assert store.add_transcript(heard("private", 2)) is not None
        assert store.add_transcript(heard("private", 40)) is not None
        assert store.prune_short_lived() == 1  # the one older than 30 days
        assert store.counts()["segments"] == 1
    finally:
        store.close()


def test_an_app_keeps_by_its_store_s_policies(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    try:
        assert app.policies is app.store.policies  # one for both: what is put in effect is kept by
    finally:
        app.close()


def test_what_leaves_and_what_alerts_say_are_read_from_the_app_s_policies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    try:
        parts = [app.hub, app.outputs, app.alerter, app.hub.digester]
        assert all(part is not None and part.policies is app.policies for part in parts)
        # Utility radio leaves and private radio's words are kept, in what the app's policies
        # say, and not in the process's tables.
        line = {"freq_hz": 446.00625e6, "privacy": "private", "station": "look"}
        assert "utility" not in app.hub.exports().classes and not app.hub.caught_line(line)
        given = Given(utility={"export": True}, private={"text_days": 30})
        monkeypatch.setattr(app.policies, "now", given.now)
        assert "utility" in app.hub.exports().classes  # what the feed and the LAN are given
        assert app.hub.caught_line(line)  # read in Caught on the air while its words are kept
    finally:
        app.close()


def test_listen_s_store_and_alerter_keep_by_the_policies_it_put_in_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.pipeline.test_pipeline import ENTRY
    from wavescribe import build, settings
    from wavescribe.cli import main
    from wavescribe.pipeline import Plan

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("wavescribe.log.setup_logging", lambda *_a, **_k: None)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
    plan = Plan(vad=(ENTRY, Path()), asr={"news": (ENTRY, Path())}, mt=None)
    monkeypatch.setattr("wavescribe.pipeline.plan_models", lambda *_a, **_k: plan)

    class Pipeline:  # nothing heard: what listen built is what is looked at
        def __init__(self, *_a, **_k) -> None:
            pass

        def run(self, duration=None) -> None:
            pass

    monkeypatch.setattr("wavescribe.pipeline.Pipeline", Pipeline)
    applied: list[Policies] = []
    put = settings.apply_radio_policies
    monkeypatch.setattr(
        settings, "apply_radio_policies", lambda b, d, p: (applied.append(p), put(b, d, p))[1]
    )
    stores: list[Store] = []
    monkeypatch.setattr(Store, "keep_pruned", lambda store, *_a, **_k: stores.append(store))
    alerters: list = []
    monkeypatch.setattr(build, "connect_alerter", lambda alerter, *_a: alerters.append(alerter))
    (tmp_path / "stations.toml").write_text(
        '[[station]]\nid = "news"\nlanguage = "es-ES"\nstream = "https://example.org/a.mp3"\n'
    )
    assert main(["listen", "news", "--config", "stations.toml", "--audio-days", "never"]) == 0
    [policies], [store], [alerter] = applied, stores, alerters
    assert store.policies is policies and alerter.policies is policies
