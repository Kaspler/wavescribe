// A receiver's waterfall history on the Radio screen: every row kept at its own frequencies and its
// own time for as long as the page is open, never cleared by a move, a look or a walk; and how a
// lane draws the part its span covers, scaled to fit, on one time axis that keeps moving.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  Clock,
  History,
  MAX_GAP,
  ROW_S,
  SWEEP_MAX_S,
  blitPlan,
  historyOf,
  pruneAll,
  sweptKey,
} from "../src/radio/history.ts";
import { timeMap } from "../src/radio/scale.ts";
import { MAX_ROWS, rowFromSweep } from "../src/radio/waterfall.ts";

/** A made-up line at `t` from a window 2.4 MHz wide around `centre`. */
const row = (t, centre = 92, over = {}) => ({
  t,
  centre,
  lo: centre - 1.2,
  hi: centre + 1.2,
  level: new Uint8Array(4),
  ...over,
});
/** Lines eight a second from just after `from` to `to`, around `centre`, kept in `h`. */
const lines = (h, from, to, centre = 92, over = {}) => {
  for (let n = Math.round(from * 8) + 1; n <= Math.round(to * 8); n++)
    h.push(row(n / 8, centre, over));
};
const near = (a, b, at = "") => assert.ok(Math.abs(a - b) < 1e-6, `${at} ${a} ≠ ${b}`);
/** The part of a lane `w` px wide each draw covers, left to right, as [x, x + w]. */
const spans = (ops) => ops.map((o) => [o.x, o.x + o.w]);
const W92 = [90.8, 93.2],
  W95 = [93.8, 96.2];

test("lines are kept in order; an old or repeated line is dropped", () => {
  const h = new History();
  assert.equal(h.push(row(10)).k, 0);
  assert.equal(h.push(row(11)).k, 1);
  assert.equal(h.push(row(11)), null);
  assert.equal(h.push(row(9)), null);
  assert.deepEqual(
    h.rows.map((r) => r.t),
    [10, 11],
  );
  assert.equal(h.latest.t, 11);
});

test("a line from another place is kept beside what was there, never in its place: the receiver moved", () => {
  const h = new History();
  lines(h, 0, 1);
  const moved = h.push(row(1.125, 95));
  assert.equal(h.rows.length, 9, "nothing is let go");
  assert.equal(moved.k, 8);
  // it starts after a blank, never carrying on from the other place
  assert.equal(moved.cont, false);
  assert.equal(moved.dur, ROW_S);
  // the next from there carries on from it, as wide as the time between them
  const on = h.push(row(1.25, 95));
  assert.equal(on.cont, true);
  near(on.dur, 0.125);
  // a gap longer than MAX_GAP is a blank, even at the same place
  assert.equal(h.push(row(1.25 + MAX_GAP + 0.5, 95)).cont, false);
});

test("a line from after a move never carries on from rows from before it, even back at the same centre", () => {
  const h = new History();
  h.push(row(10));
  h.push(row(11));
  // moved away and back between two answers: the server says when it came to this place
  const back = h.push(row(11.5, 92, { since: 11.25 }));
  assert.equal(back.cont, false);
  assert.equal(back.dur, ROW_S);
  // lines after that, from the same place, carry on as usual
  assert.equal(h.push(row(11.625, 92, { since: 11.25 })).cont, true);
  assert.equal(h.push(row(11.75, 92, { since: null })).cont, true);
  assert.deepEqual(
    h.rows.map((r) => r.t),
    [10, 11, 11.5, 11.625, 11.75],
  );
});

test("each row is drawn at its own frequencies: a window the receiver moves to shows at once what was seen there", () => {
  const h = new History(),
    tm = timeMap(480);
  lines(h, 0, 4);
  // the lane's window now 1 MHz higher, 240 px tall: 100 px a MHz; the rows from before lie lower,
  // their top 1 MHz under the lane's
  const ops = blitPlan(h.rows, tm, 4, [91.8, 94.2], 240);
  assert.ok(ops.length > 0);
  for (const o of ops) {
    near(o.y, 100, "top");
    near(o.h, 240, "height");
  }
  // the receiver's own window: the whole height
  for (const o of blitPlan(h.rows, tm, 4, W92, 240)) {
    near(o.y, 0);
    near(o.h, 240);
  }
  // a window they don't reach shows nothing of them
  assert.deepEqual(blitPlan(h.rows, tm, 4, W95, 240), []);
});

