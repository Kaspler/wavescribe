// A lane's waterfall on the Radio screen: rows built from the receiver's waterfall lines (or its
// spectrum), kept for ten minutes, and drawn with time running left from the ruler.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { timeMap } from "../src/radio/scale.ts";
import { MAX_ROWS, RANGE_DB, RING_CHUNK, Rows, blitPlan, bytesOf, drawPlan, fallOf, levelAt, makeLut, noiseFloor, paintColumn, paintRing, parseColour, rowFromLine, rowFromSpectrum, traceOf } from "../src/radio/waterfall.ts";

/** A made-up spectrum: 512 bins at -40 dB around 92 MHz, 2.4 MHz wide, with a carrier at bin `peak`. */
function spectrum({ t = 1000, centre = 92e6, peak = 300, db = 20 } = {}) {
  const v = new Array(512).fill(-40);
  if (peak != null) v[peak] = -40 + db;
  return { t, center_hz: centre, sample_rate: 2.4e6, db: v };
}

const row = (t, centre = 92) => ({ t, centre, lo: centre - 1.2, hi: centre + 1.2, level: new Uint8Array(4) });

test("the noise floor is the level a fifth of the bins stay under", () => {
  assert.equal(noiseFloor([-40, -40, -40, -40, -10]), -40);
  assert.equal(noiseFloor([0, -5, -10, -15, -20, -25, -30, -35, -40, -45, -50]), -40);
  assert.equal(noiseFloor([]), 0);
});

test("a row covers what the receiver sees, and counts each level from the noise floor", () => {
  const r = rowFromSpectrum(spectrum());
  assert.equal(r.t, 1000);
  assert.equal(r.centre, 92);
  assert.equal(r.lo, 90.8);
  assert.equal(r.hi, 93.2);
  assert.equal(r.level.length, 512);
  // the floor sits just above black; 20 dB over it is about half way
  assert.equal(r.level[0], Math.round((3 / RANGE_DB) * 255));
  assert.equal(r.level[300], Math.round((23 / RANGE_DB) * 255));
});

test("levels stop at full brightness, and a bin with no number is dark", () => {
  const s = spectrum({ db: 90 });
  s.db[10] = NaN;
  const r = rowFromSpectrum(s);
  assert.equal(r.level[300], 255);
  assert.equal(r.level[10], 0);
});

test("a level is read between the two nearest bins, and nowhere outside the row", () => {
  const r = { t: 0, centre: 92, lo: 91, hi: 93, level: Uint8Array.from([0, 100, 200, 100]) };
  // bin 1 sits at 91 + 1.5 × 0.5 = 91.75, bin 2 at 92.25
  assert.equal(levelAt(r, 91.75), 100);
  assert.equal(levelAt(r, 92.25), 200);
  assert.equal(levelAt(r, 92.0), 150);
  assert.equal(levelAt(r, 90.9), null);
  assert.equal(levelAt(r, 93.1), null);
  assert.equal(levelAt({ ...r, level: new Uint8Array(0) }, 92), null);
});

test("rows are kept in order; an old or repeated row is dropped", () => {
  const rows = new Rows();
  assert.equal(rows.push(row(10)), "added");
  assert.equal(rows.push(row(11)), "added");
  assert.equal(rows.push(row(11)), "same");
  assert.equal(rows.push(row(9)), "same");
  assert.deepEqual(rows.rows.map((r) => r.k), [0, 1]);
  assert.equal(rows.latest.t, 11);
});

test("a row from another centre starts the waterfall afresh: the receiver moved", () => {
  const rows = new Rows();
  rows.push(row(10));
  rows.push(row(11));
  assert.equal(rows.push(row(12, 93)), "moved");
  assert.equal(rows.rows.length, 1);
  assert.equal(rows.latest.centre, 93);
  // numbers keep counting, so a drawing of the old rows is never mistaken for the new
  assert.equal(rows.latest.k, 2);
});

test("a row from after a move lets go of rows kept from before it, even back at the same centre", () => {
  const rows = new Rows();
  rows.push(row(10));
  rows.push(row(11));
  // moved away and back between two answers: the server says when it came to this place
  assert.equal(rows.push({ ...row(14), since: 13 }), "moved");
  assert.deepEqual(rows.rows.map((r) => r.t), [14]);
  // rows after that, from the same place, are added as usual
  assert.equal(rows.push({ ...row(15), since: 13 }), "added");
  assert.equal(rows.push({ ...row(16), since: null }), "added");
  assert.equal(rows.rows.length, 3);
});

