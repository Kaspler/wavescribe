// Finds that feel found: what each sweep or look found, from the marks' news (news.ts), said for a
// few seconds under its receiver's lane and told to a screen reader, the look's own counts, and a
// soft sound (findSound.ts) only while the screen is in front. Made-up places and names only. No
// sound is ever played here: there is no AudioContext in these tests.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  countsWords,
  findName,
  laneNews,
  lookCounts,
  NEWS_HOLD_MS,
  newsAfter,
  newsListOf,
} from "../src/radio/news.ts";
import { parseMarks } from "../src/radio/marks.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const mark = (id, mhz, o = {}) => ({
  id,
  mhz,
  kind: "wide",
  name: null,
  privacy: "broadcast",
  misses: null,
  ...o,
});
const MARKS = [
  mark(1, 97.4),
  mark(2, 98.3, { name: "Valley FM" }),
  mark(3, 99.1, { name: "Hill Country", misses: 1 }),
  mark(4, 446.10625, { kind: "narrow", privacy: "private" }),
  mark(5, 101.7),
];
const byId = (id) => MARKS.find((m) => m.id === id);
const fmt = (f) => (f < 200 ? f.toFixed(1) : f.toFixed(5));
const quiet = (m) => m.privacy === "private";
const entry = (o) => ({
  by: "sweep",
  receiver: "a",
  lo_hz: 96_800_000,
  hi_hz: 99_200_000,
  t: 1000,
  new: [],
  back: [],
  still: [],
  not_seen: [],
  ...o,
});

test("the marks' news is read as the server sends it, oldest first; anything malformed is left out", () => {
  const list = newsListOf([
    {
      by: "look",
      receiver: "b",
      lo_hz: 1,
      hi_hz: 2,
      t: 20,
      new: [7, "x", 8.5],
      back: [],
      still: [1],
      not_seen: null,
    },
    {
      by: "sweep",
      receiver: "a",
      lo_hz: 1,
      hi_hz: 2,
      t: 10,
      new: [],
      back: [2],
      still: [],
      not_seen: [3],
    },
    { receiver: "a", lo_hz: 1, hi_hz: 2 },
    null,
  ]);
  assert.deepEqual(
    list.map((n) => [n.receiver, n.t, n.by]),
    [
      ["a", 10, "sweep"],
      ["b", 20, "look"],
    ],
  );
  assert.deepEqual(list[1].new, [7]);
  assert.deepEqual(list[1].not_seen, []);
  assert.deepEqual(newsListOf(undefined), []);
  assert.deepEqual(
    newsAfter(list, 10).map((n) => n.t),
    [20],
  );
  // the marks' answer carries it, with ghost_looks and the new fields of a mark
  const m = parseMarks({
    marks: [{ id: 1, freq_hz: 97_400_000, state: "here", new: true, appeared: false, misses: 2 }],
    ghost_looks: 4,
    news: [{ receiver: "a", lo_hz: 1, hi_hz: 2, t: 5 }],
  });
  assert.deepEqual(
    [
      m.ghostLooks,
      m.news.length,
      m.newsKnown,
      m.marks[0].new,
      m.marks[0].appeared,
      m.marks[0].misses,
    ],
    [4, 1, true, true, false, 2],
  );
  const old = parseMarks({ marks: [] });
  assert.deepEqual([old.ghostLooks, old.news, old.newsKnown], [3, [], false]);
});

test("one line under the lane, the most telling first: new, back on the air, not seen just now, checked", () => {
  assert.deepEqual(laneNews(entry({ new: [1], back: [2], still: [5] }), byId, fmt, 3, quiet), {
    receiver: "a",
    kind: "new",
    text: "New: a wide signal at 97.4",
    t: 1000,
  });
  assert.equal(
    laneNews(entry({ new: [1, 5] }), byId, fmt, 3, quiet).text,
    "New: a wide signal at 97.4 and 1 more",
  );
  assert.equal(
    laneNews(entry({ back: [2], still: [5] }), byId, fmt, 3, quiet).text,
    "Back on the air: Valley FM",
  );
  assert.equal(
    laneNews(entry({ not_seen: [3] }), byId, fmt, 3, quiet).text,
    "Not seen just now: Hill Country, looking again (1 of 3)",
  );
  assert.equal(
    laneNews(entry({ not_seen: [3] }), (id) => ({ ...byId(id), misses: 2 }), fmt, 3, quiet).text,
    "Not seen just now: Hill Country, looking again (2 of 3)",
  );
  assert.equal(
    laneNews(entry({ still: [1, 2, 5, 3, 4] }), byId, fmt, 3, quiet).text,
    "Checked: 5 still on the air",
  );
  assert.equal(laneNews(entry({}), byId, fmt, 3, quiet), null);
  // walkie-talkies are never named: only counted as still there
  assert.equal(
    laneNews(entry({ new: [4], still: [1] }), byId, fmt, 3, quiet).text,
    "Checked: 2 still on the air",
  );
  assert.equal(findName(byId(1), fmt), "a wide signal at 97.4");
  assert.equal(NEWS_HOLD_MS, 7000);
});

