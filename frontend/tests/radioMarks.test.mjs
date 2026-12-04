// The detector's marks on the Radio screen: reading the server's answer (and a server without
// marks), where they sit on the lanes and the ruler, how each state looks and what it says, what
// the server's table makes of each kind (walkie-talkies quiet until listening to them is
// confirmed, digital finds like any other), forgetting a ghost, and a ghost fading as it ages.
// The stand-in answer (fixtures/radioMarks.json) is shaped as the marks endpoint's, on the page
// fixture's made-up sky, with every time written against T0.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { laneNames } from "../src/radio/laneNames.ts";
import {
  fetchMarks,
  finds,
  GHOST_FLOOR,
  ghostFade,
  ignoredWords,
  inSpan,
  kindTitle,
  kindWords,
  lookingOf,
  markLook,
  markRank,
  marksFrom,
  marksPath,
  markMode,
  markWord,
  NEW_HOLD_S,
  NO_MARKS,
  newsOf,
  nextSignal,
  parseMarks,
  rulerDots,
  sameMarks,
  sameSignal,
  seenOnly,
  unhidden,
} from "../src/radio/marks.ts";
import { makeRuler } from "../src/radio/scale.ts";
import { keptNothing } from "../src/radio/offers.ts";
import { rulesWith } from "./kindTable.mjs";

const FX = JSON.parse(readFileSync(new URL("./fixtures/radioMarks.json", import.meta.url), "utf8"));
const T0 = 1800000000;
const clock = (t) => `t${Math.round(t - T0)}`;
const M = parseMarks(FX);
const byId = (id) => M.marks.find((m) => m.id === id);
/** Receivers as on the page fixture: a on FM, b on the walkie-talkies, c on the airband. */
const WINDOWS = { a: [90.8, 93.2], b: [444.9, 447.3], c: [119.1, 121.5] };
const covered = (m) => Object.values(WINDOWS).some(([lo, hi]) => m.mhz > lo && m.mhz < hi);
// the server's table by default, as Screen.tsx reads it for each mark
const RULES = rulesWith();
const look = (m, now = T0, rules = RULES) =>
  markLook(m, now, clock, {
    covered: covered(m),
    memoryOnly: keptNothing(rules, m.privacy),
    quiet: seenOnly(m.privacy, rules),
  });
const LOOKS = Object.fromEntries(M.marks.map((m) => [m.id, look(m)]));
const fmt = (mhz) => mhz.toFixed(3);

// ---- the answer ----

test("the answer is read as the contract shapes it, lowest first, each frequency to the kHz", () => {
  assert.equal(M.available, true);
  assert.equal(M.marks.length, FX.marks.length);
  assert.deepEqual(
    M.marks.map((m) => m.freq_hz),
    [...M.marks.map((m) => m.freq_hz)].sort((a, b) => a - b),
  );
  assert.equal(byId(4460).mhz, 446.031);
  assert.equal(M.steadyIgnored, 1);
  assert.equal(M.wideIgnored, 2);
  assert.equal(M.letGo, 0);
  assert.equal(M.looks.length, 3);
  // ids are the server's numbers; held_by, the receivers whose window covers a mark now
  assert.equal(byId(924).id, 924);
  assert.deepEqual(byId(924).held_by, ["a"]);
  assert.deepEqual(byId(4460).held_by, ["b"]);
  assert.deepEqual(byId(975).held_by, []);
});

test("a mark's name is the server's, whatever its kind: the page holds back none", () => {
  const [m] = parseMarks({
    marks: [{ id: 7, freq_hz: 211.648e6, state: "seen", privacy: "digital", name: "Some service" }],
  }).marks;
  assert.equal(m.name, "Some service");
  const [b] = parseMarks({
    marks: [{ id: 8, freq_hz: 92.4e6, state: "here", privacy: "broadcast", name: "VALLEY" }],
  }).marks;
  assert.equal(b.name, "VALLEY");
});