// -- the server's waterfall: GET /api/manage/radio/receivers/<id>/waterfall ---------------------

/** A line of `n` bytes at `base`, with `peak` at bin `at`, as base64. */
const line = (n = 1024, base = 40, at = 600, peak = 80) => {
  const b = new Uint8Array(n).fill(base);
  if (at != null) b[at] = peak;
  return Buffer.from(b).toString("base64");
};
/** A made-up answer: receiver B around 446.1 MHz, 2.4 MHz wide. */
const answer = (over = {}) => ({
  receiver: "b", center_hz: 446_100_000, sample_rate: 2_400_000, lo_hz: 444_900_000, hi_hz: 447_300_000,
  bins: 1024, floor_db: -120, step_db: 0.5, moved_at: 1990.5,
  rows: [[2000.125, line()], [2000.25, line()], [2000.375, line()]],
  viewing: false, paused: false, held_elsewhere: null, ...over,
});

test("a line's base64 is its bytes; anything else is none", () => {
  assert.deepEqual([...bytesOf("AAH/")], [0, 1, 255]);
  assert.deepEqual([...bytesOf(line(4, 7, null))], [7, 7, 7, 7]);
  assert.equal(bytesOf("not base64!"), null);
});

test("a line becomes a row across the receiver's window, each level counted from the line's own floor", () => {
  const b = new Uint8Array(1024).fill(40);
  b[600] = 80; // 40 steps of 0.5 dB: 20 dB over the floor
  const r = rowFromLine(2000, b, 446.1e6, 444.9e6, 447.3e6, 0.5);
  assert.deepEqual([r.t, r.centre, r.lo, r.hi, r.level.length], [2000, 446.1, 444.9, 447.3, 1024]);
  assert.equal(r.level[0], Math.round((3 / RANGE_DB) * 255));
  assert.equal(r.level[600], Math.round((23 / RANGE_DB) * 255));
  // the floor is the byte a fifth of the line stays under: a few strong bins don't lift it
  const busy = new Uint8Array(1024).fill(40);
  busy.fill(200, 0, 150);
  assert.equal(rowFromLine(1, busy, 92e6, 90.8e6, 93.2e6, 0.5).level[500], Math.round((3 / RANGE_DB) * 255));
  // as strong as it shows, and no stronger
  b[601] = 255;
  assert.equal(rowFromLine(2000, b, 446.1e6, 444.9e6, 447.3e6, 0.5).level[601], 255);
});

test("the same air reads the same through a waterfall line and through a spectrum", () => {
  const db = new Array(1024).fill(-100);
  db[100] = -85;
  db[700] = -60;
  const bytes = Uint8Array.from(db, (d) => (d + 120) / 0.5);
  const a = rowFromLine(5, bytes, 92e6, 90.8e6, 93.2e6, 0.5), b = rowFromSpectrum({ t: 5, center_hz: 92e6, sample_rate: 2.4e6, db });
  assert.deepEqual([...a.level], [...b.level]);
  assert.deepEqual([a.lo, a.hi, a.centre], [b.lo, b.hi, b.centre]);
});

test("an answer's lines become rows, oldest first, each knowing when the receiver came to its place", () => {
  const f = fallOf(answer());
  assert.equal(f.rows.length, 3);
  assert.deepEqual(f.rows.map((r) => r.t), [2000.125, 2000.25, 2000.375]);
  assert.deepEqual(f.rows.map((r) => r.since), [1990.5, 1990.5, 1990.5]);
  assert.deepEqual([f.rows[0].lo, f.rows[0].hi, f.rows[0].centre], [444.9, 447.3, 446.1]);
  assert.deepEqual([f.viewing, f.paused], [false, false]);
  // a receiver never moved since it started has no moved_at
  assert.equal(fallOf(answer({ moved_at: null })).rows[0].since, null);
});

test("an answer says whether the receiver is open only while looked at, and whether listening is paused", () => {
  assert.equal(fallOf(answer({ viewing: true, rows: [] })).viewing, true);
  assert.deepEqual(fallOf(answer({ viewing: true, rows: [] })).rows, []);
  assert.equal(fallOf(answer({ paused: true })).paused, true);
  // only a true is a yes
  assert.deepEqual([fallOf(answer({ viewing: "yes" })).viewing, fallOf(answer({ paused: 1 })).paused], [false, false]);
});