test("a lane over a whole stretch shows all of it scaled down to fit; places never visited stay empty", () => {
  const h = new History(),
    tm = timeMap(480);
  lines(h, 0, 10, 92);
  lines(h, 10, 20, 95);
  // 88 to 108 MHz in 200 px: 10 px a MHz
  const ops = blitPlan(h.rows, tm, 20, [88, 108], 200);
  const at = new Set(ops.map((o) => `${o.y.toFixed(3)}+${o.h.toFixed(3)}`));
  assert.deepEqual(
    [...at].sort(),
    ["118.000+24.000", "148.000+24.000"],
    "the two windows, in their places, each 2.4 MHz tall",
  );
  // nothing anywhere else: at 100 MHz (80 px down) not one draw
  assert.ok(ops.every((o) => o.y > 80 || o.y + o.h < 80));
  // each window over the time it was there
  const of = (y) => spans(ops.filter((o) => Math.round(o.y) === y));
  assert.deepEqual([of(148)[0][0], of(148).at(-1)[1]], [320, 400]);
  assert.deepEqual([of(118)[0][0], of(118).at(-1)[1]], [400, 480]);
});

test("one time axis for every frequency: a place come back to shows its earlier rows further along, the blank between", () => {
  const h = new History(),
    tm = timeMap(480);
  lines(h, 0, 10, 92);
  lines(h, 10, 20, 95);
  lines(h, 20, 30, 92);
  // the recent part is 8 px a second, now at the right edge (480)
  const here = spans(blitPlan(h.rows, tm, 30, W92, 100));
  assert.deepEqual(here[0][0], 240, "the first visit, 30 s ago");
  // the rows of each visit meet, and between the visits nothing is drawn: the ten seconds away
  const first = here.filter(([, b]) => b <= 320),
    again = here.filter(([a]) => a >= 400);
  assert.equal(first.length + again.length, here.length);
  assert.equal(first.at(-1)[1], 320);
  assert.equal(again[0][0], 400);
  assert.equal(again.at(-1)[1], 480);
  for (const part of [first, again])
    for (let i = 1; i < part.length; i++) assert.equal(part[i][0], part[i - 1][1]);
  // the other window holds just the time the receiver was there
  const there = spans(blitPlan(h.rows, tm, 30, W95, 100));
  assert.deepEqual([there[0][0], there.at(-1)[1]], [320, 400]);
});

test("time keeps moving while nothing comes: what was seen drifts left, nothing is drawn since", () => {
  const h = new History(),
    tm = timeMap(480);
  lines(h, 0, 10);
  const then = spans(blitPlan(h.rows, tm, 10, W92, 100)),
    later = spans(blitPlan(h.rows, tm, 15, W92, 100));
  assert.equal(then.at(-1)[1], 480);
  assert.equal(later.at(-1)[1], 440, "five seconds later, 40 px from the edge");
  assert.deepEqual(
    later,
    then.map(([a, b]) => [a - 40, b - 40]),
  );
});