test("a malformed mark is left out; one that doesn't say its kind of radio counts as private", () => {
  const v = parseMarks({
    marks: [
      { id: 1, freq_hz: 92e6, state: "here" },
      { id: 2, freq_hz: 93e6, state: "gone" },
      { id: 3, state: "here" },
      { freq_hz: 94e6, state: "here" },
      { id: 1.5, freq_hz: 95e6, state: "here" },
      { id: "m-6", freq_hz: 96e6, state: "here" },
      null,
      "x",
    ],
    steady_ignored: -2,
    wide_ignored: "many",
    let_go: "lots",
    looks: [{ receiver: "a" }],
  });
  assert.equal(v.marks.length, 1);
  assert.equal(v.marks[0].id, 1);
  assert.equal(v.marks[0].privacy, "private");
  assert.equal(v.marks[0].kind, null);
  assert.deepEqual(v.marks[0].held_by, []);
  assert.equal(v.steadyIgnored, 0);
  assert.equal(v.wideIgnored, 0);
  assert.equal(v.letGo, 0);
  assert.deepEqual(v.looks, []);
  // an older server says nothing of stray wide signals, nor of marks let go: none
  const { wide_ignored: _, let_go: __, ...older } = FX;
  assert.equal(parseMarks(older).wideIgnored, 0);
  assert.equal(parseMarks(older).letGo, 0);
  assert.equal(NO_MARKS.wideIgnored, 0);
  assert.equal(NO_MARKS.letGo, 0);
  assert.equal(parseMarks({ ...FX, let_go: 12.7 }).letGo, 12);
  assert.equal(parseMarks({ ...FX, let_go: -3 }).letGo, 0);
  assert.deepEqual(parseMarks(null).marks, []);
  // an id written as digits is the same number
  assert.equal(parseMarks({ marks: [{ id: "42", freq_hz: 92e6, state: "here" }] }).marks[0].id, 42);
  // held_by is a list of receivers; anything else is none
  const l = parseMarks({
    marks: [
      { id: 9, freq_hz: 92e6, state: "here", held_by: ["a", "c"] },
      { id: 10, freq_hz: 93e6, state: "here", held_by: "valley" },
    ],
  }).marks;
  assert.deepEqual(l[0].held_by, ["a", "c"]);
  assert.deepEqual(l[1].held_by, []);
});

test("steady carriers are only counted: no mark is a line", () => {
  const v = parseMarks({
    marks: [{ id: 5, freq_hz: 433.92e6, kind: "line", state: "here", new: true, first_seen: 1 }],
    steady_ignored: 1,
  });
  assert.equal(v.marks[0].kind, null);
  assert.equal(markLook(v.marks[0], 1e9, clock).isNew, false);
});

test("whether a mark appeared while a receiver was looking is the server's: only a true says so", () => {
  const one = (o) =>
    parseMarks({ marks: [{ id: 5, freq_hz: 92e6, state: "here", ...o }] }).marks[0].new;
  assert.equal(one({ new: true }), true);
  assert.equal(one({ new: false }), false);
  assert.equal(one({}), false); // an older server
  assert.equal(one({ new: "true" }), false);
  assert.equal(one({ new: 1 }), false);
  // a mark that turns new (or stops being) draws again
  assert.equal(
    sameMarks(
      M,
      parseMarks({ ...FX, marks: FX.marks.map((m) => (m.id === 924 ? { ...m, new: true } : m)) }),
    ),
    false,
  );
});

test("a server without the marks endpoint (404) has no marks: nothing is drawn, nothing is wrong", async () => {
  assert.deepEqual(marksFrom(404, { error: "no such endpoint" }), NO_MARKS);
  assert.equal(NO_MARKS.available, false);
  const asked = [];
  const v = await fetchMarks(
    async (path) => {
      asked.push(path);
      return { status: 404, body: { error: "no such endpoint" } };
    },
    24,
    1766,
  );
  assert.equal(v.available, false);
  assert.deepEqual(v.marks, []);
  assert.deepEqual(asked, ["/radio/marks?lo=24&hi=1766"]);
});

test("any other refusal is an error the poll keeps asking through, in the server's words", async () => {
  assert.throws(() => marksFrom(500, { error: "the detector stopped" }), /the detector stopped/);
  assert.throws(() => marksFrom(403, {}), /403/);
  await assert.rejects(
    fetchMarks(async () => ({ status: 409, body: { error: "busy" } }), 24, 1766),
    /busy/,
  );
  const ok = await fetchMarks(async () => ({ status: 200, body: FX }), 24, 1766);
  assert.equal(ok.marks.length, FX.marks.length);
});

test("the marks are asked for over what the dial shows, to the kHz, for one receiver if wanted", () => {
  assert.equal(marksPath(24, 1766), "/radio/marks?lo=24&hi=1766");
  assert.equal(marksPath(87.50049, 108), "/radio/marks?lo=87.5&hi=108");
  assert.equal(marksPath(24, 1766, "b"), "/radio/marks?lo=24&hi=1766&receiver=b");
});

test("the same answer again is kept as it was, so nothing draws again", () => {
  assert.equal(sameMarks(M, parseMarks(FX)), true);
  assert.equal(sameMarks(M, parseMarks({ ...FX, steady_ignored: 2 })), false);
  assert.equal(sameMarks(M, parseMarks({ ...FX, wide_ignored: 3 })), false);
  assert.equal(sameMarks(M, parseMarks({ ...FX, let_go: 1 })), false);
  assert.equal(sameMarks(null, M), false);
});