test("an answer says what a look does with the receiver; while it names, its rows are marked so", () => {
  assert.equal(fallOf(answer()).looking, null);
  const sweeping = fallOf(answer({ looking: "sweeping", rows: [] }));
  assert.deepEqual([sweeping.looking, sweeping.rows.length], ["sweeping", 0]);
  // naming: the cluster's own centre, 2.4 MHz wide; each row marked
  const naming = fallOf(answer({ looking: "naming", center_hz: 98_400_000, lo_hz: 97_200_000, hi_hz: 99_600_000, viewing: false }));
  assert.equal(naming.looking, "naming");
  assert.deepEqual(naming.rows.map((r) => [r.naming, r.centre, r.lo, r.hi]), [[true, 98.4, 97.2, 99.6], [true, 98.4, 97.2, 99.6], [true, 98.4, 97.2, 99.6]]);
  assert.equal(fallOf(answer()).rows[0].naming, undefined);
  // anything else is nothing
  assert.equal(fallOf(answer({ looking: "roaming" })).looking, null);
  // a naming row after the receiver's own starts afresh, and the receiver's own after naming too
  const rows = new Rows();
  for (const r of fallOf(answer()).rows) rows.push(r);
  const n = fallOf(answer({ looking: "naming", rows: [[2001, line()]] })).rows[0];
  assert.equal(rows.push(n), "moved", "the same centre, but a look's");
  assert.equal(rows.push(fallOf(answer({ rows: [[2002, line()]] })).rows[0]), "moved");
  // each group of stations named together is a new place (moved_at)
  const a = fallOf(answer({ looking: "naming", moved_at: 2010, rows: [[2011, line()]] })).rows[0];
  const b = fallOf(answer({ looking: "naming", moved_at: 2012, rows: [[2013, line()]] })).rows[0];
  rows.push(a);
  assert.equal(rows.push(b), "moved");
});

test("a line that isn't the answer's bins of base64, has no time, or isn't newer than the one before is left out", () => {
  const f = fallOf(answer({ rows: [
    [1, line()], [2, line(512)], [3, "not base64!"], ["4", line()], [null, line()], [5], [6, 42], "x",
    [7, line()], [7, line()], [6.5, line()], [8, line()],
  ] }));
  assert.deepEqual(f.rows.map((r) => r.t), [1, 7, 8]);
});

test("an answer without its window, its step or its rows gives no rows; one without lo_hz and hi_hz takes them from the centre and rate", () => {
  for (const over of [{ center_hz: null }, { step_db: 0 }, { step_db: null }, { rows: null }, { lo_hz: 447_300_000, hi_hz: 444_900_000 }])
    assert.deepEqual(fallOf(answer(over)).rows, [], JSON.stringify(over));
  for (const v of [null, undefined, "x", 3, []]) assert.deepEqual(fallOf(v), { rows: [], viewing: false, paused: false, looking: null });
  const r = fallOf(answer({ lo_hz: undefined, hi_hz: undefined })).rows[0];
  assert.deepEqual([r.lo, r.hi], [444.9, 447.3]);
  // without bins, any length goes
  assert.equal(fallOf(answer({ bins: undefined, rows: [[1, line(256)]] })).rows[0].level.length, 256);
});

test("rows older than ten minutes, or more than the most kept, are let go", () => {
  const rows = new Rows(600);
  rows.push(row(0));
  rows.push(row(300));
  rows.push(row(601));
  assert.deepEqual(rows.rows.map((r) => r.t), [300, 601]);
  const many = new Rows(1e9);
  for (let t = 1; t <= MAX_ROWS + 10; t++) many.push(row(t));
  assert.equal(many.rows.length, MAX_ROWS);
  assert.equal(many.rows[0].t, 11);
  rows.clear();
  assert.equal(rows.latest, null);
});

