// A receiver the server sent to cover for one that can't run: what the server says (covering),
// the quiet sentence its lane, chip and row say beside what it writes, that the receiver covered
// for still says its stations come back to it, and what a screen reader is told as the cover goes
// back by itself (once; never for the person's own move, nor for covers there as the page opens).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { seenTrouble } from "../src/radio/trouble.ts";
import { coveringOf, coveringSentence, coverReturns, jobsOf } from "../src/radio/words.ts";

test("the server's covering is read as it says; anything else is nothing", () => {
  assert.deepEqual(coveringOf({ for: "a", back_to_mhz: 446.1 }), { for: "a", back_to_mhz: 446.1 });
  // where it doesn't say for which: still a cover
  assert.deepEqual(coveringOf({ for: null, back_to_mhz: 145 }), { for: null, back_to_mhz: 145 });
  assert.deepEqual(coveringOf({ back_to_mhz: 145 }), { for: null, back_to_mhz: 145 });
  // nowhere to go back to, absent, null, or not an object: nothing
  for (const x of [
    { for: "a" },
    { for: "a", back_to_mhz: "446.1" },
    { for: "a", back_to_mhz: NaN },
    undefined,
    null,
    false,
    "a",
    3,
  ]) {
    assert.equal(coveringOf(x), null, JSON.stringify(x));
  }
});

test("one quiet sentence: for which receiver, and where it goes back to, written as a move's line writes a centre", () => {
  assert.equal(
    coveringSentence({ for: "a", back_to_mhz: 446.1 }),
    "Covering for A. Goes back to 446.1 MHz when A is back.",
  );
  assert.equal(
    coveringSentence({ for: "c", back_to_mhz: 92.35 }),
    "Covering for C. Goes back to 92.35 MHz when C is back.",
  );
  assert.equal(
    coveringSentence({ for: "a", back_to_mhz: 446.10000000001 }),
    "Covering for A. Goes back to 446.1 MHz when A is back.",
  );
  assert.equal(
    coveringSentence({ for: null, back_to_mhz: 120.3 }),
    "Covering for another receiver. Goes back to 120.3 MHz when that one is back.",
  );
  assert.doesNotMatch(
    coveringSentence({ for: "a", back_to_mhz: 446.1 }),
    /broken|fault|error|fail|safe|secure|encrypt/i,
  );
});

test("a cover going back by itself is told once; a move of the person's, a cover still on, or none before: nothing", () => {
  const was = { a: null, b: { for: "a", back_to_mhz: 446.1 }, c: null };
  const rxs = (b) => [
    { id: "a", center_mhz: 92, covering: null },
    { id: "b", ...b },
    { id: "c", center_mhz: 120.3, covering: null },
  ];
  // back where it said, with no cover: went back
  assert.equal(
    coverReturns(was, rxs({ center_mhz: 446.1, covering: null })),
    "B went back to 446.1 MHz.",
  );
  // still covering (nothing changed), or the cover gone but somewhere else (the person moved it)
  assert.equal(
    coverReturns(was, rxs({ center_mhz: 92.35, covering: { for: "a", back_to_mhz: 446.1 } })),
    "",
  );
  assert.equal(coverReturns(was, rxs({ center_mhz: 97.5, covering: null })), "");
  // the person's own move there (Undo, say): their line says it
  assert.equal(
    coverReturns(was, rxs({ center_mhz: 446.1, covering: undefined }), (id) => id === "b"),
    "",
  );
  // an older server that never says covering: nothing, ever
  assert.equal(coverReturns({ a: null, b: null, c: null }, rxs({ center_mhz: 446.1 })), "");
  // and once told, the next look has nothing to say
  assert.equal(
    coverReturns({ a: null, b: null, c: null }, rxs({ center_mhz: 446.1, covering: null })),
    "",
  );
  // two at once, in one line
  const two = { b: { for: "a", back_to_mhz: 446.1 }, c: { for: "a", back_to_mhz: 120.3 } };
  assert.equal(
    coverReturns(two, [
      { id: "b", center_mhz: 446.1, covering: null },
      { id: "c", center_mhz: 120.3, covering: null },
    ]),
    "B went back to 446.1 MHz. C went back to 120.3 MHz.",
  );
});

