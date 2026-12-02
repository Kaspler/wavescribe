// A receiver's waterfall history for as long as the page is open: one history, indexed by
// frequency. Every line the receiver sends (its own window, the part a look listens to for names,
// each window a walk takes it to) and every stretch a look or a scan sweeps is kept at the
// frequencies it covers and at its own time, and nothing clears it: moving the receiver, a look's
// next stretch or a walk's next window only adds rows elsewhere. A lane draws whatever part of it
// its span covers, scaled to fit, on one time axis that keeps moving for every frequency, as one
// waterfall would: where nothing was seen at a frequency, that stretch of time stays empty, so a
// place come back to shows its earlier rows further along, the blank between them and the new.
// Kept in the page's memory only, the last HISTORY_S seconds and at most MAX_ROWS rows for each
// receiver (what the time axis reaches); a reload starts empty. Pure but for the registry and the
// clock at the end, so it can be tested without a page.
import { HISTORY_S, type Span, type TimeMap } from "./scale";
import { type BlitOp, MAX_ROWS, type Row } from "./waterfall";

/** A row's time where nothing before it says: the server's eight lines a second. */
export const ROW_S = 0.125;
/** A gap between two lines longer than this, in seconds, stays empty. */
export const MAX_GAP = 2;
/** The most a swept stretch stands for, in seconds, where nothing else bounds it. */
export const SWEEP_MAX_S = 120;
/** How long before the page saw a sweep begin the receiver's last line may be and still be where
 * the sweep took over, in seconds (the page sees it a poll late). */
const SWEEP_SLACK_S = 5;

/** A row kept: its number `k` (its column in a lane's ring is k % MAX_ROWS), how many seconds up to
 * its time it stands for (`dur`), whether it carries on from the row kept just before it (`cont`:
 * the same place, no gap between), and, for a stretch a sweep finished, which spectrum it is. */
export interface Kept extends Row {
  k: number;
  dur: number;
  cont: boolean;
  swept?: string;
}

const sameSpan = (a: Row, b: Row) => Math.abs(a.lo - b.lo) < 1e-6 && Math.abs(a.hi - b.hi) < 1e-6;

/** One receiver's rows, in the order they came, numbered one after another. */
export class History {
  rows: Kept[] = [];
  private next = 0;
  private own: Kept | null = null;
  readonly maxAge: number;
  readonly maxRows: number;
  constructor(maxAge = HISTORY_S, maxRows = MAX_ROWS) {
    this.maxAge = maxAge;
    this.maxRows = maxRows;
  }

  /** The newest line the receiver itself sent (not a sweep). */
  get latest(): Kept | null {
    return this.own;
  }

  /** The time of the newest row kept; -Infinity with none. */
  get newest(): number {
    return Math.max(this.own?.t ?? -Infinity, this.rows[this.rows.length - 1]?.t ?? -Infinity);
  }

  /** Keeps a line the receiver sent, at its own span and time; null when it is no newer than the
   * last one (an answer repeating a row). It carries on from that one where it is from the same
   * place, under MAX_GAP later, and no move came between (`since`, when the receiver came to the
   * row's place, is after it); else it starts after a blank, ROW_S long. */
  push(row: Row): Kept | null {
    const was = this.own;
    if (was && row.t <= was.t) return null;
    const on =
      !!was &&
      sameSpan(row, was) &&
      row.t - was.t <= MAX_GAP &&
      !(row.since != null && was.t < row.since) &&
      !!row.naming === !!was.naming;
    const kept: Kept = {
      ...row,
      k: this.next++,
      dur: on ? row.t - was!.t : ROW_S,
      cont: on && this.rows[this.rows.length - 1] === was,
    };
    this.rows.push(kept);
    this.own = kept;
    this.prune(row.t);
    return kept;
  }

  /** Keeps a stretch a look or a scan swept (waterfall.ts rowFromSweep), seen at `to`; `from` is
   * when the page saw that sweep begin, if it did. A sweep takes in no lines, so it stands for the
   * time the receiver sent none: from its last line before (or `from`) to its first line after (or
   * `to`), never more than SWEEP_MAX_S. Kept once: the same spectrum again (`key`, sweptKey) is
   * dropped (null). */
  sweep(row: Row, key: string, from: number | null, to: number): Kept | null {
    if (this.rows.some((r) => r.swept === key)) return null;
    const start = from ?? to;
    let before: Kept | null = null,
      after: Kept | null = null;
    for (const r of this.rows) {
      if (r.swept) continue;
      if (r.t <= start) before = r;
      else if (from != null && r.t <= to && !after) after = r;
    }
    const t1 = after ? Math.min(to, after.t - after.dur) : to;
    let t0 = from ?? t1 - ROW_S;
    if (before && (from == null || before.t >= from - SWEEP_SLACK_S)) t0 = before.t;
    t0 = Math.max(t0, t1 - SWEEP_MAX_S);
    const kept: Kept = {
      ...row,
      t: t1,
      k: this.next++,
      dur: Math.max(ROW_S, t1 - t0),
      cont: false,
      swept: key,
    };
    this.rows.push(kept);
    this.prune(Math.max(t1, this.newest));
    return kept;
  }