test("a mark on the air seen again at the next look draws nothing new; one changing state does", () => {
  const again = (f) => parseMarks({ ...FX, marks: FX.marks.map((m) => (m.id === 924 ? f(m) : m)) });
  assert.equal(
    sameMarks(
      M,
      again((m) => ({ ...m, last_seen: m.last_seen + 1, seen_looks: m.seen_looks + 1 })),
    ),
    true,
  );
  assert.equal(
    sameMarks(M, parseMarks({ ...FX, looks: FX.looks.map((l) => ({ ...l, t: l.t + 1 })) })),
    true,
  );
  assert.equal(
    sameMarks(
      M,
      again((m) => ({ ...m, state: "seen" })),
    ),
    false,
  );
  assert.equal(
    sameMarks(M, parseMarks({ ...FX, looks: FX.looks.map((l) => ({ ...l, settled: true })) })),
    false,
  );
  // once it has left, when it was last seen is shown, so it counts
  const ghost = (f) => parseMarks({ ...FX, marks: FX.marks.map((m) => (m.id === 918 ? f(m) : m)) });
  assert.equal(
    sameMarks(
      M,
      ghost((m) => ({ ...m, last_seen: m.last_seen + 1 })),
    ),
    false,
  );
});

// ---- where they sit ----

test("a lane names its kept stations with their marks first, then new marks, then the rest", () => {
  const [lo, hi] = WINDOWS.a;
  const kept = [
    { id: "valley", name: "Valley FM", mhz: 92.4, on: true },
    { id: "harbour", name: "Harbour Talk", mhz: 92.9, on: true },
  ];
  const names = laneNames(lo, hi, [], kept, M.marks, LOOKS, { mhz: null, mark: null }, (f) =>
    f.toFixed(1),
  );
  assert.deepEqual(
    names.map((n) => n.label),
    ["Valley FM", "Harbour Talk", "91.3", "92.7", "Sample Radio"],
  );
  // the kept names carry their marks, found by frequency
  assert.equal(names[0].mark.id, 924);
  assert.equal(names[1].mark.id, 929);
  assert.equal(names[2].mark.look.isNew, true);
  // only marks inside the window: nothing from another receiver's, nor from outside every window
  for (const n of names) assert.ok(n.mhz > lo && n.mhz < hi, n.label);
  assert.ok(!names.some((n) => n.mark?.id === 975 || n.mark?.id === 4460));
});

test("what a scan heard and a mark stand for together is one name, the scan's name if the mark has none", () => {
  const heard = [
    { mhz: 91.3, band: "fm", privacy: "broadcast", name: "RIVER" },
    { mhz: 92.1, band: "fm", privacy: "broadcast", name: null },
  ];
  const names = laneNames(90.8, 93.2, heard, [], M.marks, LOOKS, { mhz: null, mark: 913 }, (f) =>
    f.toFixed(1),
  );
  const river = names.filter((n) => Math.abs(n.mhz - 91.3) < 0.06);
  assert.equal(river.length, 1);
  assert.equal(river[0].label, "RIVER");
  assert.equal(river[0].sel, true);
  assert.equal(river[0].mark.id, 913);
  // heard where no mark is still shows, quieter when unnamed, after the marks
  assert.equal(names[names.length - 1].label, "92.1");
  assert.equal(names[names.length - 1].mark, null);
  assert.equal(names[names.length - 1].dim, true);
});

test("the ruler has a dot for every mark, inside a receiver's window or not", () => {
  const r = makeRuler(800);
  const dots = rulerDots(M.marks, LOOKS, r.y);
  const ids = dots.flatMap((d) => d.ids);
  assert.deepEqual([...ids].sort(), M.marks.map((m) => m.id).sort());
  // outside every window: still on the ruler, where their frequency is
  for (const id of [975, 983, 1455, 2116]) {
    const m = byId(id);
    assert.ok(!covered(m), id);
    const d = dots.find((x) => x.ids.includes(id));
    assert.ok(Math.abs(d.y - r.y(m.mhz)) < 4, id);
  }
});

test("marks too close to tell apart on the ruler share one dot, drawn as the most telling of them", () => {
  const r = makeRuler(800);
  const dots = rulerDots(M.marks, LOOKS, r.y);
  // the three walkie-talkie channels are well under a pixel apart on the log ruler
  const pmr = dots.find((d) => d.ids.includes(4460));
  assert.deepEqual([...pmr.ids].sort(), [4460, 4461, 4462]);
  assert.equal(pmr.top.id, 4460); // active before here before quiet (and no New on private radio)
  // FM marks at 91.3 and 91.8 MHz are apart even on an 800 px ruler? Only a few px: they share
  const fm = dots.filter((d) => d.ids.some((id) => byId(id).band === "fm"));
  assert.ok(fm.length >= 2);
  for (const d of fm)
    assert.ok(markRank(LOOKS[d.top.id]) <= Math.min(...d.ids.map((id) => markRank(LOOKS[id]))));
});

