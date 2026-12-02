// A lane's waterfall on the Radio screen: rows built from the receiver's waterfall lines (or its
// spectrum, or a swept stretch), painted into a lane's ring and drawn from it. What is kept, and
// where each row is drawn, is radioHistory.test.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { History } from "../src/radio/history.ts";
import {
  MAX_ROWS,
  NO_VALUE,
  RANGE_DB,
  RING_CHUNK,
  bytesOf,
  drawPlan,
  fallOf,
  levelAt,
  makeLut,
  noiseFloor,
  paintColumn,
  paintRing,
  parseColour,
  rowFromLine,
  rowFromSpectrum,
  rowFromSweep,
  traceOf,
} from "../src/radio/waterfall.ts";

/** A made-up spectrum: 512 bins at -40 dB around 92 MHz, 2.4 MHz wide, with a carrier at bin `peak`. */
function spectrum({ t = 1000, centre = 92e6, peak = 300, db = 20 } = {}) {
  const v = new Array(512).fill(-40);
  if (peak != null) v[peak] = -40 + db;
  return { t, center_hz: centre, sample_rate: 2.4e6, db: v };
}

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

// -- the server's waterfall: GET /api/manage/radio/receivers/<id>/waterfall ---------------------

/** A line of `n` bytes at `base`, with `peak` at bin `at`, as base64. */
const line = (n = 1024, base = 40, at = 600, peak = 80) => {
  const b = new Uint8Array(n).fill(base);
  if (at != null) b[at] = peak;
  return Buffer.from(b).toString("base64");
};
/** A made-up answer: receiver B around 446.1 MHz, 2.4 MHz wide. */
const answer = (over = {}) => ({
  receiver: "b",
  center_hz: 446_100_000,
  sample_rate: 2_400_000,
  lo_hz: 444_900_000,
  hi_hz: 447_300_000,
  bins: 1024,
  floor_db: -120,
  step_db: 0.5,
  moved_at: 1990.5,
  rows: [
    [2000.125, line()],
    [2000.25, line()],
    [2000.375, line()],
  ],
  viewing: false,
  paused: false,
  held_elsewhere: null,
  ...over,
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
  assert.equal(
    rowFromLine(1, busy, 92e6, 90.8e6, 93.2e6, 0.5).level[500],
    Math.round((3 / RANGE_DB) * 255),
  );
  // as strong as it shows, and no stronger (254 is the strongest byte a line holds)
  b[601] = 254;
  assert.equal(rowFromLine(2000, b, 446.1e6, 444.9e6, 447.3e6, 0.5).level[601], 255);
});

test("a bin the server gives no value (byte 255) is drawn as nothing and counted in nothing", () => {
  const withheld = (from) => {
    const b = new Uint8Array(1024).fill(40);
    b[100] = 80; // 20 dB over the floor
    b.fill(NO_VALUE, from);
    return Buffer.from(b).toString("base64");
  };
  // the upper half withheld: no value there, never the strongest level
  const [half] = fallOf(answer({ rows: [[2000, withheld(512)]] })).rows;
  const at = (i) => 444.9 + ((i + 0.5) / 1024) * 2.4;
  assert.equal(levelAt(half, at(800)), null);
  assert.equal(levelAt(half, at(511.25)), half.level[511]); // beside one: its own level, unblended
  assert.equal(Math.round(levelAt(half, at(100))), Math.round((23 / RANGE_DB) * 255));
  // drawn: the background where withheld (the top px), the row's colour below; no trace there
  const bg = [1, 2, 3],
    lut = makeLut((t) => [200, Math.round(t * 255), 50]);
  const out = new Uint8ClampedArray(2 * 4);
  paintColumn(half, 444.9, 447.3, 2, lut, bg, out);
  assert.deepEqual([...out.slice(0, 4)], [1, 2, 3, 255]);
  assert.deepEqual([...out.slice(4, 8)], [200, Math.round((3 / RANGE_DB) * 255), 50, 255]);
  const tr = traceOf(half, 444.9, 447.3, 4, 40);
  assert.deepEqual([tr[0], tr[1]], [null, null]);
  assert.notEqual(tr[3], null);
  // most of the line withheld: the floor is still the known bins', so the station still shows
  const [most] = fallOf(answer({ rows: [[2000, withheld(124)]] })).rows;
  assert.equal(most.level[0], Math.round((3 / RANGE_DB) * 255));
  assert.equal(most.level[100], Math.round((23 / RANGE_DB) * 255));
  // a line with a value everywhere carries no mark of none
  assert.equal(fallOf(answer()).rows[0].none, undefined);
});