  /** Lets go of rows older than `maxAge` seconds before `now`, and of the oldest past `maxRows`
   * (so no two rows kept share a ring column). */
  prune(now: number): void {
    const cut = now - this.maxAge;
    let drop = 0;
    while (
      drop < this.rows.length &&
      (this.rows.length - drop > this.maxRows || this.rows[drop].t < cut)
    )
      drop++;
    if (drop) this.rows.splice(0, drop);
  }
}

/** Which spectrum a swept stretch is: its edges, its length and its levels, folded together. */
export function sweptKey(s: {
  start_mhz: number;
  stop_mhz: number;
  db: ArrayLike<number>;
}): string {
  let h = 2166136261;
  for (let i = 0; i < s.db.length; i++) h = Math.imul(h ^ (Math.round(s.db[i] * 10) | 0), 16777619);
  return `${s.start_mhz}:${s.stop_mhz}:${s.db.length}:${(h >>> 0).toString(36)}`;
}

/** How rows, in the order kept, are drawn in a lane that shows `view` (lowest and highest MHz,
 * highest at the top) `hd` device px tall, on the time map `tm` (timeMap in scale.ts) at `now`, on
 * a screen of `scale` device pixels to the CSS pixel: each row at its own frequencies, scaled to
 * the lane, and at its own time, `dur` seconds wide up to it (now at the right edge); the recent
 * part a row at a time, older rows that carry on from each other gathered in 16 stretches, each
 * drawn squeezed. Oldest first, so a newer draw lies over an older one. A row outside the view, or
 * older than the time axis reaches, isn't drawn; where no row is, nothing is.
 *
 * Neighbours always meet: a row that carries on from the one before starts where that one ends,
 * worked out the same way, so a stretch reaches back to the newest row of the stretch before; and
 * every left and right edge falls on a whole device pixel, so no column is left half drawn between
 * two draws, whatever the scale (1, 1.25, 1.5, 2). A row that comes to no width there is covered by
 * its neighbours. */
export function blitPlan(
  rows: readonly Pick<Kept, "t" | "k" | "dur" | "cont" | "lo" | "hi">[],
  tm: TimeMap,
  now: number,
  view: Span,
  hd: number,
  scale = 1,
): BlitOp[] {
  const [vlo, vhi] = view;
  if (!rows.length || tm.w <= 0 || !(scale > 0) || !(vhi > vlo) || !(hd > 0)) return [];
  const px = (x: number) => Math.round(x * scale),
    f = hd / (vhi - vlo),
    parts = 16;
  const right = (i: number) => px(tm.x(now - rows[i].t));
  const left = (i: number) =>
    Math.max(0, rows[i].cont && i > 0 ? right(i - 1) : px(tm.x(now - rows[i].t + rows[i].dur)));
  const ops: BlitOp[] = [];
  // the stretch being gathered: its op, the stretch of the time map it is in, its newest row
  let g: { op: BlitOp; part: number; last: number } | null = null;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i],
      b = right(i);
    if (r.hi <= vlo || r.lo >= vhi || b <= 0) {
      g = null;
      continue;
    }
    const xr = tm.x(now - r.t),
      part =
        xr > tm.old
          ? -1
          : Math.min(parts - 1, Math.max(0, Math.floor((xr / Math.max(1e-9, tm.old)) * parts)));
    if (g && part >= 0 && part === g.part && r.cont && g.last === i - 1) {
      g.op.n++;
      g.op.w = b - g.op.x;
      g.last = i;
      continue;
    }
    const op = { k0: r.k, n: 1, x: left(i), w: 0, y: (vhi - r.hi) * f, h: (r.hi - r.lo) * f };
    op.w = b - op.x;
    ops.push(op);
    g = part >= 0 ? { op, part, last: i } : null;
  }
  return ops.filter((o) => o.w > 0);
}

/** The server's time now, as the page reckons it from the rows it gets (they carry the server's
 * clock), so the time axis keeps moving while nothing comes and every lane shares it. */
export class Clock {
  private offset: number | null = null;

  /** A row of time `t` came at `wall` (this page's clock, in seconds): the server's clock is at
   * least that far ahead; a lag that grows is followed slowly, so one late answer doesn't pull the
   * axis back. */
  seen(t: number, wall = Date.now() / 1000) {
    const d = t - wall;
    this.offset =
      this.offset == null || d > this.offset ? d : this.offset + (d - this.offset) * 0.1;
  }

  now(wall = Date.now() / 1000): number {
    return wall + (this.offset ?? 0);
  }
}

/** The page's one clock, and each receiver's history by id, for as long as the page is open: a
 * lane that comes back (another tab, Events and back) shows what was kept. */
export const clock = new Clock();
const kept = new Map<string, History>();

export function historyOf(id: string): History {
  let h = kept.get(id);
  if (!h) kept.set(id, (h = new History()));
  return h;
}

/** Lets go of what every history holds older than the time axis reaches, a receiver with no lane
 * now included. */
export function pruneAll(now: number) {
  for (const h of kept.values()) h.prune(now);
}
