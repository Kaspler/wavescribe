// The Radio screen's geometry: the log ruler, the receivers' windows on it, the lanes beside
// them, a lane's own scale, and the time axis of a waterfall.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { elements, page, render, text } from "./render.mjs";
import {
  CAP_PX,
  DESK,
  HI,
  LABEL_PX,
  LANE_GAP,
  LANE_MIN,
  LO,
  funnelPath,
  laneHeight,
  laneLayout,
  laneMhz,
  laneTicks,
  laneY,
  layout1D,
  makeRuler,
  placeLabels,
  rulerEnds,
  timeLabels,
  timeMap,
  underShortwave,
  unnamed,
  viewOver,
  windowBox,
} from "../src/radio/scale.ts";

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} is not ${b}`);

test("the ruler runs from the tuner's top at the top to its bottom at the bottom, on a log scale", () => {
  const r = makeRuler(800);
  near(r.y(HI), DESK.pad);
  near(r.y(LO), 800 - DESK.pb);
  // equal ratios are equal distances
  near(r.y(100) - r.y(200), r.y(200) - r.y(400));
  // higher is further up
  assert.ok(r.y(446) < r.y(92));
  // and back again
  for (const f of [24, 30, 92.4, 446.1, 1090, 1766]) near(r.mhz(r.y(f)), f, 1e-9 * f);
});

test("past the tuner's ends the ruler stops at them", () => {
  const r = makeRuler(800);
  near(r.y(5), r.y(LO));
  near(r.y(3000), r.y(HI));
  near(r.mhz(-50), HI);
  near(r.mhz(900), LO);
});

test("a window is drawn true to size, but never thinner than 3 px, around the same middle", () => {
  const r = makeRuler(800);
  const fm = windowBox([90.8, 93.2], r);
  near(fm.height, Math.max(3, r.y(90.8) - r.y(93.2)));
  near(fm.mid, (r.y(90.8) + r.y(93.2)) / 2);
  const narrow = windowBox([1089.0, 1090.0], r);
  assert.equal(narrow.height, 3);
  near(narrow.mid, (r.y(1089) + r.y(1090)) / 2);
  near(narrow.top, narrow.mid - 1.5);
});

test("items laid out on one axis keep their ideal places when they don't touch", () => {
  const tops = layout1D(
    [
      { ideal: 100, h: 40 },
      { ideal: 300, h: 40 },
    ],
    10,
    0,
    1000,
  );
  assert.deepEqual(tops, [80, 280]);
});

test("items that would overlap are pushed apart around their ideals, in order, with the gap between", () => {
  const items = [
    { ideal: 210, h: 100 },
    { ideal: 200, h: 100 },
  ];
  const tops = layout1D(items, 16, 0, 1000);
  // the one with the lower ideal goes first
  assert.ok(tops[1] < tops[0]);
  near(tops[0] - tops[1], 116);
  // the cluster is centred on the two ideals
  near((tops[1] + 50 + tops[0] + 50) / 2, 205);
});

test("a cluster stays between the ends it is given", () => {
  const tops = layout1D(
    [
      { ideal: 0, h: 100 },
      { ideal: 10, h: 100 },
    ],
    10,
    30,
    500,
  );
  assert.equal(tops[0], 30);
  assert.equal(tops[1], 140);
  const low = layout1D([{ ideal: 990, h: 100 }], 10, 30, 500);
  assert.equal(low[0], 400);
});

test("lanes never overlap, whatever the windows", () => {
  for (const spans of [
    [
      [90.8, 93.2],
      [91.0, 93.4],
      [92.0, 94.4],
    ],
    [
      [444.9, 447.3],
      [119.1, 121.5],
      [90.8, 93.2],
    ],
    [
      [24, 26.4],
      [1763.6, 1766],
      [400, 402.4],
      [401, 403.4],
    ],
  ]) {
    const r = makeRuler(820),
      lanes = laneLayout(
        spans.map((s, i) => ({ id: "abcd"[i], span: s })),
        820,
        r,
      );
    const sorted = [...lanes].sort((a, b) => a.top - b.top);
    for (let i = 1; i < sorted.length; i++)
      assert.ok(
        sorted[i].top >= sorted[i - 1].top + sorted[i - 1].h + LANE_GAP - 1e-6,
        JSON.stringify(spans),
      );
    for (const l of lanes) {
      assert.ok(l.top >= DESK.pad - 1e-6);
      assert.ok(l.top + l.h <= 820 - DESK.pb + 1e-6);
    }
  }
});

test("lanes keep the receivers' order on the ruler: the highest window's lane is the top one", () => {
  const r = makeRuler(900);
  const lanes = laneLayout(
    [
      { id: "a", span: [90.8, 93.2] },
      { id: "b", span: [444.9, 447.3] },
      { id: "c", span: [119.1, 121.5] },
    ],
    900,
    r,
  );
  const order = [...lanes].sort((x, y) => x.top - y.top).map((l) => l.id);
  assert.deepEqual(order, ["b", "c", "a"]);
});

test("more lanes are shorter, but never under the least a lane can be", () => {
  const h1 = laneHeight(1, 900),
    h2 = laneHeight(2, 900),
    h3 = laneHeight(3, 900);
  assert.ok(h1 > h2 && h2 > h3);
  assert.ok(h1 <= 440);
  assert.equal(laneHeight(4, 300), LANE_MIN);
  assert.equal(laneHeight(0, 900), 0);
});

test("a funnel's path joins the lane's edge to the window's two ends", () => {
  const d = funnelPath(0, 100, 10, 210, 95, 105);
  assert.match(d, /^M0 10 C/);
  assert.ok(d.includes(" 100 95 L100 105 "));
  assert.match(d, / 0 210 Z$/);
});

test("inside a lane, the highest frequency is at the top and back again", () => {
  near(laneY(93.2, 90.8, 93.2, 240), 0);
  near(laneY(90.8, 90.8, 93.2, 240), 240);
  near(laneY(92, 90.8, 93.2, 240), 120);
  near(laneMhz(60, 90.8, 93.2, 240), 92.6);
});

test("a lane's own scale picks a round step that leaves room between the numbers", () => {
  const t = laneTicks(90.8, 93.2, 240);
  // 2.4 MHz over 240 px: 0.5 MHz steps leave 50 px, 0.25 would leave 25
  assert.deepEqual(
    t.map((x) => x.label),
    ["91.0", "91.5", "92.0", "92.5", "93.0"],
  );
  for (let i = 1; i < t.length; i++) assert.ok(Math.abs(t[i].y - t[i - 1].y) >= 34);
  for (const x of t) assert.ok(x.y >= 8 && x.y <= 232);
});

test("a narrow window gets a finer step and more decimals", () => {
  const t = laneTicks(446.0, 446.2, 200);
  assert.ok(t.length >= 3);
  assert.ok(
    t.every((x) => /^446\.\d{2}$/.test(x.label)),
    t.map((x) => x.label).join(" "),
  );
});

test("an empty or upside-down window has no scale", () => {
  assert.deepEqual(laneTicks(92, 92, 200), []);
  assert.deepEqual(laneTicks(93, 92, 200), []);
  assert.deepEqual(laneTicks(91, 92, 0), []);
});

test("time runs left from now: the recent part at a steady pace, older time squeezed to ten minutes", () => {
  const tm = timeMap(480);
  assert.equal(tm.old, 240);
  near(tm.x(0), 480);
  near(tm.x(10), 400);
  near(tm.x(30), 240);
  near(tm.x(600), 0);
  // older is further left, all the way
  let last = Infinity;
  for (const a of [0, 1, 5, 29, 31, 60, 120, 300, 599]) {
    const x = tm.x(a);
    assert.ok(x < last, `${a} s`);
    last = x;
  }
  for (const a of [0, 3, 30, 45, 200, 600]) near(tm.age(tm.x(a)), a, 1e-6 * Math.max(1, a));
});

test("a narrow lane keeps at least 40 px of steady time, a wide one at most 240", () => {
  assert.equal(timeMap(60).old, 20);
  assert.equal(timeMap(1200).old, 960);
});

test("the time labels keep both ends and drop those that would crowd", () => {
  const wide = timeLabels(480).map((l) => l.label);
  assert.equal(wide[0], "now");
  assert.equal(wide[wide.length - 1], "10 min");
  assert.ok(wide.includes("10 s") && wide.includes("1 min"));
  const narrow = timeLabels(120).map((l) => l.label);
  assert.deepEqual(narrow, ["now", "10 min"]);
  const xs = timeLabels(480).map((l) => l.x);
  for (let i = 1; i < xs.length; i++) assert.ok(xs[i] < xs[i - 1]);
});

test("the ruler's ends are the lowest and highest any receiver reaches, gaps and all", () => {
  assert.deepEqual(rulerEnds([[[24, 1766]], [[24, 1766]]]), [24, 1766]);
  assert.deepEqual(
    rulerEnds([
      [
        [24, 1100],
        [1250, 1766],
      ],
      [[50, 900]],
    ]),
    [24, 1766],
  );
  assert.deepEqual(rulerEnds([[[60, 1000]]]), [60, 1000]);
  assert.deepEqual(rulerEnds([]), [LO, HI]);
  const r = makeRuler(800, DESK, [60, 1000]);
  near(r.y(1000), DESK.pad);
  near(r.y(60), 800 - DESK.pb);
  near(r.y(24), r.y(60));
});

test("a lane writes a name over its line, or under it where over would reach up into the caption", () => {
  assert.deepEqual(placeLabels([120], 220), [{ i: 0, top: 120 - 2 - LABEL_PX, below: false }]);
  // just under the caption: over its line would reach into it, so under
  assert.deepEqual(placeLabels([40], 220), [{ i: 0, top: 42, below: true }]);
  // up beside the caption: under it, never in its line, however narrow the lane
  assert.deepEqual(placeLabels([10], 220), [{ i: 0, top: CAP_PX, below: true }]);
  assert.deepEqual(placeLabels([0], 220), [{ i: 0, top: CAP_PX, below: true }]);
  for (let y = 0; y < 220; y += 3)
    for (const o of placeLabels([y], 220))
      assert.ok(o.top >= CAP_PX, `a name at ${y} reaches into the caption`);
});

test("a lane leaves out a name that would crowd one placed before it, or run past its foot", () => {
  // the first given matters most: it keeps its place, the next one too near is left out
  assert.deepEqual(
    placeLabels([120, 128, 160], 220).map((o) => o.i),
    [0, 2],
  );
  // two up at the top both want the caption's foot: only the first
  assert.deepEqual(
    placeLabels([5, 12], 220).map((o) => o.i),
    [0],
  );
  // outside the lane, or with no room under its line at the foot
  assert.deepEqual(placeLabels([-3, 230, 218, NaN], 220), []);
  assert.deepEqual(placeLabels([20], 40), []);
});

// Zooming the scale: the view only, never a receiver.
import {
  clampView,
  inView,
  panView,
  rulerTicks,
  viewShowing,
  viewSpan,
  viewWords,
  zoomView,
  ZOOMS,
} from "../src/radio/scale.ts";

const ENDS = [LO, HI];
const ratio = ([a, b]) => Math.log(b / a);

test("each step of the zoom comes twice as close, up to 16 times, and keeps the frequency it zooms around where it is", () => {
  assert.deepEqual([...ZOOMS], [1, 2, 4, 8, 16]);
  let v = null;
  const r0 = makeRuler(800, DESK, ENDS);
  const y0 = r0.y(100);
  for (const z of [2, 4, 8, 16]) {
    const next = zoomView(ENDS, v, 1, 100);
    assert.equal(next.limit, null);
    v = next.view;
    assert.equal(v.z, z);
    near(ratio(viewSpan(ENDS, v)), ratio(ENDS) / z, 1e-9);
    // 100 MHz stays at the same height on the screen while there is room around it
    near(makeRuler(800, DESK, ENDS, viewSpan(ENDS, v)).y(100), y0, 1e-6);
  }
  const more = zoomView(ENDS, v, 1, 100);
  assert.equal(more.limit, "closest");
  assert.equal(more.view.z, 16);
  let out = { view: v };
  for (let i = 0; i < 4; i++) out = zoomView(ENDS, out.view, -1, 100);
  assert.equal(out.view, null);
  assert.equal(zoomView(ENDS, null, -1, 100).limit, "whole");
});

test("a view never runs past the scale's ends, however far it is scrolled", () => {
  const v = panView(ENDS, zoomView(ENDS, null, 1, 30).view, -100);
  near(viewSpan(ENDS, v)[0], LO, 1e-6);
  const up = panView(ENDS, v, 100);
  near(viewSpan(ENDS, up)[1], HI, 1e-6);
  const down = panView(ENDS, up, -100);
  near(viewSpan(ENDS, down)[0], LO, 1e-6);
  assert.equal(panView(ENDS, null, 1), null, "the whole scale doesn't scroll");
  assert.equal(clampView(ENDS, { z: 1, c: 5 }), null);
});

test("scrolled to either end, the ruler still draws the view zoomed in", () => {
  // the ends a shortwave receiver gives, where rounding once put the view a hair past them and the
  // ruler drew the whole scale while the view stayed zoomed: the wheel looked dead there
  for (const ends of [[0.5, 1766], [0.5, 2200], [24, 1766], ENDS])
    for (const z of ZOOMS.slice(1))
      for (const dl of [-100, 100]) {
        const v = panView(ends, { z, c: Math.log(100) }, dl),
          [a, b] = viewSpan(ends, v);
        assert.ok(a >= ends[0] && b <= ends[1], `${ends} ×${z} ${dl}: ${a}–${b}`);
        assert.deepEqual(makeRuler(800, DESK, ends, [a, b]).view, [a, b]);
        // and the wheel moves it back from there
        assert.notDeepEqual(viewSpan(ends, panView(ends, v, -dl / 10)), [a, b]);
      }
});

test("zoomed in, the ruler places the part in view over the whole run, and what lies outside past its ends", () => {
  const v = { z: 4, c: Math.log(100) };
  const [a, b] = viewSpan(ENDS, v);
  const r = makeRuler(800, DESK, ENDS, [a, b]);
  near(r.y(b), DESK.pad);
  near(r.y(a), 800 - DESK.pb);
  assert.ok(r.y(1000) < DESK.pad, "higher than the view is above it");
  assert.ok(r.y(30) > 800 - DESK.pb, "lower is below it");
  for (const f of [a, 100, b]) near(r.mhz(r.y(f)), f, 1e-9 * f);
  assert.deepEqual(r.view, [a, b]);
  assert.deepEqual(makeRuler(800).view, [LO, HI]);
});

test("choosing something outside the view brings it in, the zoom kept; the whole scale shows anything", () => {
  const v = zoomView(ENDS, null, 1, 100).view;
  const w = zoomView(ENDS, v, 1, 100).view;
  const shown = viewShowing(ENDS, w, 430, 440);
  assert.equal(shown.z, w.z);
  const [lo, hi] = viewSpan(ENDS, shown);
  assert.ok(lo <= 430 && hi >= 440);
  assert.deepEqual(viewShowing(ENDS, w, 95, 105), w, "already in view: it stays");
  assert.equal(viewShowing(ENDS, null, 430, 440), null);
});

test("zoomed in, the ticks come finer and stay apart, numbered round and never crowded", () => {
  for (const z of [2, 4, 8, 16])
    for (const at of [30, 100, 160, 446, 1200]) {
      let v = null;
      while ((v?.z ?? 1) < z) v = zoomView(ENDS, v, 1, at).view;
      const r = makeRuler(800, DESK, ENDS, viewSpan(ENDS, v));
      const ts = rulerTicks(r, ENDS);
      const [lo, hi] = r.view;
      assert.ok(ts.length >= 4, `${z}× at ${at}: ${ts.length} ticks`);
      assert.ok(ts.every((t) => t.mhz >= lo - 1e-6 && t.mhz <= hi + 1e-6));
      const ys = ts.map((t) => t.y);
      for (let i = 1; i < ys.length; i++)
        assert.ok(ys[i] - ys[i - 1] >= 6.9, `${z}× at ${at}: ticks ${ys[i] - ys[i - 1]} px apart`);
      const named = ts.filter((t) => t.label);
      assert.ok(named.length >= 2, `${z}× at ${at}: ${named.length} numbers`);
      for (let i = 1; i < named.length; i++) assert.ok(named[i].y - named[i - 1].y >= 22);
      for (const t of named) assert.equal(Number(t.label), t.mhz);
    }
  // the whole scale keeps its usual ticks
  const whole = rulerTicks(makeRuler(800), ENDS);
  assert.ok(whole.some((t) => t.label === "100") && whole.some((t) => t.label === "1000"));
  assert.ok(!whole.some((t) => t.mhz < LO), "nothing below 24 where no receiver reaches it");
  // reaching medium wave and shortwave, 1, 3 and 10 are numbered too, as My setup's column has
  // them: the two agree on every number they share
  const hf = [0.5, HI];
  const low = rulerTicks(makeRuler(800, undefined, hf), hf);
  for (const n of [1, 3, 10])
    assert.ok(
      low.some((t) => t.mhz === n && t.label === String(n)),
      `${n} MHz is numbered`,
    );
  const column = /const TICKS = \[([^\]]+)\]/
    .exec(readFileSync(new URL("../src/radio/setup/Column.tsx", import.meta.url), "utf8"))[1]
    .split(",")
    .map(Number);
  assert.deepEqual(
    low.filter((t) => t.label).map((t) => t.mhz),
    column.filter((n) => n >= hf[0] && n <= hf[1]),
  );
});

test("a receiver's window outside the view comes to a point at the edge it lies past", () => {
  assert.deepEqual(inView({ top: -80, height: 20, mid: -70 }, 30, 754), {
    top: 30,
    height: 0,
    mid: 30,
    off: "up",
  });
  assert.deepEqual(inView({ top: 900, height: 20, mid: 910 }, 30, 754), {
    top: 754,
    height: 0,
    mid: 754,
    off: "down",
  });
  assert.deepEqual(inView({ top: 20, height: 40, mid: 40 }, 30, 754), {
    top: 30,
    height: 30,
    mid: 45,
    off: null,
  });
});

test("the view says what it shows, for a screen reader", () => {
  assert.equal(viewWords(ENDS, null), "The whole scale, 24 to 1766 MHz");
  const v = zoomView(ENDS, zoomView(ENDS, null, 1, 100).view, 1, 100).view;
  assert.match(viewWords(ENDS, v), /^4 times closer: \d+ to \d+ MHz$/);
});

test("below 30 MHz the whole scale names medium wave, and shortwave as one, which comes closer to its metre bands; the rest of HF is named closer in, dim and unnamed here", () => {
  // shortwave's bands, 2.3 to 26.1 MHz, on a scale from 0.5 to 1766 MHz: the closest view that
  // shows them all, with room to spare
  const ends = [0.5, 1766];
  const v = viewOver(ends, 2.3, 26.1);
  assert.equal(v.z, 2);
  const [lo, hi] = viewSpan(ends, v);
  assert.ok(lo < 2.3 && hi > 26.1, `${lo} to ${hi}`);
  // a stretch wider than any closer view: the whole scale
  assert.equal(viewOver(ends, 1, 1000), null);
  // the whole scale: neither a metre band nor an amateurs' band named; 2 times closer: the metre
  // band; 4 times and closer: both; one chosen (from Go to, a find) named on the whole scale;
  // medium wave named at every zoom
  for (const [z, sw, ham] of [
    [1, true, true],
    [2, false, true],
    [4, false, false],
    [8, false, false],
  ]) {
    assert.equal(unnamed("sw-49m", z, null), sw, `49 m at ${z}`);
    assert.equal(unnamed("20m", z, null), ham, `20 m at ${z}`);
    assert.equal(unnamed("mw", z, null), false, `medium wave at ${z}`);
  }
  assert.equal(unnamed("20m", 1, "20m"), false);
  assert.equal(unnamed("sw-49m", 1, "sw-49m"), false);
  // gathered under Shortwave on the whole scale only
  assert.equal(underShortwave("sw-49m", 1), true);
  assert.equal(underShortwave("sw-49m", 2), false);
  assert.equal(underShortwave("20m", 1), false);
  const map = readFileSync(new URL("../src/radio/Map.tsx", import.meta.url), "utf8");
  assert.match(
    map,
    /onClick=\{\(\) => setTold\(viewOver\(ENDS, L\.b\.start_mhz, L\.b\.stop_mhz\)\)\}/,
  );
  assert.match(map, /<span className="nt">Shortwave<\/span>/);
});

test("a look's stretch, tens of MHz in a lane while it sweeps, gets numbers far enough apart", () => {
  const t = laneTicks(87.4, 108.1, 180);
  assert.ok(t.length >= 3);
  for (let i = 1; i < t.length; i++)
    assert.ok(Math.abs(t[i].y - t[i - 1].y) >= 34, `${t[i - 1].label} and ${t[i].label}`);
  assert.ok(
    t.every((x) => /^\d+(\.5)?$/.test(x.label)),
    t.map((x) => x.label).join(" "),
  );
});

test("every band is drawn as one that can be heard, digital radio too: none outlined as unheard", async () => {
  const { rulesWith } = await import("./kindTable.mjs");
  const { Dial } = await page("radio/Map.tsx");
  const { S } = await page("lib/live.ts");
  const was = S.kindRules;
  S.kindRules = rulesWith();
  const band = (id, privacy, start_mhz, stop_mhz) => ({
    id,
    label: id,
    name: id,
    start_mhz,
    stop_mhz,
    mode: "wfm",
    privacy,
    tunable: true,
    group: "broadcast",
  });
  const noop = () => {};
  const drawn = render(Dial, {
    bands: [band("Digital", "digital", 174, 240), band("FM", "broadcast", 87.5, 108)],
    receivers: [],
    colours: {},
    centres: {},
    phases: {},
    jobs: {},
    counts: {},
    kept: {},
    names: () => [],
    marks: [],
    looks: {},
    looking: {},
    onForget: noop,
    sel: null,
    onSel: noop,
    tip: () => "",
    onHear: noop,
    onTravel: noop,
    onCancel: noop,
    onRows: noop,
    quiet: () => null,
    hearsNothing: new Set(),
  });
  S.kindRules = was;
  const labels = elements(drawn, "div").filter((d) => /\brd-blab\b/.test(d.class ?? ""));
  assert.equal(labels.length, 2);
  const classes = [...drawn.matchAll(/class="([^"]*)"/g)].map(([, c]) => c.split(" "));
  assert.deepEqual(
    classes.filter((c) => c.includes("unheard")),
    [],
  );
});

test("a close-up opens on the receiver whose window holds the band, or the station", async () => {
  const { closeupFor, chipsIn } = await import("../src/radio/closeup.ts");
  const band = (id, start_mhz, stop_mhz) => ({ id, start_mhz, stop_mhz, tunable: true });
  const B49 = band("sw-49m", 5.9, 6.2),
    B41 = band("sw-41m", 7.2, 7.45),
    FM = band("fm", 87.5, 108),
    PMR = band("pmr446", 446.0, 446.2);
  const bands = [B49, B41, FM, PMR];
  const rx = (id, lo, hi, more = {}) => ({ id, span_mhz: [lo, hi], ...more });
  const A = rx("a", 5.2, 7.6),
    B = rx("b", 444.8, 447.2);
  // a band inside a window: that receiver, the band whole
  assert.deepEqual(closeupFor([A, B], { band: B49 }, bands), {
    rx: "a",
    band: "sw-49m",
    window: { lo: 5.2, hi: 7.6 },
    shown: { lo: 5.9, hi: 6.2 },
    asked: { lo: 5.9, hi: 6.2 },
    inPart: false,
  });
  // past the window's edge: shown whole, asked for what the receiver sees, in part
  const edge = closeupFor([rx("a", 5.0, 7.4)], { band: B41 }, bands);
  assert.deepEqual(
    [edge.shown, edge.asked, edge.inPart],
    [{ lo: 7.2, hi: 7.45 }, { lo: 7.2, hi: 7.4 }, true],
  );
  // in two windows: the one that holds more of it; in none, or set aside: no close-up
  assert.equal(closeupFor([rx("x", 5.0, 6.0), rx("y", 5.95, 8)], { band: B49 }, bands).rx, "y");
  assert.equal(closeupFor([A], { band: PMR }, bands), null);
  assert.equal(closeupFor([{ ...B, state: "set_aside" }], { band: PMR }, bands), null);
  // a station: its band where a window holds it, else 300 kHz round it, cut to the window
  assert.equal(closeupFor([A], { mhz: 6.03 }, bands).band, "sw-49m");
  // among the windows that hold the station first, then the one holding more of its band
  assert.equal(closeupFor([rx("x", 5.0, 5.94), rx("y", 5.95, 8)], { mhz: 5.92 }, bands).rx, "x");
  const fm = closeupFor([rx("f", 92, 94.4)], { mhz: 94.3 }, bands);
  assert.deepEqual([fm.band, fm.shown, fm.inPart], [null, { lo: 94.15, hi: 94.4 }, false]);
  // a band wider than the window: its part in the window
  const wide = closeupFor([rx("f", 92, 94.4)], { band: FM }, bands);
  assert.deepEqual([wide.shown, wide.inPart], [{ lo: 92, hi: 94.4 }, true]);
  // the chips: the bands in the window, in part where one runs past it
  assert.deepEqual(chipsIn({ lo: 5.0, hi: 7.4 }, bands), [
    { id: "sw-49m", inPart: false },
    { id: "sw-41m", inPart: true },
  ]);
});

test("an open close-up's lane takes the dial's height, the others fold to a line", async () => {
  const { foldLanes, FOLD_PX, closeTargetAfter, closeLanes } =
    await import("../src/radio/closeup.ts");
  // lanes from 10 to 600, top to bottom: B, A, C; A is open
  const placed = foldLanes(["b", "a", "c"], "a", 10, 600);
  assert.deepEqual(placed, [
    { id: "b", top: 10, h: FOLD_PX, folded: true },
    { id: "a", top: 10 + FOLD_PX + 6, h: 600 - 10 - 2 * (FOLD_PX + 6), folded: false },
    { id: "c", top: 600 - FOLD_PX, h: FOLD_PX, folded: true },
  ]);
  // alone, it takes it all
  assert.deepEqual(foldLanes(["a"], "a", 10, 600), [{ id: "a", top: 10, h: 590, folded: false }]);
  // the open lane's funnel narrows to the part it shows
  const win = { top: 50, height: 100, mid: 100 };
  const cu = {
    rx: "a",
    band: "sw-49m",
    window: { lo: 5, hi: 7 },
    shown: { lo: 5.9, hi: 6.2 },
    asked: { lo: 5.9, hi: 6.2 },
    inPart: false,
  };
  const drawn = closeLanes(
    [
      { id: "b", top: 0, h: 50, win },
      { id: "a", top: 60, h: 50, win },
    ],
    {},
    cu,
    (mhz) => 1000 - 100 * mhz,
    10,
    600,
  );
  assert.deepEqual(
    drawn.map((l) => [l.id, l.folded, l.top]),
    [
      ["b", true, 10],
      ["a", false, 46],
    ],
  );
  assert.deepEqual(drawn[1].to, { top: 380, height: 30, mid: 395, off: null });
  // what opens one: a band chosen, or a station's row; choosing in it keeps it; nothing chosen closes it
  let to = closeTargetAfter(null, { t: "band", id: "sw-49m" });
  assert.deepEqual(to, { band: "sw-49m" });
  to = closeTargetAfter(to, { t: "freq", mhz: 6.03 });
  assert.deepEqual(to, { band: "sw-49m" });
  to = closeTargetAfter(to, { t: "mark", id: 4, mhz: 6.03 });
  assert.deepEqual(to, { band: "sw-49m" });
  assert.deepEqual(closeTargetAfter(to, { t: "freq", mhz: 94.3, open: true }), { mhz: 94.3 });
  assert.equal(closeTargetAfter(to, null), null);
  assert.equal(closeTargetAfter(null, { t: "freq", mhz: 6.03 }), null);
});

test("a folded lane is one line: its letter, what it sees and does, and Open", async () => {
  const { Fold } = await page("radio/Fold.tsx");
  const m = render(Fold, {
    id: "b",
    colour: "#4af",
    span: [90.8, 93.2],
    words: "writing Valley FM",
    top: 10,
    h: 30,
    w: 400,
    onOpen() {},
  });
  const [b] = elements(m, "button");
  assert.equal(b.class, "rd-fold");
  assert.match(
    b["aria-label"],
    /^Receiver B.s lane, folded: 90\.80.93\.20 MHz, writing Valley FM\. Open the lanes again$/,
  );
  assert.match(m, /--c:#4af/);
  assert.match(m, />Open</);
});

test("a close-up says what it shows, with a chip for each band in the window", async () => {
  const { closeupFor, closeView } = await import("../src/radio/closeup.ts");
  const { CloseHead } = await page("radio/CloseHead.tsx");
  const band = (id, name, start_mhz, stop_mhz) => ({
    id,
    name,
    start_mhz,
    stop_mhz,
    tunable: true,
  });
  const bands = [
    band("sw-49m", "Shortwave 49 m", 5.9, 6.2),
    band("sw-41m", "Shortwave 41 m", 7.2, 7.45),
  ];
  const chosen = [];
  let closed = 0;
  const c = closeupFor([{ id: "a", span_mhz: [5.0, 7.4] }], { band: bands[1] }, bands);
  const v = closeView(
    c,
    bands,
    () => closed++,
    (id) => chosen.push(id),
  );
  assert.deepEqual(v.chips, [
    { id: "sw-49m", label: "Shortwave 49 m", inPart: false },
    { id: "sw-41m", label: "Shortwave 41 m", inPart: true },
  ]);
  const m = render(CloseHead, { view: v, words: "writing Harbour World" });
  assert.match(text(m), /^AShortwave 41 m· 7200–7450 kHz· writing Harbour WorldWhole window/);
  const chips = elements(m, "button");
  assert.deepEqual(
    chips.map((b) => [b["aria-pressed"], b.class]),
    [
      ["false", "rd-cu-chip"],
      ["false", "rd-cu-chip"],
      ["true", "rd-cu-chip on"],
    ],
  );
  assert.match(text(m), /Whole window.*Shortwave 49 m.*Shortwave 41 m\s*in part/);
  // round a station: no band, its part in MHz above 30
  const s = closeupFor([{ id: "f", span_mhz: [92, 94.4] }], { mhz: 94.3 }, []);
  const sm = render(CloseHead, {
    view: closeView(
      s,
      [],
      () => {},
      () => {},
    ),
    words: "free",
  });
  assert.equal(text(sm), "F· 94.15–94.40 MHz· freeWhole window");
});

test("a close-up's scale ticks every step, numbers each 25 kHz or channel, lights the one playing", async () => {
  const { closeTicks } = await import("../src/radio/closeup.ts");
  const sw = {
    id: "sw-49m",
    start_mhz: 5.9,
    stop_mhz: 6.2,
    mode: "am",
    step_khz: 5,
    channels_mhz: [],
  };
  const part = { lo: 5.9, hi: 6.2 };
  // 5 kHz steps over 300 kHz: a tick at each, a number at each 25 kHz, in kHz below 30 MHz
  const t = closeTicks(part, 540, sw, 5, 6.03);
  assert.equal(t.length, 61);
  assert.deepEqual(
    t.filter((x) => x.label).map((x) => x.label),
    [
      "5900",
      "5925",
      "5950",
      "5975",
      "6000",
      "6025",
      "6050",
      "6075",
      "6100",
      "6125",
      "6150",
      "6175",
      "6200",
    ],
  );
  assert.deepEqual(
    t.filter((x) => x.on).map((x) => x.mhz),
    [6.03],
  );
  assert.equal(t.find((x) => x.mhz === 6.2).y, 0);
  // the step chosen is followed: 25 kHz steps tick each 25 kHz
  assert.equal(closeTicks(part, 540, sw, 25, null).length, 13);
  // steps too close to draw: only the numbered ones
  assert.equal(
    closeTicks(part, 100, sw, 5, null).every((x) => x.label),
    true,
  );
  // channel by channel: each channel ticked and numbered as its users know it
  const pmr = {
    id: "pmr446",
    start_mhz: 446.0,
    stop_mhz: 446.2,
    mode: "nfm",
    step_khz: 12.5,
    channels_mhz: Array.from({ length: 16 }, (_, i) => +(446.00625 + 0.0125 * i).toFixed(5)),
  };
  const ch = closeTicks({ lo: 446.0, hi: 446.2 }, 540, pmr, "channels", 446.03125);
  assert.deepEqual(
    ch.map((x) => x.label),
    Array.from({ length: 16 }, (_, i) => String(i + 1)),
  );
  assert.deepEqual(
    ch.filter((x) => x.on).map((x) => x.label),
    ["3"],
  );
});