test("a swept stretch stands for the time no line came, and is kept once", () => {
  const h = new History();
  lines(h, 0, 10, 92);
  // the look takes the receiver (the page sees it a poll late, at 10.5), sweeps 88-108 MHz, then
  // listens for names around a made-up 98.4 MHz from 18 s; the spectrum is seen at 20 s
  h.push(row(18, 98.4, { naming: true }));
  h.push(row(18.125, 98.4, { naming: true }));
  const db = new Array(101).fill(-60),
    s = { start_mhz: 88, stop_mhz: 108, db };
  const got = h.sweep(rowFromSweep(s, 0), sweptKey(s), 10.5, 20);
  near(got.t, 17.875, "ends where the naming begins");
  near(got.dur, 7.875, "begins at the last line before");
  assert.equal(got.cont, false);
  assert.equal(got.swept, sweptKey(s));
  // the same spectrum, polled again, is no new row
  assert.equal(h.sweep(rowFromSweep(s, 0), sweptKey(s), 10.5, 21), null);
  assert.equal(h.rows.filter((r) => r.swept).length, 1);
  // drawn across the stretch, over its time, and nowhere else
  const tm = timeMap(480),
    ops = blitPlan(h.rows, tm, 20, [88, 108], 200).filter((o) => o.k0 === got.k);
  assert.equal(ops.length, 1);
  near(ops[0].y, -1);
  near(ops[0].h, 202);
  assert.deepEqual(spans(ops), [[Math.round(480 - 8 * 10), Math.round(480 - 8 * 2.125)]]);
  // another spectrum is another row; one the page didn't see begin stands for no more than
  // SWEEP_MAX_S, and never for time a line was seen
  const lone = new History();
  lone.push(row(0));
  const s2 = { ...s, db: db.map((v, i) => v + (i % 2)) };
  assert.notEqual(sweptKey(s2), sweptKey(s));
  const late = lone.sweep(rowFromSweep(s2, 0), sweptKey(s2), null, 500);
  assert.equal(late.t, 500);
  assert.equal(late.dur, SWEEP_MAX_S);
});

test("rows older than ten minutes, or more than the most kept, are let go, so no two share a ring column", () => {
  const h = new History(600);
  h.push(row(0));
  h.push(row(300));
  h.push(row(601));
  assert.deepEqual(
    h.rows.map((r) => r.t),
    [300, 601],
  );
  // and while nothing comes, by the time now
  h.prune(1000);
  assert.deepEqual(
    h.rows.map((r) => r.t),
    [601],
  );
  h.prune(1300);
  assert.deepEqual(h.rows, []);
  const many = new History(1e9);
  for (let t = 1; t <= MAX_ROWS + 10; t++) many.push(row(t));
  assert.equal(many.rows.length, MAX_ROWS);
  assert.equal(many.rows[0].t, 11);
  assert.equal(new Set(many.rows.map((r) => r.k % MAX_ROWS)).size, MAX_ROWS);
  // a row older than the time axis reaches is never drawn
  assert.deepEqual(
    blitPlan([{ ...row(0), k: 0, dur: ROW_S, cont: false }], timeMap(480), 700, W92, 100),
    [],
  );
});

test("nothing to draw, nothing drawn", () => {
  const one = [{ ...row(1), k: 0, dur: ROW_S, cont: false }];
  assert.deepEqual(blitPlan([], timeMap(480), 1, W92, 100), []);
  assert.deepEqual(blitPlan(one, timeMap(0), 1, W92, 100), []);
  assert.deepEqual(blitPlan(one, timeMap(480), 1, [93, 93], 100), []);
  assert.deepEqual(blitPlan(one, timeMap(480), 1, W92, 0), []);
  assert.deepEqual(blitPlan(one, timeMap(480), 1, W92, 100, 0), []);
});

/** Lines as the server sends them: eight a second, each a little early or late (a fixed
 * pseudo-random jitter), arriving four at a time; kept as a lane keeps them (History). */
function served(seconds, rate = 8) {
  const kept = new History(600),
    batches = [];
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
  for (const scale of [1, 1.25, 1.5, 2])
    for (const w of [480, 700, 700.5, 913]) {
      const tm = timeMap(w),
        edge = Math.round(w * scale);
      for (const rows of batches) {
        const ops = blitPlan(rows, tm, rows.at(-1).t, W92, 100 * scale, scale),
          at = `scale ${scale}, ${w} px`;
        assert.ok(ops.length > 16, at);
        assert.equal(
          ops.at(-1).x + ops.at(-1).w,
          edge,
          `${at}: the newest row ends at the right edge`,
        );
        for (const o of ops)
          assert.ok(
            Number.isInteger(o.x) && Number.isInteger(o.w) && o.w > 0,
            `${at}: ${JSON.stringify(o)}`,
          );
        for (let q = 1; q < ops.length; q++) {
          const gap = ops[q].x - (ops[q - 1].x + ops[q - 1].w);
          assert.equal(
            gap,
            0,
            `${at}: ${gap} px between draws ${q - 1} and ${q} (${JSON.stringify(ops[q - 1])}, ${JSON.stringify(ops[q])})`,
          );
        }
        // ten minutes kept at eight rows a second: drawn out to the left edge, "10 min"
        assert.equal(ops[0].x, 0, `${at}: the oldest row reaches the left edge`);
        // older rows squeezed: far fewer draws than rows, each row drawn once
        assert.ok(ops.length < 400, `${at}: ${ops.length} draws`);
        const seen = new Set();
        for (const o of ops)
          for (let k = o.k0; k < o.k0 + o.n; k++) {
            assert.ok(!seen.has(k), `${at}: row ${k} twice`);
            seen.add(k);
          }
      }
    }
});

