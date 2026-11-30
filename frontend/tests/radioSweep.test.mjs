// A look around in motion on the Radio screen (radio/sweep.ts): each receiver the look holds is
// drawn on the stretch it sweeps, its lane names that stretch, shows its spectrum once swept and its
// finds as they come; a finished stretch stays a moment, said to be done. Only shown: nothing here
// sends anything or moves a receiver.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { DWELL_MS, NEW_MS, findsIn, laneSweeps, namingStrip, spectrumPath, sweepNote, sweepWords } = await import("../src/radio/sweep.ts");
const { lookOf } = await import("../src/radio/look.ts");
const { rulesWith } = await import("./kindTable.mjs");
// the server's table by default: walkie-talkies quiet until listening to them is confirmed
const RULES = rulesWith();

const fmt = (mhz) => String(+mhz.toFixed(3));
const range = (lo, hi) => `${fmt(lo)}–${fmt(hi)}`;
const spec = (a, b, n = 200) => ({ start_mhz: a, stop_mhz: b, db: Array.from({ length: n }, (_, i) => (i === 50 ? -10 : -40)) });
const find = (mhz, privacy = "broadcast", extra = {}) => ({ freq_hz: Math.round(mhz * 1e6), mhz, snr_db: 20, band: "fm", label: "FM broadcast", mode: "wfm", privacy, spur: false, ...extra });

// a made-up look: B on a 70 cm stretch and C on another, the FM and 2 m stretches waiting
const start = () => lookOf({
  phase: "looking", runs_total: 4, runs_done: 0,
  runs: [
    { lo_mhz: 87.5, hi_mhz: 108, state: "waiting", receiver: null, bands: ["fm"] },
    { lo_mhz: 144, hi_mhz: 146, state: "waiting", receiver: null, bands: ["2m"] },
    { lo_mhz: 430, hi_mhz: 433, state: "sweeping", receiver: "c", bands: ["70cm"] },
    { lo_mhz: 434, hi_mhz: 440, state: "sweeping", receiver: "b", bands: ["70cm"] },
  ],
  receivers: [
    { id: "b", lo_mhz: 434, hi_mhz: 440, state: "sweeping", receiver: "b", phase: "sweep", bands: [] },
    { id: "c", lo_mhz: 430, hi_mhz: 433, state: "sweeping", receiver: "c", phase: "sweep", bands: [] },
  ],
  spectra: [null, null, null, null], signals: [],
});
// a moment later: B has finished its stretch and names the stations of FM; C is on 2 m
const later = () => {
  const l = start();
  l.runs[3] = { ...l.runs[3], state: "done" };
  l.runs[2] = { ...l.runs[2], state: "done" };
  l.runs[0] = { ...l.runs[0], state: "naming", receiver: "b" };
  l.runs[1] = { ...l.runs[1], state: "sweeping", receiver: "c" };
  l.receivers = [{ ...l.receivers[0], lo_mhz: 87.5, hi_mhz: 108, phase: "rds" }, { ...l.receivers[1], lo_mhz: 144, hi_mhz: 146 }];
  l.spectra = [null, null, spec(430, 433), spec(434, 440)];
  l.signals = [find(92.4), find(97.5), find(145.5, "amateur"), find(98.0, "broadcast", { spur: true }), find(100.0, "digital"), find(101.5, "private")];
  return l;
};

test("each receiver the look holds is drawn on the stretch it sweeps, named n of all", () => {
  const { sweeps, last } = laneSweeps(start(), {}, {}, new Map(), 1000, fmt);
  assert.deepEqual(Object.keys(sweeps).sort(), ["b", "c"]);
  assert.deepEqual([sweeps.b.lo, sweeps.b.hi, sweeps.b.phase], [434, 440, "sweep"]);
  assert.deepEqual([sweeps.c.n, sweeps.b.n, sweeps.b.of], [1, 2, 4]);
  assert.deepEqual(last, { b: { run: 3, n: 2 }, c: { run: 2, n: 1 } });
  assert.equal(sweepWords(sweeps.b, range), "sweeping 434–440 MHz · 2 of 4");
});

test("a stretch it has just finished stays in its lane a moment, with its spectrum, said to be done", () => {
  const a = laneSweeps(start(), {}, {}, new Map(), 1000, fmt);
  const b = laneSweeps(later(), a.last, a.held, new Map(), 3000, fmt);
  assert.equal(b.sweeps.b.phase, "done");
  assert.deepEqual([b.sweeps.b.lo, b.sweeps.b.hi], [434, 440]);
  assert.ok(b.sweeps.b.spectrum, "its spectrum, now that it is swept");
  assert.equal(sweepWords(b.sweeps.b, range), "swept 434–440 MHz · 2 of 4 · done", "the place it had while it swept");
  assert.equal(b.held.b.until, 3000 + DWELL_MS);
  // after the moment, the lane follows the receiver to the stretch it is on now
  const c = laneSweeps(later(), b.last, b.held, new Map(), 3000 + DWELL_MS + 1, fmt);
  assert.deepEqual([c.sweeps.b.lo, c.sweeps.b.hi, c.sweeps.b.phase], [87.5, 108, "rds"]);
  assert.match(sweepWords(c.sweeps.b, range), /^naming the stations in 87\.5–108 MHz · \d of 4$/);
  assert.equal(c.sweeps.b.spectrum, null);
});

