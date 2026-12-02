// The Radio screen's geometry: the log ruler, the receivers' windows on it, the lanes beside
// them, a lane's own scale, and the time axis of a waterfall.
import assert from "node:assert/strict";
import { test } from "node:test";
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