test("a frequency is the same signal as a mark within a quarter channel of its kind", () => {
  assert.equal(sameSignal({ mhz: 92.4, kind: "wide" }, 92.44), true);
  assert.equal(sameSignal({ mhz: 92.4, kind: "wide" }, 92.46), false);
  assert.equal(sameSignal({ mhz: 446.031, kind: "narrow" }, 446.03125), true);
  assert.equal(sameSignal({ mhz: 446.031, kind: "narrow" }, 446.0375), false);
  assert.deepEqual(
    inSpan(M.marks, 119.1, 121.5)
      .map((m) => m.id)
      .sort(),
    [1197, 1205, 1209],
  );
});

// ---- states ----

test("each state has its own look and words", () => {
  const L = (id) => LOOKS[id];
  assert.deepEqual(
    [L(924).shape, L(924).dot, L(924).after, L(924).words],
    ["here", "fill", "", "On the air now"],
  );
  assert.deepEqual(
    [L(1205).shape, L(1205).dot, L(1205).after, L(1205).words],
    ["active", "lit", " · active now", "Active now"],
  );
  assert.deepEqual(
    [L(1197).shape, L(1197).dot, L(1197).after, L(1197).words],
    ["quiet", "dim", " · quiet now, last active t-180", "Quiet now · last active t-180"],
  );
  assert.deepEqual(
    [L(975).shape, L(975).dot, L(975).after, L(975).words],
    ["seen", "ring", " · seen t-3600", "Last seen t-3600"],
  );
  assert.deepEqual(
    [L(983).shape, L(983).dot, L(983).after, L(983).words],
    ["ghost", "faint", " · not seen since t-80000", "Not seen now · last seen t-80000"],
  );
  // a steady wide mark not held while a window covers it is looked for again; not yet a ghost
  assert.deepEqual(
    [L(926).shape, L(926).dot, L(926).after, L(926).words],
    ["missing", "dim", " · not seen just now, looking again", "Not seen just now · looking again"],
  );
  // ghosts are the only marks that can be forgotten, and never offer Keep
  for (const m of M.marks) assert.equal(LOOKS[m.id].dismiss, m.state === "ghost", m.id);
  assert.equal(L(918).keep, false);
  assert.equal(L(924).keep, true);
});

test("seen and missing are told apart by whether a receiver's window covers the mark, and only for wide ones", () => {
  const seen = byId(926);
  assert.equal(markLook(seen, T0, clock, { covered: false }).shape, "seen");
  assert.equal(markLook(seen, T0, clock, { covered: true }).shape, "missing");
  // without a word from the page, the server's held_by says whether a window covers it
  assert.equal(markLook(seen, T0, clock).shape, "missing");
  assert.equal(markLook({ ...seen, held_by: [] }, T0, clock).shape, "seen");
  // steady or not, a wide one covered and missed is looked for again, not yet gone
  const l = markLook({ ...seen, steady: false }, T0, clock, { covered: true });
  assert.deepEqual(
    [l.after, l.words],
    [" · not seen just now, looking again", "Not seen just now · looking again"],
  );
  // a narrow channel covered and silent is just seen: it talks now and then
  assert.equal(markLook({ ...byId(1455) }, T0, clock, { covered: true }).shape, "seen");
});

test("New: a place the server calls new (never found before), for a minute from when it was first seen", () => {
  assert.equal(LOOKS[913].isNew, true);
  assert.equal(LOOKS[913].words, "New here · on the air now");
  assert.equal(LOOKS[1209].isNew, true);
  assert.equal(LOOKS[924].isNew, false);
  const m = byId(913),
    first = m.first_seen;
  assert.equal(look(m, first + NEW_HOLD_S - 1).isNew, true);
  assert.equal(look(m, first + NEW_HOLD_S).isNew, false);
  assert.equal(look(m, T0 + NEW_HOLD_S + 20).isNew, false);
  // a page clock a little behind the server's is no reason to miss it
  assert.equal(look(m, first - 4).isNew, true);
  // without a first time there is nothing to count from
  assert.equal(look({ ...m, first_seen: null }).isNew, false);
  // the server's `new` alone decides: not new, never New, whatever its state
  assert.equal(look({ ...byId(983), first_seen: T0 - 5 }).isNew, false);
  assert.equal(look({ ...byId(975), first_seen: T0 - 5 }).isNew, false);
  // a new place first seen while quiet now is New too; the older rule (appeared) is read, not used
  assert.equal(look({ ...byId(975), new: true, first_seen: T0 - 5 }).isNew, true);
  assert.equal(byId(913).appeared, false);
  assert.equal(markRank(LOOKS[913]), 0);
});

