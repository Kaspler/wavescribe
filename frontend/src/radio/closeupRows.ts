// A close-up's fine rows (GET /api/v1/receivers/{id}/closeup): the server's rows, in its
// waterfall's form, read as the waterfall's are (waterfall.ts fallOf), and kept while the close-up
// is open: by time, each once, at most ten minutes or 2 MB, nothing once it folds; asked once a
// second while the page is visible, and drawn over the lane's coarser picture (Fine.tsx). Pure but
// for the hook, so it can be tested without a page.
import { useEffect, useState } from "react";
import { v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { type TimeMap } from "./scale";
import { type Row, fallOf, levelAt } from "./waterfall";

/** How long one fine row stands for, in seconds: the server averages each over half a second, up
 * to its time. */
export const FINE_ROW_S = 0.5;

/** The fine row that covers time `t` (rows oldest first), or null where none does. */
function fineAt(rows: readonly Row[], t: number): Row | null {
  let a = 0,
    b = rows.length;
  while (a < b) {
    const m = (a + b) >> 1;
    if (rows[m].t < t) a = m + 1;
    else b = m;
  }
  const r = rows[a];
  return r && r.t - FINE_ROW_S <= t ? r : null;
}

/** A close-up's fine rows as a picture over its lane: `wd` × `hd` device px (`s` a CSS px) showing
 * `part` (highest at the top), each column at its time on the lane's axis `tm` from `now`, in the
 * waterfall's colours (`lut`); clear wherever no fine row covers it or a row has no value, so the
 * coarse waterfall shows through. `start` is the CSS x where the fine rows begin, null with none. */
export function finePicture(
  rows: readonly Row[],
  tm: TimeMap,
  now: number,
  part: Part,
  wd: number,
  hd: number,
  s: number,
  lut: Uint8ClampedArray,
): { data: Uint8ClampedArray<ArrayBuffer>; start: number | null } {
  const data = new Uint8ClampedArray(Math.max(0, wd * hd * 4));
  if (!rows.length) return { data, start: null };
  const start = tm.x(now - (rows[0].t - FINE_ROW_S));
  for (let x = Math.max(0, Math.floor(start * s)); x < wd; x++) {
    const row = fineAt(rows, now - tm.age((x + 0.5) / s));
    if (!row) continue;
    for (let y = 0; y < hd; y++) {
      const v = levelAt(row, part.hi - ((y + 0.5) / hd) * (part.hi - part.lo));
      if (v == null) continue;
      const o = (y * wd + x) * 4,
        q = Math.round(v) * 3;
      data[o] = lut[q];
      data[o + 1] = lut[q + 1];
      data[o + 2] = lut[q + 2];
      data[o + 3] = 255;
    }
  }
  return { data, start };
}

/** How much of a close-up is kept while it is open: ten minutes of rows, and never more than 2 MB
 * of them however fine they are. */
export const CLOSEUP_KEEP = { seconds: 600, bytes: 2 * 1024 * 1024 } as const;

/** A close-up answer's rows, oldest first, as a waterfall's (255 is no value). The answer says
 * the part's edges (`lo_hz`, `hi_hz`); its middle stands for the receiver's place where the
 * answer leaves that out. */
export function closeupFall(v: unknown): { rows: Row[] } {
  const o = v && typeof v === "object" ? v : {};
  const lo = Reflect.get(o, "lo_hz"),
    hi = Reflect.get(o, "hi_hz");
  const centre =
    Reflect.get(o, "center_hz") ??
    (typeof lo === "number" && typeof hi === "number" ? (lo + hi) / 2 : null);
  return { rows: fallOf({ ...o, center_hz: centre, moved_at: null }).rows };
}

const sizeOf = (r: Row) => r.level.length + (r.none?.length ?? 0);

/** The rows of one open close-up: added as they come (a row already held is not added again), the
 * oldest let go past CLOSEUP_KEEP; `since` is the last row's time, for the next ask. */
export class CloseupRows {
  rows: Row[] = [];
  bytes = 0;

  get since(): number | null {
    return this.rows.length ? this.rows[this.rows.length - 1].t : null;
  }

  add(rows: readonly Row[]) {
    for (const r of rows) {
      const last = this.since;
      if (last != null && r.t <= last) continue;
      this.rows.push(r);
      this.bytes += sizeOf(r);
    }
    const newest = this.since;
    if (newest == null) return;
    let drop = 0;
    while (
      drop < this.rows.length - 1 &&
      (this.rows[drop].t < newest - CLOSEUP_KEEP.seconds || this.bytes > CLOSEUP_KEEP.bytes)
    )
      this.bytes -= sizeOf(this.rows[drop++]);
    if (drop) this.rows = this.rows.slice(drop);
  }

  clear() {
    this.rows = [];
    this.bytes = 0;
  }
}

/** How often an open close-up is asked for its new rows, in ms: the server keeps working one out
 * for 3 s after the last ask, and averages each row over half a second. */
export const CLOSEUP_MS = 1000;

/** How often a refused close-up is asked again, in ms: slowly, until what it waited for is there
 * (a station started on the receiver, the kind of radio allowed). */
export const CLOSEUP_REFUSED_MS = 10_000;

/** A part of a receiver's window, in MHz. */
export interface Part {
  lo: number;
  hi: number;
}

/** What a close-up asks with: the receiver and the query of GET /api/v1/receivers/{id}/closeup. */
export type CloseupGet = (
  rx: string,
  query: { lo: number; hi: number; bins: number; since?: number },
) => Promise<unknown>;

/** The slots a line is asked in: the lane's height in device pixels, within the route's 64 to 1024. */
const binsFor = (h: number) => Math.max(64, Math.min(1024, Math.floor(h)));

/** One open close-up: receiver `rx`, part `part`, `bins` slots a line (the lane's height in device
 * pixels, frequency running up it; binsFor). Each ask goes on from the last row held; a hidden
 * page, or a close-up folded, asks nothing, and folding lets every row go. A new height (resize)
 * keeps the rows: each is read at its own length (waterfall.ts levelAt). Refused (refusedBy), it
 * keeps the server's words and asks again only every CLOSEUP_REFUSED_MS, until an answer clears
 * them. */
export class CloseupLook {
  readonly kept = new CloseupRows();
  readonly rx: string;
  readonly part: Part;
  bins: number;
  refused: string | null = null;
  private refusedAt = 0;
  private folded = false;

  constructor(rx: string, part: Part, bins: number) {
    this.rx = rx;
    this.part = part;
    this.bins = binsFor(bins);
  }

  resize(h: number) {
    this.bins = binsFor(h);
  }

  /** Asks for the rows since the last one, at `now` (ms); false where nothing was asked. */
  async ask(rowsOf: CloseupGet, hidden = false, now = Date.now()): Promise<boolean> {
    if (this.folded || hidden) return false;
    if (this.refused != null && now - this.refusedAt < CLOSEUP_REFUSED_MS) return false;
    const since = this.kept.since;
    const query = { lo: this.part.lo, hi: this.part.hi, bins: this.bins };
    const answer = await rowsOf(this.rx, { ...query, ...(since != null ? { since } : {}) }).catch(
      (e: unknown) => {
        this.refused = refusedBy(e);
        this.refusedAt = now;
        throw e;
      },
    );
    this.refused = null;
    if (!this.folded) this.kept.add(closeupFall(answer).rows);
    return true;
  }

  fold() {
    this.folded = true;
    this.kept.clear();
  }
}

/** A refusal that stands until the part or the receiver changes, in the server's words: nothing
 * running there, outside its window (409), or a kind not given (403). Null for a failure on the
 * way, which the next ask may get past. */
const refusedBy = (e: unknown): string | null =>
  e instanceof Error && "status" in e && (e.status === 409 || e.status === 403) ? e.message : null;

const v1Closeup: CloseupGet = (rx, query) =>
  v1("GET", "/api/v1/receivers/{id}/closeup", { params: { id: rx }, query });

/** The close-up of `part` of receiver `rx`'s window while it is open (both given), asked every
 * CLOSEUP_MS while the page is visible (usePoll); another part, or none, folds the one before.
 * `error` is the server's words for a refusal (nothing running there, outside its window…),
 * after which it asks only now and then, or for a failure on the way. */
export function useCloseup(
  rx: string | null,
  part: Part | null,
  bins: number,
): { look: CloseupLook | null; error: string | null } {
  const key = rx && part ? `${rx}|${part.lo}|${part.hi}` : null;
  const [look, setLook] = useState<CloseupLook | null>(null);
  useEffect(() => {
    if (!rx || !part) return setLook(null);
    const l = new CloseupLook(rx, part, bins);
    setLook(l);
    return () => l.fold();
  }, [key]);
  useEffect(() => look?.resize(bins), [look, bins]);
  const { error } = usePoll(
    async () => (look && (await look.ask(v1Closeup, document.hidden)) ? look.kept.since : null),
    CLOSEUP_MS,
    { on: !!look, key: look },
  );
  return { look, error: look?.refused ?? error };
}
