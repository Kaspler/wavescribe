# SPDX-License-Identifier: Apache-2.0
"""The page flows: the built page used end to end in a headless browser, as a person uses it,
on tests/page_fixture.py's made-up receivers and tests/story_fixture.py's made-up story. Test
tooling only: it runs each night (.github/workflows/nightly.yml), or by hand:

    npm ci --prefix frontend/flows
    npm --prefix frontend/flows run browser   # once: the headless Chromium Playwright drives
    uv run python tests/page_flows.py [--out DIR] [--only page|story]

The page flow: the terms and the first run to Ready, Settings (the models, a word rule made and
tried, the alert rules), the Radio tab (the receivers, a look around, a station made from a
find) and the feed. The story flow: the reading view, search and a question, on the story
tests/tooling/test_story_fixture.py tells. Each fixture serves on a free port of its own from a
folder in --out, with the stand-ins for the dongles and the Mac; frontend/flows/flows.mjs drives the
browser and keeps it silent. Each step's notes and screenshot, and both serves' logs, go into
--out (default: a new temporary folder, named at the end). It exits with 1 when a step doesn't
reach its end, the page logs an error, a request fails or is refused, or the page tried to play.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT))

from tests import helpers, page_fixture, story_fixture  # noqa: E402 - a script: the repository goes on the path first
from tests.support.story import STORY  # noqa: E402 - after the path, as above

FLOWS = ROOT / "frontend" / "flows"
# The ports a serve or the Mac app on this machine takes by default: never the flows'.
TAKEN_PORTS = {8765, 8766, 18970, 18971}
BROWSER_TIMEOUT_S = 900


def browser(flow: str, url: str, out: Path, expect: dict[str, Any] | None = None) -> dict[str, Any]:
    """Runs flows.mjs on ``flow`` against ``url``; what it wrote, or why there is nothing."""
    cmd = ["node", str(FLOWS / "flows.mjs"), "--flow", flow, "--url", url, "--out", str(out)]
    if expect is not None:
        path = out / f"{flow}-expect.json"
        path.write_text(json.dumps(expect, ensure_ascii=False), encoding="utf-8")
        cmd += ["--expect", str(path)]
    with (out / f"{flow}-browser.log").open("wb") as log:
        try:
            rc = subprocess.run(
                cmd, stdout=log, stderr=subprocess.STDOUT, timeout=BROWSER_TIMEOUT_S, check=False
            ).returncode
        except subprocess.TimeoutExpired:
            return {"crashed": f"the browser didn't finish within {BROWSER_TIMEOUT_S} s"}
    try:
        return json.loads((out / f"{flow}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"crashed": f"the browser left no result (exit {rc}): {e}"}


def page_flow(port: int, out: Path) -> dict[str, Any]:
    with page_fixture.running(
        port, out / "page-home", alerts=True, terms=False, timeout=120
    ) as fixture:
        return browser("page", fixture.url, out)


def expectations(story: dict[str, Any]) -> dict[str, Any]:
    """What the story flow looks for, taken from the story itself."""
    lines = story["lines"]
    word = story["rules"][0]["words"][0]
    ask = story["ask"][0]
    return {
        "translations": [line["translations"]["en"] for line in lines],
        "search": {"word": word, "line": next(x["text"] for x in lines if word in x["text"])},
        "ask": {"question": ask["question"], "answer": ask["answer"]},
    }


def story_flow(port: int, out: Path) -> dict[str, Any]:
    story = STORY
    path = out / "story.json"
    path.write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
    home = out / "story-home"
    with story_fixture.running(path, "one", port, home) as fixture:
        fixture.go()
        last = story["lines"][-1]["id"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not any(
            e.get("event") == "line" and e.get("id") == last for e in events(home)
        ):
            time.sleep(0.5)
        return browser("story", fixture.url, out, expectations(story))


def events(home: Path) -> list[dict[str, Any]]:
    try:
        text = (home / "events.jsonl").read_text(encoding="utf-8")
    except OSError:
        return []
    return [json.loads(x) for x in text.splitlines() if x.strip()]


def problems(step: dict[str, Any]) -> list[str]:
    found = [] if step.get("reached") else ["didn't reach its end"]
    found += [f"the page's console: {x}" for x in step.get("console", [])]
    found += [f"request failed: {x}" for x in step.get("failed", [])]
    found += [f"answered {x}" for x in step.get("http", [])]
    return found


def report(flow: str, result: dict[str, Any]) -> int:
    """Prints the flow's steps; the number of steps (or crashes) that failed."""
    if "crashed" in result:
        print(f"{flow}: FAILED: {result['crashed']}")
    failed = int("crashed" in result)
    for step in result.get("steps", []):
        found = problems(step)
        failed += bool(found)
        print(f"{flow} {step['id']:<14} {'FAIL' if found else 'ok':<4}  {step['name']}")
        for line in [*step.get("detail", []), *found]:
            print(f"{'':<24}{line}")
    sound = result.get("sound") or {}
    if sound.get("contexts") or sound.get("plays"):
        failed += 1
        print(
            f"{flow}: FAILED: the page tried to play: {sound.get('contexts')} AudioContexts, "
            f"{sound.get('plays')} media plays (all muted)"
        )
    return failed


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--out", type=Path, help="a new or empty folder (default: a temporary one)")
    p.add_argument("--only", choices=("page", "story"), help="one flow only")
    p.add_argument("--port", type=int, help="the page fixture's port (default: a free one)")
    p.add_argument("--story-port", type=int, help="the story fixture's port (default: a free one)")
    args = p.parse_args()
    for port in (args.port, args.story_port):
        if port in TAKEN_PORTS:
            p.error(f"port {port} is one a serve or the Mac app here takes: pick another")
    if not (FLOWS / "node_modules" / "playwright-core").is_dir():
        p.error(
            f"the flows' browser tools aren't installed: npm ci --prefix {FLOWS}, then "
            f"npm --prefix {FLOWS} run browser"
        )
    if args.out and args.out.exists() and any(args.out.iterdir()):
        p.error(f"{args.out} isn't empty: the first run needs a fresh home")
    out = (args.out or Path(tempfile.mkdtemp(prefix="wavescribe-flows-"))).resolve()
    out.mkdir(parents=True, exist_ok=True)

    runs = [("page", page_flow, args.port), ("story", story_flow, args.story_port)]
    failed = 0
    for flow, run, port in runs:
        if args.only and args.only != flow:
            continue
        try:
            result = run(port or helpers.free_port(), out)
        except (RuntimeError, story_fixture.StoryError) as e:
            result = {"crashed": f"its fixture didn't start: {e}"}
        failed += report(flow, result)
    said = f"{failed} of the flows' checks failed" if failed else "Every step passed"
    print(f"{said}; notes, screenshots and logs in {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
