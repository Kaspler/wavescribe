// A first receiver plugged in shows within seconds: while none is set up, My setup and the first
// start's Receivers step ask every 2 s (the server keeps its listing 5 s) and say they are looking,
// so the wait reads as working, not stuck. After that, every 10 s as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { LOOKING_MS, RX_EVERY_MS, rxEvery } from "../src/radio/setup/receivers.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("every 2 s while no receiver is set up, every 10 s once one is or before it's known", () => {
  assert.equal(LOOKING_MS, 2000);
  assert.equal(RX_EVERY_MS, 10000);
  assert.equal(rxEvery(0), LOOKING_MS);
  assert.equal(rxEvery(1), RX_EVERY_MS);
  assert.equal(rxEvery(null), RX_EVERY_MS);
});

test("both setup pages poll at that pace and ask the first-receiver step to say it is looking", () => {
  for (const f of ["radio/setup/MySetup.tsx", "radio/setup/OneByOne.tsx"]) {
    const s = src(f);
    assert.match(
      s,
      /usePoll\(\s*\(\) => v1\("GET", "\/api\/v1\/receivers", \{ query: \{ scan: true \} \}\) as Promise<Any>,\s*rxEvery\(setup \? setup\.receivers\.length : null\),?\s*\)/,
      f,
    );
    assert.doesNotMatch(s, /useEvery\(|\b10_?000\b/, f);
    assert.match(s, /<FirstReceiver\s+[^>]*looking\s+\/>/, f);
  }
});

test("the looking line: only where the page asks often, only when receivers can be seen, quiet", () => {
  const r = src("manage/Receivers.tsx");
  assert.match(
    r,
    /const LOOKING = "Looking for receivers: one shows here a few seconds after it's plugged in\.";/,
  );
  assert.match(
    r,
    /\{tools && looking &&\s+\(?\s*<p className="rx-looking" role="status">\s*<span className="rx-looking-dot" aria-hidden="true" \/>\s*\{LOOKING\}\s*<\/p>\s*\)?\s*\}/,
  );
  assert.match(r, /looking = false,?\s+\}/, "off unless the page asks often");
  const css = src("manage/manage.css");
  assert.match(
    css,
    /\.rx-looking-dot \{[^}]*background: var\(--ink-3\);[^}]*animation: lamp-wait/,
    "neutral, not the amber waiting lamp",
  );
});