const st = (id, name, mhz, running) => ({
  id,
  name,
  mhz,
  running,
  out_of_reach: null,
  reach_center_mhz: null,
});
const rx = (over = {}) => ({
  id: "c",
  center_mhz: 120.3,
  span_mhz: [119.1, 121.5],
  busy_code: null,
  held_elsewhere: null,
  scanning: false,
  stations: [],
  trouble: null,
  covering: null,
  ...over,
});
const kept = (over = {}) => ({
  id: "x",
  name: "Example FM",
  kind: "sdr",
  device: "a",
  privacy: "broadcast",
  running: true,
  available: true,
  reason: null,
  out_of_reach: null,
  written_by: null,
  ...over,
});
const live = () => false;
const troubleOf = (receivers) => (id) => seenTrouble(receivers.find((r) => r.id === id));

test("covered: the receiver covered for says its stations come back to it, pinned or not; the cover writes as before", () => {
  const stations = [
    st("valley", "Valley FM", 92.4, true),
    st("harbour", "Harbour Talk", 92.9, true),
  ];
  const receivers = [
    rx({ id: "a", center_mhz: 92, trouble: "unplugged" }),
    rx({ id: "b", center_mhz: 92.35, stations, covering: { for: "a", back_to_mhz: 446.1 } }),
    rx({ id: "c" }),
  ];
  // pinned to A, as before
  const pinned = ["valley", "harbour"].map((id) =>
    kept({ id, receiver: "a", pinned: "a", written_by: "b" }),
  );
  let jobs = jobsOf(receivers, pinned, troubleOf(receivers), live);
  assert.equal(
    `${jobs.a.trouble.sentence} ${jobs.a.trouble.next}`,
    "Receiver A isn't plugged in. Its stations come back to it when it's back.",
  );
  assert.equal(jobs.b.trouble, null);
  assert.equal(jobs.b.words, "writing 2 stations");
  // not pinned: the cover brings them home too
  const given = pinned.map((k) => ({ ...k, pinned: null }));
  jobs = jobsOf(receivers, given, troubleOf(receivers), live);
  assert.equal(jobs.a.trouble.next, "Its stations come back to it when it's back.");
  // no cover (an older server, or the person moved B): as before, only its picture
  const plain = receivers.map((r) => ({ ...r, covering: null }));
  jobs = jobsOf(plain, given, troubleOf(plain), live);
  assert.equal(jobs.a.trouble.next, "Its picture comes back when it's plugged in again.");
});

/** The page's own modules import without extensions, as Vite resolves them. */
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

test("the radio view gives each receiver its covering, and none where the server doesn't say", async () => {
  const { radioView } = await import("../src/radio/data.ts");
  const base = {
    id: "a",
    center_mhz: 92,
    span_mhz: [90.8, 93.2],
    tunes_mhz: [[24, 1766]],
    stations: [],
  };
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [
        { ...base },
        { ...base, id: "b", center_mhz: 92.35, covering: { for: "a", back_to_mhz: 446.1 } },
        { ...base, id: "c", covering: null },
      ],
    });
  const v = await radioView();
  assert.deepEqual(
    v.receivers.map((r) => [r.id, r.covering]),
    [
      ["a", null],
      ["b", { for: "a", back_to_mhz: 446.1 }],
      ["c", null],
    ],
  );
});

test("the lane's notes read cleanly over the waterfall and its marks, and leave the marks' names by the now edge in sight", () => {
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  const tokens = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");
  const rule = (sel) => css.match(new RegExp(`^\\${sel} \\{([^}]*)\\}`, "m"))?.[1] ?? "";
  const prop = (sel, name) =>
    rule(sel)
      .match(new RegExp(`(?:^|;)\\s*${name}:\\s*([^;]+)`))?.[1]
      .trim();
  // a solid ground: the lane's own colour, a plain colour in every theme, never one with see-through
  assert.equal(prop(".rd-note", "background"), "var(--band)");
  const bands = [...tokens.matchAll(/--band:\s*([^;]+);/g)].map((m) => m[1].trim());
  assert.ok(bands.length > 0 && bands.every((c) => /^#[0-9a-f]{6}$/i.test(c)), bands.join(", "));
  // drawn above the marks' names and the caption
  assert.ok(+prop(".rd-notes", "z-index") > +prop(".rd-tname", "z-index"));
  assert.ok(+prop(".rd-notes", "z-index") > +prop(".rd-cap", "z-index"));
  // they end at least 150 px short of the now edge (the overlay's right inset, their own left)
  const inset = +prop(".rd-ov", "inset").split(/\s+/)[1].replace("px", ""),
    left = +prop(".rd-notes", "left").replace("px", "");
  const less = [
    ...(prop(".rd-notes", "max-width").match(/calc\(100% (- \d+px ?)+\)/)?.[0] ?? "").matchAll(
      /- (\d+)px/g,
    ),
  ].reduce((t, m) => t + +m[1], 0);
  assert.ok(less - inset - left >= 150, `${less} - ${inset} - ${left}`);
});