test("the newest row is drawn at the right edge, each recent row as wide as its time", () => {
  const tm = timeMap(480), rows = [];
  for (let k = 0; k < 10; k++) rows.push({ t: 100 + k * 0.5, k });
  const ops = blitPlan(rows, tm);
  assert.equal(ops.length, 10);
  // the newest first, ending at the edge, 0.5 s × 8 px wide
  assert.equal(ops[0].k0, 9);
  assert.equal(ops[0].x + ops[0].w, 480);
  assert.equal(ops[0].w, 4);
  // side by side, leftwards
  for (let i = 1; i < ops.length; i++) assert.ok(Math.abs(ops[i].x + ops[i].w - ops[i - 1].x) < 1e-9);
});

test("a long gap between rows stays empty", () => {
  const tm = timeMap(480);
  const ops = blitPlan([{ t: 100, k: 0 }, { t: 110, k: 1 }], tm, 2);
  assert.equal(ops[0].w, 16);
  assert.ok(ops[1].x + ops[1].w < ops[0].x - 60);
});

test("older rows are squeezed into stretches, each drawn once, covering every row once", () => {
  const tm = timeMap(480), rows = [];
  for (let k = 0; k <= 1190; k++) rows.push({ t: k * 0.5, k });
  const ops = blitPlan(rows, tm);
  // a recent row ends right of where the squeezed part begins (the oldest of them starts left of
  // it, where the newest squeezed row ends); a stretch ends at or left of it
  const recent = ops.filter((o) => o.n === 1 && o.x + o.w > tm.old), older = ops.filter((o) => o.x + o.w <= tm.old);
  assert.ok(recent.length >= 55 && recent.length <= 61, `${recent.length}`);
  assert.ok(older.length <= 16);
  // no row is drawn twice, none is left out
  const seen = new Set();
  for (const o of ops) for (let k = o.k0; k < o.k0 + o.n; k++) {
    assert.ok(!seen.has(k), `row ${k} twice`);
    seen.add(k);
  }
  assert.ok(seen.size >= rows.length - 2, `${seen.size} of ${rows.length}`);
  // nothing reaches past either edge
  for (const o of ops) assert.ok(o.x >= -1e-9 && o.x + o.w <= 480 + 1e-9);
});

test("nothing to draw, nothing drawn", () => {
  assert.deepEqual(blitPlan([], timeMap(480)), []);
  assert.deepEqual(blitPlan([{ t: 1, k: 0 }], timeMap(0)), []);
});

/** Rows as the server sends them: eight a second, each a little early or late (a fixed
 * pseudo-random jitter), arriving four at a time; kept as a lane keeps them (Rows). */
function served(seconds, rate = 8) {
  const kept = new Rows(600), batches = [];
  let seed = 7;
  const jitter = () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * 0.02;
  for (let n = 0; n < seconds * rate; n++) {
    kept.push(row(1000 + n / rate + jitter()));
    if (n % 4 === 3) batches.push(kept.rows.slice());
  }
  return batches;
}

// The black, evenly spaced, flickering lines once seen on a monitor at scale 1: the background
// showing through between a squeezed stretch and the next, because each stretch began no earlier
// than its own fixed edge. Every draw now begins exactly where the older one beside it ends, on a
// whole device pixel, so not one column is left unpainted, at any scale, at any moment.
test("neighbouring draws always meet on a whole device pixel, at scale 1, 1.25, 1.5 and 2", () => {
  const batches = served(700).slice(-24); // the last twelve seconds, a batch at a time
  for (const scale of [1, 1.25, 1.5, 2]) for (const w of [480, 700, 700.5, 913]) {
    const tm = timeMap(w), edge = Math.round(w * scale);
    for (const rows of batches) {
      const ops = blitPlan(rows, tm, 2, scale), at = `scale ${scale}, ${w} px`;
      assert.ok(ops.length > 16, at);
      assert.equal(ops[0].x + ops[0].w, edge, `${at}: the newest row ends at the right edge`);
      for (const o of ops) assert.ok(Number.isInteger(o.x) && Number.isInteger(o.w) && o.w > 0, `${at}: ${JSON.stringify(o)}`);
      for (let q = 1; q < ops.length; q++) {
        const gap = ops[q - 1].x - (ops[q].x + ops[q].w);
        assert.equal(gap, 0, `${at}: ${gap} px between draws ${q - 1} and ${q} (${JSON.stringify(ops[q])}, ${JSON.stringify(ops[q - 1])})`);
      }
      // ten minutes kept at eight rows a second: drawn out to the left edge, "10 min"
      assert.equal(ops[ops.length - 1].x, 0, `${at}: the oldest row reaches the left edge`);
    }
  }
});