test("a quiet kind not seen just now is neither named nor counted as still on the air", () => {
  const line = laneNews(entry({ not_seen: [4], still: [1] }), byId, fmt, 3, quiet);
  assert.equal(line.kind, "still");
  assert.match(line.text, /\b1 still on the air/);
  assert.doesNotMatch(line.text, /446/);
  assert.equal(laneNews(entry({ not_seen: [4] }), byId, fmt, 3, quiet), null);
  // seen again, or back, it counts as still there, still unnamed
  assert.match(laneNews(entry({ back: [4], still: [1] }), byId, fmt, 3, quiet).text, /\b2 still/);
});

test("the look's line counts what its sweeps found since it started, stretch by stretch", () => {
  const runs = [{ lo_hz: 96_800_000, hi_hz: 99_200_000 }];
  const news = [
    entry({ t: 900, new: [9] }), // before the look
    entry({ t: 1000, new: [1, 5], still: [2], not_seen: [3] }),
    entry({ t: 1010, back: [3], still: [2] }),
    entry({ t: 1020, by: "look", new: [7] }), // not a sweep
    entry({ t: 1030, lo_hz: 400_000_000, hi_hz: 402_400_000, new: [8] }), // another stretch
  ];
  const c = lookCounts(news, 950, runs);
  assert.deepEqual(c, { found: 2, still: 3, notSeen: 1 });
  assert.equal(countsWords(c), "found 2 · still there 3 · not seen 1");
  assert.equal(countsWords({ found: 0, still: 0, notSeen: 0 }), "");
});

test("the screen says each entry once, under its lane and to a screen reader, sounds the most telling one, and lets the line go", () => {
  const screen = src("radio/Screen.tsx"),
    lane = src("radio/Lane.tsx"),
    map = src("radio/Map.tsx");
  // what came before the screen opened isn't news
  assert.match(
    screen,
    /if \(newsSince\.current == null\) return void \(newsSince\.current = last\);/,
  );
  assert.match(
    screen,
    /setNews\(lines\.map\(\(l\) => `Receiver \$\{rxName\(l\.receiver\)\}: \$\{l\.text\}`\)\.join\("\. "\)\);/,
  );
  assert.match(screen, /const top = \(\["new", "back", "gone", "still"\] as const\)\.find/);
  assert.match(screen, /if \(top\) playFind\(top\);/);
  assert.match(screen, /NEWS_HOLD_MS,?\s*\);/);
  // the older per-mark line only for a server without news
  assert.match(screen, /if \(!bands\.length \|\| marked\.data\?\.newsKnown\) return;/);
  // the live region stays
  assert.match(screen, /<p className="sr-only" aria-live="polite">\s*\{news\}\s*<\/p>/);
  assert.match(
    lane,
    /\{p\.news && !t &&\s+\(?\s*<p key=\{p\.news\.n\} className=\{`rd-note rd-said k-\$\{p\.news\.kind\}`\} aria-hidden="true">\s*\{p\.news\.text\}\s*<\/p>\s*\)?\s*\}/,
  );
  // the toggle by the scale
  assert.match(map, /aria-pressed=\{p\.findSound\.on\}\s+onClick=\{p\.findSound\.toggle\}/);
  assert.match(map, /aria-label="Sound for finds"/);
  // the look's counts on its line
  assert.match(
    src("radio/LookAround.tsx"),
    /\{counts &&\s+\(?\s*<>(?:\s+|\s*\{" "\}\s*)· <span className="rd-lh-n">\{counts\}<\/span>\s*<\/>\s*\)?\s*\}/,
  );
  // reduced motion: nothing moves in the Radio screen, the line and the sound stay
  const css = src("radio/radio.css");
  assert.match(
    css,
    /@media \(prefers-reduced-motion: reduce\) \{\s*\.rd \*,\s+\.rd \*::before,\s+\.rd \*::after \{\s+transition: none !important;\s+animation: none !important;\s+\}/,
  );
  assert.match(css, /\.rd-said \{\s+animation: rd-said-in 220ms/);
  assert.match(css, /\.rd-tname\.s-ghost,\s+\.rd-mk\.d-faint \{\s+animation: rd-ghost 600ms/);
});

test("the find sound: on unless muted here, only in front, never without a way to play; the valve note's shape, quieter than an alert", async () => {
  const S = await import("../src/radio/findSound.ts");
  // no window, no storage, no AudioContext here: nothing plays, nothing throws
  assert.equal(S.findSoundOn(), true);
  assert.equal(S.inFront(), false);
  assert.equal(S.playFind("new"), false);
  for (const k of ["new", "back", "gone", "still"]) assert.ok(S.FIND_NOTES[k].gain <= 0.07, k);
  assert.deepEqual(
    S.FIND_NOTES.new.notes.map(([f]) => f),
    [587.33, 880],
  );
  const code = src("radio/findSound.ts");
  assert.match(
    code,
    /if \(!findSoundOn\(\) \|\| !inFront\(\) \|\| typeof AudioContext === "undefined"\) return false;/,
  );
  assert.match(code, /document\.visibilityState === "visible" && document\.hasFocus\(\)/);
  assert.match(code, /lp\.frequency\.value = 2300;/);
  assert.match(code, /env\.gain\.setTargetAtTime\(0, s \+ ATTACK_S, DECAY_S\);/);
});
