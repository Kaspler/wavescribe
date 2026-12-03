// Check my setup on the page: the server's seven steps (radio/check.py) said as questions with a
// short answer, the first problem with what to try, the numbers under Details. Made-up receivers,
// stations and numbers only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mock, test } from "node:test";
import {
  QUESTIONS,
  answer,
  beforeWords,
  cleanWords,
  details,
  finding,
  when,
} from "../src/radio/setup/checkWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const STEPS = ["usb", "open", "tuner", "hears", "overload", "interference", "shared"];
const step = (id, state = "ok", f = null, numbers = {}) => ({ id, state, finding: f, numbers });
const run = (steps, state = "done") => ({
  receiver: "a",
  state,
  started: 0,
  ended: 100,
  error: null,
  steps,
});

test("every step the server runs has a question, in the order of the path", () => {
  assert.deepEqual(Object.keys(QUESTIONS), STEPS);
  for (const q of Object.values(QUESTIONS)) assert.match(q, /^[A-Z].*\?$/);
});

test("the short answers beside the questions", () => {
  assert.equal(answer(step("usb", "ok", "seen")), "Yes");
  assert.equal(answer(step("tuner", "ok", "known", { tuner: "R828D" })), "Yes: R828D");
  assert.equal(answer(step("hears", "ok", "hears", { stations: 1 })), "1 FM station");
  assert.equal(answer(step("hears", "ok", "hears", { stations: 24 })), "24 FM stations");
  assert.equal(
    answer(step("shared", "ok", "shared", { sharing: ["b", "c"] })),
    "With Receiver B and Receiver C",
  );
  assert.equal(answer(step("overload", "skipped", "gain_already_low")), "Not tested");
  assert.equal(answer(step("overload", "running")), "checking…");
  assert.equal(answer(step("overload", "waiting")), "");
  assert.equal(answer(step("hears", "problem", "not_connected")), "Problem");
  assert.equal(answer(step("interference", "skipped")), "not checked");
});

test("a problem says what it found and what to try, in steps", () => {
  const f = finding(step("hears", "problem", "not_connected", { stations: 0 }), "A");
  assert.equal(f.title, "Only its own noise reaches it.");
  assert.equal(f.tries.length, 2);
  const o = finding(
    step("overload", "problem", "overloaded", {
      gain_db: 49.6,
      lower_gain_db: 37.2,
      suggest_gain_db: 37.2,
    }),
    "A",
  );
  assert.match(o.tries[0], /about 37\.2 dB/);
  const g = finding(
    step("hears", "problem", "gain_too_low", {
      stations: 2,
      gain_db: 12.5,
      reference: { gain_db: 40.2 },
    }),
    "B",
  );
  assert.match(g.title, /2 FM stations at its gain of 12\.5 dB, but many at 40\.2 dB/);
  const u = finding(step("usb", "problem", "not_seen", { usb_seen: 2 }), "C");
  assert.match(u.title, /sees 2 other receivers/);
  const w = finding(step("hears", "problem", "wrong_antenna", { stations: 1 }), "A");
  assert.match(
    w.tries[0],
    /Other bands may still be fine/,
    "an antenna for other bands isn't called wrong for them",
  );
  // every problem the server can name has words, never a bare code
  for (const code of [
    "not_seen",
    "tool_missing",
    "held_elsewhere",
    "not_found",
    "tool_failed",
    "no_fm_band",
    "no_fm",
    "gain_too_low",
    "gain_too_high",
    "cable_or_splitter",
    "not_connected",
    "drowned_by_noise",
    "wrong_antenna",
    "indoors",
    "weak_antenna",
    "overloaded",
    "spur_on_station",
    "others_deaf_on_shared",
  ]) {
    const x = finding(step("hears", "problem", code, { stations: 0, reference: {} }), "A");
    assert.ok(x && x.title.split(" ").length > 4 && !x.title.includes("_"), code);
  }
  assert.equal(
    finding(step("usb", "ok", "seen"), "A"),
    null,
    "a passed step without advice says nothing",
  );
});

test("nothing wrong is said in one line, with when", () => {
  const ok = run(
    STEPS.map((id) =>
      step(id, "ok", id === "hears" ? "hears" : null, id === "hears" ? { stations: 24 } : {}),
    ),
  );
  assert.equal(cleanWords(ok, "A"), "Receiver A hears 24 FM stations, and nothing is wrong.");
  assert.equal(
    cleanWords(run([step("usb"), step("hears", "problem", "not_connected")]), "A"),
    null,
  );
  assert.equal(cleanWords(run([step("usb")], "running"), "A"), null);
  assert.equal(when(100, 130), "Checked just now.");
});