test("New only where the server says new: a first look, the store and an older server light nothing", () => {
  const m = byId(913),
    first = m.first_seen,
    fmtF = (f) => f.toFixed(3);
  const all = (x, now = T0) => {
    const l = look(x, now);
    return {
      tag: l.isNew,
      words: l.words.startsWith("New here"),
      first: markRank(l) === 0,
      told: newsOf(x, l, "FM radio", fmtF) != null,
    };
  };
  const yes = { tag: true, words: true, first: true, told: true },
    no = { tag: false, words: false, first: false, told: false };
  // new: true, inside the minute: the tag, its words, first on the ruler (the ring), told once
  assert.equal(m.new, true);
  assert.ok(T0 - first < NEW_HOLD_S);
  assert.deepEqual(all(m), yes);
  // new: true, after the minute
  assert.deepEqual(all(m, first + NEW_HOLD_S), no);
  // new: false (on the air already at the first look, or read back from the store), however recent
  assert.deepEqual(all({ ...m, new: false }), no);
  assert.equal(byId(924).new, false);
  assert.deepEqual(all({ ...byId(924), first_seen: T0 - 5 }), no);
  // the field absent (an older server): as false
  const { new: _, ...old } = FX.marks.find((x) => x.id === 913);
  const parsed = parseMarks({ marks: [old] }).marks[0];
  assert.equal(parsed.new, false);
  assert.deepEqual(all(parsed), no);
  // walkie-talkies with new: true, before listening to them is confirmed: never New, never told
  const p = byId(4462);
  assert.equal(p.new, true);
  assert.ok(T0 - p.first_seen < NEW_HOLD_S);
  assert.deepEqual(all(p), no);
  // a digital find is a find like any other: New where the server says so
  assert.deepEqual(all({ ...byId(2116), new: true, first_seen: T0 - 5, state: "here" }), yes);
});

test("a screen reader is told of a new mark once, in plain words", () => {
  assert.equal(
    newsOf(byId(913), LOOKS[913], "FM radio", fmt),
    "New here: a wide signal at 91.300 MHz, FM radio",
  );
  assert.equal(newsOf(byId(924), LOOKS[924], "FM radio", fmt), null);
});

// ---- what the table makes of each kind ----

test("walkie-talkies are only seen until listening to them is confirmed: never New, never lit, never announced; then as any other", () => {
  for (const id of [4460, 4461, 4462]) {
    const m = byId(id),
      l = LOOKS[id];
    assert.equal(seenOnly(m.privacy, RULES), true, id);
    assert.equal(l.seenOnly, true, id);
    assert.equal(l.isNew, false, id);
    assert.notEqual(l.dot, "lit", id);
    assert.equal(newsOf(m, l, "x", fmt), null, id);
  }
  // 4462 is as new as a mark can be, and active, unconfirmed walkie-talkies are not lit
  assert.ok(T0 - byId(4462).first_seen < NEW_HOLD_S);
  assert.equal(LOOKS[4460].shape, "active");
  assert.equal(LOOKS[4460].dot, "fill");
  assert.equal(markWord("private", RULES), "seen");
  assert.equal(markWord("broadcast", RULES), "found");
  assert.equal(
    seenOnly("some-new-kind", RULES),
    true,
    "a kind the table doesn't carry stays quiet",
  );
  // the person's own tick: lit and New as any other
  const yes = rulesWith(["private"]);
  assert.equal(seenOnly("private", yes), false);
  assert.equal(markWord("private", yes), "found");
  assert.equal(look(byId(4460), T0, yes).dot, "lit");
  assert.equal(look(byId(4462), T0, yes).isNew, true);
});

test("a digital find is listed, lit and named like any other; its fact is said where Hear it and Add would be", () => {
  const d = byId(2116),
    l = LOOKS[2116];
  assert.equal(seenOnly("digital", RULES), false);
  assert.equal(l.seenOnly, false);
  assert.equal(markWord("digital", RULES), "found");
  assert.equal(look({ ...d, state: "active" }).dot, "lit");
  assert.equal(l.keep, true, "not a ghost: its row says the kind's fact in place of Add");
});

test("a mark's times say they go back only to when Wavescribe started where its kind keeps nothing", () => {
  assert.equal(LOOKS[4461].words, "Quiet now · last active t-300 (since Wavescribe started)");
  // a digital find's frequency and time are kept, by default
  assert.equal(LOOKS[2116].words, "Last seen t-3000");
  assert.equal(LOOKS[1197].words, "Quiet now · last active t-180");
  // the digital finds' keeping set to nothing: theirs too
  const none = structuredClone(RULES);
  none.digital.kept = { line: "Nothing kept", days: 0, sound: false, leaves: false };
  assert.equal(look(byId(2116), T0, none).words, "Last seen t-3000 (since Wavescribe started)");
});