test("ten minutes of the server's rows are kept, so the oldest part of the lane is drawn", () => {
  const rows = served(700).at(-1);
  const age = rows.at(-1).t - rows[0].t;
  assert.ok(age > 599.8 && age <= 600, `${age} s kept`);
  assert.ok(rows.length <= MAX_ROWS && MAX_ROWS >= 600 * 8, `${rows.length} rows, ${MAX_ROWS} most`);
});

test("a plan is in device pixels: at scale 2 every edge is twice as far", () => {
  const tm = timeMap(480), rows = [];
  for (let k = 0; k < 10; k++) rows.push({ t: 100 + k * 0.5, k });
  const one = blitPlan(rows, tm, 2, 1), two = blitPlan(rows, tm, 2, 2);
  assert.deepEqual(two.map((o) => [o.x, o.w]), one.map((o) => [o.x * 2, o.w * 2]));
  assert.deepEqual(blitPlan(rows, tm, 2, 0), []);
});

test("a draw that runs past the ring's end is split there, at a whole pixel, and only stretches are smoothed", () => {
  const calls = [], g = {
    imageSmoothingEnabled: true,
    drawImage(_src, sx, _sy, sw, _sh, dx, _dy, dw) { calls.push({ sx, sw, dx, dw, smooth: this.imageSmoothingEnabled }); },
  };
  drawPlan(g, {}, [{ k0: MAX_ROWS - 3, n: 10, x: 5, w: 33 }, { k0: MAX_ROWS + 7, n: 1, x: 38, w: 2 }], 100);
  assert.deepEqual(calls, [
    { sx: MAX_ROWS - 3, sw: 3, dx: 5, dw: 10, smooth: true },
    { sx: 0, sw: 7, dx: 15, dw: 23, smooth: true },
    { sx: 7, sw: 1, dx: 38, dw: 2, smooth: false },
  ]);
});

test("the ring is painted a chunk of columns at a time: each row in its column, the background elsewhere", () => {
  const bg = [1, 2, 3], lut = makeLut(() => [200, 100, 50]);
  const full = { t: 0, centre: 92, lo: 91, hi: 93, level: Uint8Array.from([255, 255]) };
  const rows = [{ ...full, k: 1 }, { ...full, k: MAX_ROWS + 2 }];
  const w = 4, h = 2, out = new Uint8ClampedArray(w * h * 4).fill(9);
  paintRing(rows, 0, w, h, lut, bg, out);
  const px = (x, y) => [...out.slice((y * w + x) * 4, (y * w + x) * 4 + 4)];
  for (const y of [0, 1]) {
    assert.deepEqual(px(0, y), [1, 2, 3, 255]);
    assert.deepEqual(px(1, y), [200, 100, 50, 255]);
    assert.deepEqual(px(2, y), [200, 100, 50, 255]); // row MAX_ROWS + 2 wraps to column 2
    assert.deepEqual(px(3, y), [1, 2, 3, 255]);
  }
  // a later chunk holds none of them
  paintRing(rows, RING_CHUNK, w, h, lut, bg, out);
  assert.ok([0, 1, 2, 3].every((x) => px(x, 1).join() === "1,2,3,255"));
});

/** A colour map as the page's gives one: from a near black at the noise floor to near white. */
const grey = (t) => [Math.round(10 + 240 * t), Math.round(12 + 238 * t), Math.round(14 + 236 * t)];

test("each level takes the page's colour map at its strength, from the noise floor to full", () => {
  const asked = [];
  const lut = makeLut((t) => { asked.push(t); return grey(t); });
  assert.equal(lut.length, 256 * 3);
  assert.equal(asked.length, 256);
  assert.equal(asked[0], 0);
  assert.equal(asked[255], 1);
  assert.deepEqual([...lut.slice(0, 3)], [10, 12, 14]);
  assert.deepEqual([...lut.slice(255 * 3)], [250, 250, 250]);
  assert.deepEqual([...lut.slice(51 * 3, 52 * 3)], grey(51 / 255));
  // a level counted 3 dB over the floor less (rowFromSpectrum) is the strength the scope gives it
  const r = rowFromSpectrum(spectrum({ peak: 0, db: 20 }));
  assert.equal(r.level[0], Math.round(((20 + 3) / RANGE_DB) * 255));
});