test("ten minutes of the server's rows are kept, so the oldest part of the lane is drawn", () => {
  const rows = served(700).at(-1);
  const age = rows.at(-1).t - rows[0].t;
  assert.ok(age > 599.8 && age <= 600, `${age} s kept`);
  assert.ok(
    rows.length <= MAX_ROWS && MAX_ROWS >= 600 * 8,
    `${rows.length} rows, ${MAX_ROWS} most`,
  );
});

test("a plan is in device pixels: at scale 2 every edge is twice as far", () => {
  const h = new History(),
    tm = timeMap(480);
  for (let k = 0; k < 10; k++) h.push(row(100 + k * 0.5));
  const one = blitPlan(h.rows, tm, 104.5, [91.8, 94.2], 100, 1),
    two = blitPlan(h.rows, tm, 104.5, [91.8, 94.2], 200, 2);
  assert.equal(one.length, 10);
  assert.deepEqual(
    two.map((o) => [o.x, o.w, Math.round(o.y), Math.round(o.h)]),
    one.map((o) => [o.x * 2, o.w * 2, Math.round(o.y * 2), Math.round(o.h * 2)]),
  );
});

test("the page's clock is the server's as the rows tell it, and keeps moving between them", () => {
  const c = new Clock();
  assert.equal(c.now(100), 100, "nothing seen yet: this page's own");
  c.seen(1000.5, 1000.8);
  near(c.now(1001.8), 1001.5);
  // a server ahead of this page is followed at once
  c.seen(1003, 1001);
  near(c.now(1002), 1004);
  // one late answer doesn't pull the axis back by its whole lag
  c.seen(1002, 1002.5);
  near(c.now(1003), 1004.75);
});

test("each receiver's history is kept while the page is open, and let go of as it ages", () => {
  const a = historyOf("test-a");
  assert.equal(historyOf("test-a"), a, "a lane that comes back finds what was kept");
  assert.notEqual(historyOf("test-b"), a);
  a.push(row(10));
  historyOf("test-b").push(row(20));
  pruneAll(615);
  assert.deepEqual(a.rows, []);
  assert.equal(historyOf("test-b").rows.length, 1);
});

test("the lane keeps no rows of its own: it draws the receiver's history at its span, and never clears it", () => {
  const lane = readFileSync(new URL("../src/radio/Lane.tsx", import.meta.url), "utf8");
  assert.match(lane, /const hist = useRef\(historyOf\(p\.id\)\);/);
  assert.doesNotMatch(lane, /\.clear\(\)|new Rows|rows = \[\]/);
  // drawn at the lane's span, at the server's time now, and again whenever the span moves
  assert.match(
    lane,
    /drawPlan\(g, r\.ring, blitPlan\(hs\.rows, timeMap\(w\), now, span, hd, s\), r\.hd\);/,
  );
  assert.match(lane, /\}, \[wfW, p\.h, lo, hi\]\);/);
  // time keeps moving, and nothing is picked up per row in the page's state
  assert.match(lane, /setInterval\(/);
  assert.doesNotMatch(lane, /setRowCentre|rowCentre/);
  // a swept stretch is kept once, from when the lane saw it begin
  assert.match(
    lane,
    /hist\.current\.sweep\(rowFromSweep\(swSpec, 0\), sweptKey\(swSpec\), from, clock\.now\(\)\)/,
  );
});