test("the finds: New while fresh, a quiet kind (walkie-talkies before the tick) only seen, digital ones like any, never spurs", () => {
  const l = later(), now = 100_000;
  const seen = new Map([[92_400_000, now - 5000], [97_500_000, 0], [101_500_000, now - 1000]]);
  const fs = findsIn(l, 87.5, 108, seen, now, fmt, RULES);
  assert.deepEqual(fs.map((f) => [f.label, f.isNew, f.seenOnly]), [["92.4", true, false], ["101.5", false, true], ["100", false, false], ["97.5", false, false]]);
  assert.ok(!fs.some((f) => f.mhz === 98), "no spur");
  // listening to walkie-talkies confirmed: theirs are found, New while fresh
  assert.deepEqual(findsIn(l, 87.5, 108, seen, now, fmt, rulesWith(["private"])).find((f) => f.mhz === 101.5), { key: "f-101500000", mhz: 101.5, label: "101.5", isNew: true, seenOnly: false });
  const old = findsIn(l, 87.5, 108, new Map([[92_400_000, now - NEW_MS - 1]]), now, fmt);
  assert.equal(old.find((f) => f.mhz === 92.4).isNew, false);
  // a name sent over the air names it
  l.signals[0] = { ...l.signals[0], rds: { ps: "VALLEY" } };
  assert.equal(findsIn(l, 87.5, 108, seen, now, fmt, RULES)[0].label, "VALLEY");
});

test("when the look ends, the lanes are the receivers' own again (after a finished stretch's moment)", () => {
  const a = laneSweeps(later(), {}, {}, new Map(), 0, fmt);
  const done = later();
  done.phase = "done";
  done.receivers = [];
  const b = laneSweeps(done, a.last, a.held, new Map(), 10, fmt);
  // the 2 m stretch C was on is not done in this made-up look: nothing is kept for it
  assert.equal(b.sweeps.c, undefined);
  const c = laneSweeps(done, b.last, b.held, new Map(), 10 + DWELL_MS + 1, fmt);
  assert.deepEqual(c.sweeps, {});
  assert.deepEqual(laneSweeps(null, {}, {}, new Map(), 0, fmt).sweeps, {});
});

test("one calm line: no waterfall while it sweeps, the part it listens to while it names", () => {
  assert.equal(sweepNote({ spectrum: null, phase: "sweep" }), "No waterfall while this receiver sweeps. This stretch's picture shows here once it is swept.");
  assert.equal(sweepNote({ spectrum: spec(1, 2), phase: "sweep" }), "The strongest each frequency reached while it was swept. No waterfall while this receiver sweeps.");
  assert.equal(sweepNote({ spectrum: spec(1, 2), phase: "done" }), "The strongest each frequency reached while it was swept.");
  // naming: once the part it listens to is drawn, the line says what the picture is
  assert.equal(sweepNote({ spectrum: null, phase: "rds" }, true), "The picture is the part it listens to now, for the name each station sends.");
  assert.equal(sweepNote({ spectrum: spec(1, 2), phase: "rds" }, true), "The strongest each frequency reached while it was swept. The picture is the part it listens to now, for the name each station sends.");
  assert.match(sweepNote({ spectrum: null, phase: "rds" }), /shows here as it goes\.$/);
  for (const ph of ["sweep", "done"]) assert.equal(sweepNote({ spectrum: null, phase: ph }, true), sweepNote({ spectrum: null, phase: ph }), "a picture only while it names");
  for (const ph of ["sweep", "rds", "done"]) assert.doesNotMatch(sweepNote({ spectrum: ph === "done" ? spec(1, 2) : null, phase: ph }), /lets the receiver go|the look has/);
  assert.match(sweepNote({ spectrum: null, phase: "rds" }), /name it sends/);
  assert.match(sweepNote({ spectrum: spec(1, 2), phase: "done" }), /strongest/);
  for (const ph of ["sweep", "rds", "done"]) assert.doesNotMatch(sweepNote({ spectrum: null, phase: ph }), /encrypt|error|fail/i);
});