test("Details carries the numbers, and says which steps a problem left unchecked", () => {
  const r = run([
    step("usb", "ok", "seen"),
    step("open", "ok", "opened"),
    step("tuner", "ok", "known", { tuner: "R828D" }),
    step("hears", "problem", "not_connected", {
      stations: 0,
      gain_db: 29.7,
      reference: { gain_db: 40.2, floor_db: -38.1, own_db: -38.5, above_own_db: 0.4 },
    }),
    step("overload", "skipped"),
    step("interference", "skipped"),
    step("shared", "skipped"),
  ]);
  const d = details(r);
  assert.match(d, /Tuner R828D\./);
  assert.match(d, /at its gain of 29\.7 dB: 0/);
  assert.match(
    d,
    /about the floor this kind of receiver shows with nothing connected \(-38\.5 dB\)/,
    "0.4 dB is within the noise",
  );
  const over = details(
    run([
      step("hears", "ok", "hears", {
        stations: 24,
        gain_db: 29.7,
        reference: { gain_db: 40.2, floor_db: -17.5, own_db: -38.5, above_own_db: 21 },
      }),
    ]),
  );
  assert.match(over, /21 dB over the floor this kind of receiver shows with nothing connected/);
  assert.match(d, /The 3 steps after it weren't checked\./);
  const under = details(
    run([
      step("hears", "ok", "hears", {
        stations: 6,
        gain_db: 19.7,
        reference: { gain_db: 40.2, floor_db: -40, own_db: -38.5, above_own_db: -1.5 },
      }),
    ]),
  );
  assert.match(
    under,
    /about the floor this kind of receiver shows with nothing connected/,
    'never "-1.5 dB over"',
  );
});

test("before a check: how long, and what stops meanwhile", () => {
  assert.match(
    beforeWords({ pauses: [], seconds: 15, refusal: null }),
    /about 15 seconds\. Nothing is playing on it, so nothing stops\./,
  );
  assert.match(
    beforeWords({ pauses: ["Radio Uno", "the spectrum monitor"], seconds: 20, refusal: null }),
    /Radio Uno and the spectrum monitor stop meanwhile and start again after\./,
  );
  assert.match(
    beforeWords({ pauses: ["Radio Uno"], seconds: 20, refusal: null }),
    /Radio Uno stops meanwhile and starts again after\./,
  );
});

test("My setup checks each receiver that is here, and the check waits for the terms like the rest", () => {
  const my = src("radio/setup/MySetup.tsx"),
    c = src("radio/setup/Check.tsx"),
    asks = src("radio/setup/checkRun.ts");
  assert.match(my, /<h5 className="su-check-h">Check it<\/h5>/);
  assert.match(
    my,
    /!isGone\(d, rv\?\.dongles\) && \(/,
    "a receiver that isn't plugged in can't be checked",
  );
  assert.match(
    asks,
    /CHECK, \{ params: \{ id \} \}/,
    "the check's path, as radioCheckPath.test.mjs checks it",
  );
  assert.match(asks, /waitsForTerms\(e\)/);
  assert.match(c, /useCheck\(id, onDone\)/);
  assert.match(c, /Stop the check/);
  assert.match(
    c,
    /<summary>The numbers<\/summary>/,
    "not a second Details beside the receiver's own",
  );
  assert.doesNotMatch(c, /dangerouslySetInnerHTML/);
});

test("a stop's answer stands over a look at the check asked before it", async () => {
  const { mount, settle } = await import("./mount.mjs");
  const { useCheck } = await import("../src/radio/setup/checkRun.ts");
  const before = { pauses: [], seconds: 30, refusal: null };
  const going = { check: run([step("usb")], "running"), before };
  const looks = []; // the looks at the check, answered when the test says
  const real = globalThis.fetch;
  globalThis.fetch = async (_url, init) =>
    init?.method === "DELETE"
      ? Response.json({ check: { ...going.check, state: "cancelled" } })
      : new Promise((resolve) => looks.push(() => resolve(Response.json(going))));
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    const seen = {};
    const page = await mount(() => {
      Object.assign(seen, useCheck("a"));
      return null;
    });
    await settle(looks.shift()); // the first look: it runs
    await settle(() => mock.timers.tick(1000)); // a look once a second, on its way
    assert.equal(looks.length, 1);
    await settle(() => seen.cancel());
    assert.equal(seen.v.check.state, "cancelled");
    await settle(looks.shift()); // that look's answer, from before the stop: still running
    assert.equal(seen.v.check.state, "cancelled", "the stop stands");
    await page.unmount();
  } finally {
    mock.timers.reset();
    globalThis.fetch = real;
  }
});

test("a look that finds the run ended reloads the page around it; a stop's own answer doesn't", async () => {
  const { mount, settle } = await import("./mount.mjs");
  const { useCheck } = await import("../src/radio/setup/checkRun.ts");
  const before = { pauses: [], seconds: 30, refusal: null };
  let state = "running";
  const real = globalThis.fetch;
  globalThis.fetch = async (_url, init) =>
    init?.method === "DELETE"
      ? Response.json({ check: run([step("usb")], "cancelled") })
      : Response.json({ check: run([step("usb")], state), before });
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    let reloads = 0;
    const seen = {};
    const page = await mount(() => {
      Object.assign(
        seen,
        useCheck("a", () => reloads++),
      );
      return null;
    });
    await settle();
    assert.equal(seen.running, true);
    state = "done";
    await settle(() => mock.timers.tick(1000));
    assert.equal(seen.v.check.state, "done");
    assert.equal(reloads, 1, "the run ended: the page around it reloads");
    await page.unmount();

    state = "running";
    const again = await mount(() => {
      Object.assign(
        seen,
        useCheck("a", () => reloads++),
      );
      return null;
    });
    await settle();
    await settle(() => seen.cancel());
    assert.equal(seen.v.check.state, "cancelled");
    assert.equal(reloads, 1, "stopped here: nothing more");
    await again.unmount();
  } finally {
    mock.timers.reset();
    globalThis.fetch = real;
  }
});