test("the same air reads the same through a waterfall line and through a spectrum", () => {
  const db = new Array(1024).fill(-100);
  db[100] = -85;
  db[700] = -60;
  const bytes = Uint8Array.from(db, (d) => (d + 120) / 0.5);
  const a = rowFromLine(5, bytes, 92e6, 90.8e6, 93.2e6, 0.5),
    b = rowFromSpectrum({ t: 5, center_hz: 92e6, sample_rate: 2.4e6, db });
  assert.deepEqual([...a.level], [...b.level]);
  assert.deepEqual([a.lo, a.hi, a.centre], [b.lo, b.hi, b.centre]);
});

test("an answer's lines become rows, oldest first, each knowing when the receiver came to its place", () => {
  const f = fallOf(answer());
  assert.equal(f.rows.length, 3);
  assert.deepEqual(
    f.rows.map((r) => r.t),
    [2000.125, 2000.25, 2000.375],
  );
  assert.deepEqual(
    f.rows.map((r) => r.since),
    [1990.5, 1990.5, 1990.5],
  );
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
  assert.deepEqual(
    [fallOf(answer({ viewing: "yes" })).viewing, fallOf(answer({ paused: 1 })).paused],
    [false, false],
  );
});

test("an answer says what a look does with the receiver; while it names, its rows are marked so", () => {
  assert.equal(fallOf(answer()).looking, null);
  const sweeping = fallOf(answer({ looking: "sweeping", rows: [] }));
  assert.deepEqual([sweeping.looking, sweeping.rows.length], ["sweeping", 0]);
  // naming: the cluster's own centre, 2.4 MHz wide; each row marked
  const naming = fallOf(
    answer({
      looking: "naming",
      center_hz: 98_400_000,
      lo_hz: 97_200_000,
      hi_hz: 99_600_000,
      viewing: false,
    }),
  );
  assert.equal(naming.looking, "naming");
  assert.deepEqual(
    naming.rows.map((r) => [r.naming, r.centre, r.lo, r.hi]),
    [
      [true, 98.4, 97.2, 99.6],
      [true, 98.4, 97.2, 99.6],
      [true, 98.4, 97.2, 99.6],
    ],
  );
  assert.equal(fallOf(answer()).rows[0].naming, undefined);
  // anything else is nothing
  assert.equal(fallOf(answer({ looking: "roaming" })).looking, null);
  // a naming row after the receiver's own, and the receiver's own after naming, are kept beside
  // them, each where it was heard, never carrying on from the other
  const kept = new History();
  for (const r of fallOf(answer()).rows) kept.push(r);
  const n = fallOf(answer({ looking: "naming", rows: [[2001, line()]] })).rows[0];
  assert.equal(kept.push(n).cont, false, "the same centre, but a look's");
  assert.equal(kept.push(fallOf(answer({ rows: [[2002, line()]] })).rows[0]).cont, false);
  // each group of stations named together is a new place (moved_at)
  const a = fallOf(answer({ looking: "naming", moved_at: 2010, rows: [[2011, line()]] })).rows[0];
  const b = fallOf(answer({ looking: "naming", moved_at: 2012, rows: [[2013, line()]] })).rows[0];
  kept.push(a);
  assert.equal(kept.push(b).cont, false);
  assert.equal(kept.rows.length, 7, "nothing is let go");
});

test("a line that isn't the answer's bins of base64, has no time, or isn't newer than the one before is left out", () => {
  const f = fallOf(
    answer({
      rows: [
        [1, line()],
        [2, line(512)],
        [3, "not base64!"],
        ["4", line()],
        [null, line()],
        [5],
        [6, 42],
        "x",
        [7, line()],
        [7, line()],
        [6.5, line()],
        [8, line()],
      ],
    }),
  );
  assert.deepEqual(
    f.rows.map((r) => r.t),
    [1, 7, 8],
  );
});

test("an answer without its window, its step or its rows gives no rows; one without lo_hz and hi_hz takes them from the centre and rate", () => {
  for (const over of [
    { center_hz: null },
    { step_db: 0 },
    { step_db: null },
    { rows: null },
    { lo_hz: 447_300_000, hi_hz: 444_900_000 },
  ])
    assert.deepEqual(fallOf(answer(over)).rows, [], JSON.stringify(over));
  for (const v of [null, undefined, "x", 3, []])
    assert.deepEqual(fallOf(v), { rows: [], viewing: false, paused: false, looking: null });
  const r = fallOf(answer({ lo_hz: undefined, hi_hz: undefined })).rows[0];
  assert.deepEqual([r.lo, r.hi], [444.9, 447.3]);
  // without bins, any length goes
  assert.equal(
    fallOf(answer({ bins: undefined, rows: [[1, line(256)]] })).rows[0].level.length,
    256,
  );
});