test("a spectrum is drawn down the lane, highest frequency at the top, strongest reaching left", () => {
  const p = spectrumPath(spec(100, 110, 1000), 100, 110, 400, 200);
  const pts = p.line.slice(1).split(" L").map((s) => s.split(" ").map(Number));
  assert.ok(pts.length <= 200, "at most one point a pixel row");
  assert.ok(pts.every(([x]) => x >= 0 && x <= 400));
  // the peak (index 50 of 1000: near 100.5 MHz, near the bottom) reaches farthest from the scale
  const far = pts.reduce((a, b) => (b[0] < a[0] ? b : a));
  assert.ok(far[1] > 180, `peak drawn at y ${far[1]}`);
  assert.ok(far[0] < 400 * 0.2);
  assert.match(p.fill, / Z$/);
  assert.equal(spectrumPath({ start_mhz: 1, stop_mhz: 2, db: [1] }, 1, 2, 100, 100), null);
  // a stretch of noise alone, a dB or two, stays near the scale
  const noise = { start_mhz: 430, stop_mhz: 433, db: Array.from({ length: 600 }, (_, i) => -40 + ((i * 7919) % 17) / 10) };
  const q = spectrumPath(noise, 430, 433, 400, 200).line.slice(1).split(" L").map((s) => Number(s.split(" ")[0]));
  assert.ok(Math.min(...q) > 400 * 0.85, `noise reaches x ${Math.min(...q)}`);
});

test("the screen hands the look's lanes to the dial, and the dial glides them unless motion is reduced", () => {
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  const map = readFileSync(new URL("../src/radio/Map.tsx", import.meta.url), "utf8");
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  assert.match(screen, /const sweeps = useSweeps\(look, fmtMhz, policies\)/);
  assert.match(screen, /sweeps=\{sweeps\}/);
  assert.match(map, /prefers-reduced-motion: reduce/);
  assert.match(map, /sweep=\{p\.sweeps\?\.\[rx\.id\] \?\? null\}/);
  assert.match(css, /\.rd-lane\.no-pic \.rd-wf canvas, \.rd-lane\.no-pic \.rd-lvl canvas \{ visibility: hidden; \}/);
  // sweep.ts only reads the look: it sends nothing
  const sweep = readFileSync(new URL("../src/radio/sweep.ts", import.meta.url), "utf8");
  assert.doesNotMatch(sweep, /fetch\(|manage\(|post\(|moveReceiver/);
});

test("naming the FM stations it found: the part it listens to, in its place in the stretch", () => {
  // a 20 MHz stretch in a 200 px lane; the part, 2.4 MHz around a made-up 99 MHz
  const at = namingStrip({ phase: "rds" }, [97.8, 100.2], 88, 108, 200);
  assert.deepEqual([at.top.toFixed(6), at.h.toFixed(6)], ["78.000000", "24.000000"]);
  // none while it sweeps, once the stretch is done, or with nothing to place
  assert.equal(namingStrip({ phase: "sweep" }, [97.8, 100.2], 88, 108, 200), null);
  assert.equal(namingStrip({ phase: "done" }, [97.8, 100.2], 88, 108, 200), null);
  assert.equal(namingStrip(null, [97.8, 100.2], 88, 108, 200), null);
  assert.equal(namingStrip({ phase: "rds" }, null, 88, 108, 200), null);
  const lane = readFileSync(new URL("../src/radio/Lane.tsx", import.meta.url), "utf8");
  // the rows say they are a look's naming; the lane draws them squeezed into their place
  assert.match(lane, /const nm = namingStrip\(sw, nameAt, lo, hi, p\.h\), noPic = sw \? !nm : !!nameAt;/);
  assert.match(lane, /transform: `translateY\(\$\{nm\.top\.toFixed\(1\)\}px\) scaleY\(/);
  assert.equal((lane.match(/style=\{picStyle\}/g) || []).length, 2, "the waterfall and its level line alike");
  assert.match(lane, /\{nm && !t && <span className="rd-naming" aria-hidden="true" style=\{\{ top: nm\.top, height: nm\.h \}\} \/>\}/);
  assert.match(lane, /sweepNote\(sw, !!nm\)/);
  // its own class: the names in lists keep theirs
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  assert.match(css, /^\.rd-naming \{ position: absolute;/m);
  assert.doesNotMatch(css, /^\.rd-nm \{[^}]*position/m);
  // naming over, its picture goes; and a look's naming is no move of the receiver's own
  assert.match(lane, /if \(looking === "naming" \|\| !rows\.current\.latest\?\.naming\) return;\s*rows\.current\.clear\(\);/);
  assert.match(lane, /if \(!last\.naming\) cb\.current\.onRows\(cb\.current\.id, centre\);/);
  // it only shows: nothing sent from here
  assert.doesNotMatch(lane, /manage\(|fetch\(|moveReceiver/);
});