test("colours are read the way the page's tokens write them", () => {
  assert.deepEqual(parseColour("#23221f"), [35, 34, 31]);
  assert.deepEqual(parseColour(" #abc "), [170, 187, 204]);
  assert.deepEqual(parseColour("rgb(35 34 31)"), [35, 34, 31]);
  assert.deepEqual(parseColour("rgba(35, 34, 31, 0.5)"), [35, 34, 31]);
  assert.equal(parseColour("color-mix(in srgb, red, blue)"), null);
});

test("a column is the row's colour where it covers the lane, the background elsewhere", () => {
  const bg = [1, 2, 3], lut = makeLut(() => [255, 240, 225]);
  const r = { t: 0, centre: 92, lo: 91, hi: 93, level: Uint8Array.from([255, 255, 255, 255]) };
  const out = new Uint8ClampedArray(4 * 4);
  // the lane shows 90 to 94 MHz in 4 px: the top and bottom px fall outside the row
  paintColumn(r, 90, 94, 4, lut, bg, out);
  assert.deepEqual([...out.slice(0, 4)], [1, 2, 3, 255]);
  assert.deepEqual([...out.slice(4, 8)], [255, 240, 225, 255]);
  assert.deepEqual([...out.slice(12, 16)], [1, 2, 3, 255]);
});

test("the level trace follows the row and stops where it doesn't reach", () => {
  const r = { t: 0, centre: 92, lo: 91, hi: 93, level: Uint8Array.from([10, 245, 245, 10]) };
  const tr = traceOf(r, 90, 94, 4, 40);
  assert.equal(tr.length, 5);
  assert.equal(tr[0], null);
  assert.equal(tr[2], 40);
  assert.equal(tr[4], null);
});

// The words on a lane (its caption, its names) sit on one backing: the band's dark at 90% over the
// picture, solid where less transparency is asked for. Over the waterfall's brightest colour (either
// map's --fall-4), in every look and theme, the quieter words (--band-ink-2) keep 4.5:1 on it.
test("a lane's caption and names keep 4.5:1 whatever the waterfall draws behind them", () => {
  const css = readFileSync(new URL("../src/styles/tokens.css", import.meta.url), "utf8");
  const page = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  const sets = [...css.matchAll(/--band:\s*(#[0-9a-f]{6});\s*--band-ink:\s*(#[0-9a-f]{6});\s*--band-ink-2:\s*(#[0-9a-f]{6});/gi)];
  const tops = [...new Set([...css.matchAll(/--fall-4:\s*(#[0-9a-f]{6})/gi)].map((m) => m[1].toLowerCase()))];
  assert.ok(sets.length >= 9 && tops.length >= 2, `${sets.length} looks, ${tops.length} maps`);
  const back = /\.rd-lane \{ --rd-back: color-mix\(in srgb, var\(--band\) (\d+)%, transparent\); \}/.exec(page);
  assert.ok(back, "the lane's backing");
  const a = +back[1] / 100;
  assert.match(page, /prefers-reduced-transparency: reduce\) \{ \.rd-lane \{ --rd-back: var\(--band\); \}/);
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (x, y) => (Math.max(lum(x), lum(y)) + 0.05) / (Math.min(lum(x), lum(y)) + 0.05);
  for (const [, band, ink, ink2] of sets) for (const top of tops) {
    const bg = rgb(band).map((c, i) => c * a + rgb(top)[i] * (1 - a));
    assert.ok(ratio(rgb(ink2), bg) >= 4.5, `--band-ink-2 on ${band} over ${top}: ${ratio(rgb(ink2), bg).toFixed(2)}`);
    assert.ok(ratio(rgb(ink), bg) >= 7, `--band-ink on ${band} over ${top}: ${ratio(rgb(ink), bg).toFixed(2)}`);
  }
  // the caption and the names both use it; the caption no longer leans on a shadow
  const rule = (sel) => page.split("\n").find((l) => l.startsWith(`${sel} {`)) ?? "";
  for (const sel of [".rd-cap", ".rd-tname"]) assert.match(rule(sel), /background: var\(--rd-back\)/, sel);
  assert.doesNotMatch(rule(".rd-cap"), /text-shadow/);
});