test("no mark says heard, encrypted, or anything like a promise", () => {
  const all = [];
  for (const m of M.marks)
    for (const covered of [true, false])
      for (const memoryOnly of [true, false]) {
        for (const st of ["here", "active", "quiet", "seen", "ghost"]) {
          const l = markLook({ ...m, state: st }, T0, clock, { covered, memoryOnly });
          all.push(l.after, l.words);
        }
      }
  all.push(kindTitle("wide"), kindTitle("narrow"), kindTitle("am"), kindTitle(null));
  for (const [s, w] of [
    [3, 0],
    [0, 2],
    [3, 2],
    [1, 1],
  ])
    all.push(ignoredWords(s, w).text, ignoredWords(s, w).title);
  for (const s of all) assert.doesNotMatch(s, /heard|encrypt|safe|secure|legal/i, s);
  assert.deepEqual(["wide", "narrow", "am", null].map(kindWords), [
    "wide",
    "narrow",
    "narrow",
    "narrow",
  ]);
});

test("a digital mark is drawn and named on a lane like any other, and an unconfirmed walkie-talkie stays quiet there", () => {
  const dab = { ...byId(2116), name: "SOME MULTIPLEX" };
  const names = laneNames(
    210,
    213,
    [],
    [],
    [dab],
    { [dab.id]: look(dab) },
    { mhz: null, mark: null },
    (f) => f.toFixed(3),
  );
  assert.equal(names.length, 1);
  assert.equal(names[0].label, "SOME MULTIPLEX");
  const pmr = laneNames(444.9, 447.3, [], [], M.marks, LOOKS, { mhz: null, mark: null }, fmt);
  assert.ok(pmr.length >= 3);
  for (const n of pmr) assert.equal(n.dim, true, n.label);
});

// ---- forgetting, and ageing ----

test("a forgotten ghost stays hidden while it is a ghost, and shows again once it is back on the air", () => {
  const forgot = new Set([918]);
  let v = unhidden(M.marks, forgot);
  assert.ok(!v.marks.some((m) => m.id === 918));
  assert.equal(v.marks.length, M.marks.length - 1);
  assert.deepEqual([...v.hidden], [918]);
  // still forgotten while the server stops sending it
  v = unhidden(
    M.marks.filter((m) => m.id !== 918),
    forgot,
  );
  assert.deepEqual([...v.hidden], [918]);
  // back on the air: shown, and no longer forgotten
  const back = M.marks.map((m) => (m.id === 918 ? { ...m, state: "here" } : m));
  v = unhidden(back, forgot);
  assert.ok(v.marks.some((m) => m.id === 918));
  assert.equal(v.hidden.size, 0);
  // the set given is never changed
  assert.deepEqual([...forgot], [918]);
});

test("a ghost can still be heard: Hear it in its band's list and in Selected, beside Forget it", async () => {
  const { buttons, selected } = await import("./radioDrawn.mjs");
  const [ghost] = parseMarks({
    marks: [
      {
        ...FX.marks.find((m) => m.id === 918),
        id: 1,
        freq_hz: 6123000,
        kind: "narrow",
        width_hz: 10000,
        band: "sw-49m",
      },
    ],
  }).marks;
  const more = { marks: [ghost], looks: { 1: look(ghost) } };
  assert.equal(more.looks[1].dismiss, true);
  const row = selected({ t: "band", id: "sw-49m" }, [], undefined, more);
  assert.ok(buttons(row).includes("Hear it"));
  const at = selected({ t: "mark", id: 1, mhz: 6.123 }, [], undefined, more);
  assert.ok(buttons(at).includes("Hear it"));
  assert.ok(buttons(at).includes("Forget it"));
  // keeping it stays as it was: a ghost offers no Add
  assert.ok(!buttons(at).includes("Add as a station…"));
});

test("a ghost fades in steps as it ages, never out, and never below the floor", () => {
  assert.equal(ghostFade(0), 0.8);
  assert.equal(ghostFade(599), 0.8);
  assert.equal(ghostFade(600), 0.7);
  assert.equal(ghostFade(3600), 0.62);
  assert.equal(ghostFade(6 * 3600), GHOST_FLOOR);
  assert.equal(ghostFade(30 * 86400), GHOST_FLOOR);
  assert.equal(ghostFade(Infinity), GHOST_FLOOR);
  let last = 1;
  for (let s = 0; s < 2 * 86400; s += 300) {
    const f = ghostFade(s);
    assert.ok(f <= last && f >= GHOST_FLOOR, String(s));
    last = f;
  }
  // as the mark is drawn: by how long ago it was last seen; anything not a ghost is drawn whole
  assert.equal(look(byId(918), T0 - 300).fade, 0.8); // just gone
  assert.equal(LOOKS[918].fade, 0.7); // ten minutes on
  assert.equal(look(byId(918), T0 + 3600).fade, 0.62);
  assert.equal(LOOKS[983].fade, GHOST_FLOOR);
  assert.equal(look({ ...byId(983), last_seen: null }).fade, GHOST_FLOOR);
  for (const m of M.marks) if (m.state !== "ghost") assert.equal(LOOKS[m.id].fade, 1, m.id);
});