test("a draw that runs past the ring's end is split there, at a whole pixel, and only stretches are smoothed", () => {
  const calls = [],
    g = {
      imageSmoothingEnabled: true,
      drawImage(_src, sx, sy, sw, sh, dx, dy, dw, dh) {
        calls.push({ sx, sy, sw, sh, dx, dy, dw, dh, smooth: this.imageSmoothingEnabled });
      },
    };
  drawPlan(
    g,
    {},
    [
      { k0: MAX_ROWS - 3, n: 10, x: 5, w: 33, y: 0, h: 80 },
      { k0: MAX_ROWS + 7, n: 1, x: 38, w: 2, y: 12.5, h: 20 },
    ],
    100,
  );
  assert.deepEqual(calls, [
    { sx: MAX_ROWS - 3, sy: 0, sw: 3, sh: 100, dx: 5, dy: 0, dw: 10, dh: 80, smooth: true },
    { sx: 0, sy: 0, sw: 7, sh: 100, dx: 15, dy: 0, dw: 23, dh: 80, smooth: true },
    // the whole column, its row's own frequencies, drawn where they lie in the lane
    { sx: 7, sy: 0, sw: 1, sh: 100, dx: 38, dy: 12.5, dw: 2, dh: 20, smooth: false },
  ]);
});

test("a swept stretch becomes a row across it, each level counted from its own noise floor", () => {
  // 101 values from 88 to 108 MHz, one each 0.2 MHz: the first and last at the edges
  const db = new Array(101).fill(-60);
  db[50] = -30;
  const r = rowFromSweep({ start_mhz: 88, stop_mhz: 108, db }, 500);
  assert.equal(r.t, 500);
  assert.equal(r.centre, 98);
  assert.deepEqual([r.lo.toFixed(6), r.hi.toFixed(6)], ["87.900000", "108.100000"]);
  assert.equal(r.level.length, 101);
  assert.equal(r.level[0], Math.round((3 / RANGE_DB) * 255));
  assert.equal(r.level[50], Math.round((33 / RANGE_DB) * 255));
  // the value at 98 MHz is read there
  assert.equal(Math.round(levelAt(r, 98)), r.level[50]);
});

test("the ring is painted a chunk of columns at a time: each row in its column, the background elsewhere", () => {
  const bg = [1, 2, 3],
    lut = makeLut(() => [200, 100, 50]);
  const full = { t: 0, centre: 92, lo: 91, hi: 93, level: Uint8Array.from([255, 255]) };
  const rows = [
    { ...full, k: 1 },
    { ...full, k: MAX_ROWS + 2 },
  ];
  const w = 4,
    h = 2,
    out = new Uint8ClampedArray(w * h * 4).fill(9);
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
  const lut = makeLut((t) => {
    asked.push(t);
    return grey(t);
  });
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
  const bg = [1, 2, 3],
    lut = makeLut(() => [255, 240, 225]);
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
  const sets = [
    ...css.matchAll(
      /--band:\s*(#[0-9a-f]{6});\s*--band-ink:\s*(#[0-9a-f]{6});\s*--band-ink-2:\s*(#[0-9a-f]{6});/gi,
    ),
  ];
  const tops = [
    ...new Set([...css.matchAll(/--fall-4:\s*(#[0-9a-f]{6})/gi)].map((m) => m[1].toLowerCase())),
  ];
  assert.ok(sets.length >= 9 && tops.length >= 2, `${sets.length} looks, ${tops.length} maps`);
  const back =
    /\.rd-lane \{\s+--rd-back: color-mix\(in srgb, var\(--band\) (\d+)%, transparent\);\s+\}/.exec(
      page,
    );
  assert.ok(back, "the lane's backing");
  const a = +back[1] / 100;
  assert.match(
    page,
    /prefers-reduced-transparency: reduce\) \{\s+\.rd-lane \{\s+--rd-back: var\(--band\);\s+\}/,
  );
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const lin = (v) => {
    v /= 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (x, y) => (Math.max(lum(x), lum(y)) + 0.05) / (Math.min(lum(x), lum(y)) + 0.05);
  for (const [, band, ink, ink2] of sets)
    for (const top of tops) {
      const bg = rgb(band).map((c, i) => c * a + rgb(top)[i] * (1 - a));
      assert.ok(
        ratio(rgb(ink2), bg) >= 4.5,
        `--band-ink-2 on ${band} over ${top}: ${ratio(rgb(ink2), bg).toFixed(2)}`,
      );
      assert.ok(
        ratio(rgb(ink), bg) >= 7,
        `--band-ink on ${band} over ${top}: ${ratio(rgb(ink), bg).toFixed(2)}`,
      );
    }
  // the caption and the names both use it; the caption no longer leans on a shadow
  const rule = (sel) => page.split(/\n(?=\S)/).find((l) => l.startsWith(`${sel} {`)) ?? "";
  for (const sel of [".rd-cap", ".rd-tname"])
    assert.match(rule(sel), /background: var\(--rd-back\)/, sel);
  assert.doesNotMatch(rule(".rd-cap"), /text-shadow/);
});