// ---- around them ----

test("a lane is looking while its detector learns the window, from its session or else its latest look", () => {
  assert.equal(lookingOf("c", null, M.looks), "looking");
  assert.equal(lookingOf("a", null, M.looks), null);
  assert.equal(lookingOf("z", null, M.looks), null);
  assert.equal(lookingOf("c", { settling: false, deaf: false }, M.looks), null);
  assert.equal(lookingOf("a", { settling: true, deaf: false }, []), "looking");
  assert.equal(lookingOf("a", { settling: false, deaf: true }, []), "paused");
  const deaf = [
    { receiver: "a", lo_hz: 1, hi_hz: 2, t: 5, settled: true, deaf: true },
    { receiver: "a", lo_hz: 1, hi_hz: 2, t: 1, settled: false, deaf: false },
  ];
  assert.equal(lookingOf("a", null, deaf), "paused");
});

test("what is left undrawn is one quiet line, read naturally for each mix, and only when there is some", () => {
  const STEADY =
    "A steady carrier is a constant tone that carries nothing: a device left on, or one of the receiver's own.";
  const STEADIES =
    "Steady carriers are constant tones that carry nothing: devices left on, or the receiver's own.";
  const WIDE =
    "A stray wide signal is a wide signal where this band has only narrow ones, usually a strong broadcast station leaking in.";
  const WIDES =
    "Stray wide signals are wide signals where the band has only narrow ones, usually strong broadcast stations leaking in.";
  // neither: nothing
  assert.deepEqual(ignoredWords(0, 0), { text: "", title: "" });
  // only steady
  assert.deepEqual(ignoredWords(1, 0), {
    text: "Ignoring 1 steady carrier",
    title: `${STEADY} It isn't marked.`,
  });
  assert.deepEqual(ignoredWords(2, 0), {
    text: "Ignoring 2 steady carriers",
    title: `${STEADIES} They aren't marked.`,
  });
  // only wide
  assert.deepEqual(ignoredWords(0, 1), {
    text: "Ignoring 1 stray wide signal",
    title: `${WIDE} It isn't marked.`,
  });
  assert.deepEqual(ignoredWords(0, 3), {
    text: "Ignoring 3 stray wide signals",
    title: `${WIDES} They aren't marked.`,
  });
  // both, each singular or plural on its own
  assert.deepEqual(ignoredWords(2, 1), {
    text: "Ignoring 2 steady carriers and 1 stray wide signal",
    title: `${STEADIES} ${WIDE} They aren't marked.`,
  });
  assert.deepEqual(ignoredWords(1, 1), {
    text: "Ignoring 1 steady carrier and 1 stray wide signal",
    title: `${STEADY} ${WIDE} They aren't marked.`,
  });
  assert.equal(ignoredWords(1, 4).text, "Ignoring 1 steady carrier and 4 stray wide signals");
  assert.equal(ignoredWords(5, 2).text, "Ignoring 5 steady carriers and 2 stray wide signals");
  // as the answer gives them, and from an older server (no wide_ignored): the steady ones only
  assert.equal(
    ignoredWords(M.steadyIgnored, M.wideIgnored).text,
    "Ignoring 1 steady carrier and 2 stray wide signals",
  );
  const { wide_ignored: _, ...older } = FX;
  const o = parseMarks(older);
  assert.equal(ignoredWords(o.steadyIgnored, o.wideIgnored).text, "Ignoring 1 steady carrier");
});

test("a band's count takes in the marks no scan heard, once each", () => {
  const heard = [{ mhz: 91.3, band: "fm", privacy: "broadcast" }];
  const all = finds(heard, M.marks);
  assert.equal(
    all.filter((f) => f.band === "fm").length,
    M.marks.filter((m) => m.band === "fm" && m.state !== "ghost").length,
  );
  assert.equal(finds([], []).length, 0);
});

test("a band's count says what is there, not what once was: ghosts aren't counted", () => {
  // FM holds two ghosts (91.8 and 98.3) among its seven marks
  const fm = (fs) => fs.filter((f) => f.band === "fm").length;
  assert.equal(fm(finds([], M.marks)), 5);
  // what a scan heard where only a ghost is now isn't counted either; where a mark is still there, once
  const heard = [
    { mhz: 91.8, band: "fm", privacy: "broadcast" },
    { mhz: 98.3, band: "fm", privacy: "broadcast" },
    { mhz: 92.4, band: "fm", privacy: "broadcast" },
  ];
  assert.equal(fm(finds(heard, M.marks)), 5);
  // heard where no mark stands at all is still counted: nothing says it has gone
  assert.equal(fm(finds([{ mhz: 104.5, band: "fm", privacy: "broadcast" }], M.marks)), 6);
  // a ghost back on the air counts again
  const back = M.marks.map((m) => (m.id === 918 ? { ...m, state: "here" } : m));
  assert.equal(fm(finds(heard, back)), 6);
});

// A ghost's name is an outline of --band-ink at its fade; the words after it are --band-ink-2,
// whole. Against the lane (--band) in every look and theme (styles/tokens.css), both are 4.5:1 or
// more: the outline at the floor (4.9:1 at the least, Warm light), the words after it at every step
// (6.4:1 at the least, Warm light). The outline is drawn 1 px wide (at
// 0.6 px it rendered fainter than its colour), and only the name fades.
test("a ghost's name keeps 4.5:1 at its faintest, and the words after it stay whole, in every look", () => {
  const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");
  const sets = [
    ...css.matchAll(
      /--band:\s*(#[0-9a-f]{6});\s*--band-ink:\s*(#[0-9a-f]{6});\s*--band-ink-2:\s*(#[0-9a-f]{6});/gi,
    ),
  ];
  assert.ok(sets.length >= 9, `the three looks, light and dark: ${sets.length}`);
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const lin = (v) => {
    v /= 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
  const over = (fg, bg, a) => fg.map((c, i) => c * a + bg[i] * (1 - a)); // as opacity composites
  for (const [, band, ink, ink2] of sets) {
    const bg = rgb(band);
    assert.ok(
      ratio(over(rgb(ink), bg, GHOST_FLOOR), bg) >= 4.5,
      `outline at the floor on ${band}: ${ratio(over(rgb(ink), bg, GHOST_FLOOR), bg).toFixed(2)}`,
    );
    assert.ok(
      ratio(rgb(ink2), bg) >= 4.5,
      `after words on ${band}: ${ratio(rgb(ink2), bg).toFixed(2)}`,
    );
  }
  const page = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  const fades = page
    .split("}")
    .filter((l) => /\.s-ghost/.test(l) && /opacity: var\(--fade/.test(l));
  assert.equal(fades.length, 1);
  assert.doesNotMatch(fades[0], /rd-after/); // the words after it stay whole
  const stroke = /\.rd-tname\.s-ghost[^{]*\.tn-l\s*\{[^}]*-webkit-text-stroke:\s*([\d.]+)px/.exec(
    page,
  );
  assert.ok(stroke && +stroke[1] >= 1, `the outline's width: ${stroke?.[1]}`);
});

// ---- ⌥← ⌥→ ----

test("the next signal either way: on the air now, in a receiver's window, of any kind, never a ghost or a steady carrier", () => {
  const spans = Object.values(WINDOWS);
  const at = (mhz, dir) => nextSignal(M.marks, mhz, dir, spans)?.id ?? null;
  // up from 92.4 on A: 92.65 (seen), then 92.9; the ghost at 91.8 is passed over going down
  assert.equal(at(92.4, 1), 926);
  assert.equal(at(92.65, 1), 929);
  assert.equal(at(92.4, -1), 913);
  // past the last in A's window: the next window up, the airband (97.5 and 98.3 are in no window)
  assert.equal(at(92.9, 1), 1197);
  assert.equal(at(119.7, 1), 1205);
  // the walkie-talkies are reached from the airband; nothing past them
  assert.equal(at(120.9, 1), 4460);
  assert.equal(at(446.194, 1), null);
  assert.equal(at(91.3, -1), null);
  // the one selected is passed over, even a little off it
  assert.equal(at(92.402, 1), 926);
  // a window the server says holds a mark counts too
  assert.equal(nextSignal([{ ...byId(975), held_by: ["a"] }], 92.4, 1, spans)?.id, 975);
  // a digital find in a window is a signal like any other (selecting it only shows it); a steady
  // narrow carrier is passed over
  assert.equal(nextSignal([{ ...byId(2116), held_by: ["c"] }], 120, 1, spans)?.id, 2116);
  assert.equal(nextSignal([{ ...byId(1209), steady: true }], 120, 1, spans), null);
  // heard as its kind outside every band
  assert.deepEqual(
    [markMode("wide"), markMode("am"), markMode("narrow"), markMode(null)],
    ["wfm", "am", "nfm", "nfm"],
  );
});
