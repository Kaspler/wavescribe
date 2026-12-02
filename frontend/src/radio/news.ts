// What a sweep or a look just found, from the marks' `news` (oldest first): one line under the
// receiver's lane for a few seconds ("New: a wide signal at 97.4", "Back on the air: Valley FM",
// "Not seen just now: Hill Country, looking again (1 of 3)", "Checked: 5 still on the air"), told
// to a screen reader too, and the look's own counts ("found 3 · still there 5 · not seen 1").
// A kind of radio that stays quiet until hearing it is confirmed (walkie-talkies, by default) is
// never named here: found or seen again, it only counts as still there. Plain functions, so they
// can be tested.
import type { Mark } from "./marks";

/** One entry of the marks' `news`: what one sweep (or a look's stretch) found in its window. */
export interface MarkNews {
  by: "sweep" | "look";
  receiver: string;
  lo_hz: number;
  hi_hz: number;
  t: number;
  /** Places never found before, by mark id. */
  new: number[];
  /** Back on the air after it was not seen. */
  back: number[];
  /** Seen again where it was. */
  still: number[];
  /** Not seen this time: looked for again, up to the server's `ghost_looks`. */
  not_seen: number[];
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const ids = (v: unknown): number[] =>
  Array.isArray(v)
    ? v.filter((x): x is number => typeof x === "number" && Number.isInteger(x))
    : [];

/** The marks' `news`, as the page keeps it, oldest first; anything malformed is left out. */
export function newsListOf(v: unknown): MarkNews[] {
  const out: MarkNews[] = [];
  for (const x of Array.isArray(v) ? v : []) {
    const o = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
    const lo = num(o.lo_hz),
      hi = num(o.hi_hz),
      t = num(o.t);
    if (
      (typeof o.receiver !== "string" && typeof o.receiver !== "number") ||
      lo == null ||
      hi == null ||
      t == null
    )
      continue;
    out.push({
      by: o.by === "look" ? "look" : "sweep",
      receiver: String(o.receiver),
      lo_hz: lo,
      hi_hz: hi,
      t,
      new: ids(o.new),
      back: ids(o.back),
      still: ids(o.still),
      not_seen: ids(o.not_seen),
    });
  }
  return out.sort((a, b) => a.t - b.t);
}

/** How long a lane's line stays, in ms. */
export const NEWS_HOLD_MS = 7000;

export type NewsKind = "new" | "back" | "gone" | "still";

/** A lane's line: what it says, which kind of news leads it (its sound), and when. */
export interface LaneNews {
  receiver: string;
  kind: NewsKind;
  text: string;
  t: number;
}

/** How the line names a mark: its name, else what it is and where ("a wide signal at 97.4"). */
export const findName = (m: Mark, fmt: (mhz: number) => string) =>
  m.name || `a ${m.kind === "wide" ? "wide" : "narrow"} signal at ${fmt(m.mhz)}`;

const more = (n: number) => (n > 0 ? ` and ${n} more` : "");

/** The one line an entry says under its receiver's lane, the most telling first: new places, then
 * ones back on the air, ones not seen just now, and last how many are still there; null where it
 * found nothing to say. `quiet`: a kind never named (counted as still there when it was seen). */
export function laneNews(
  n: MarkNews,
  byId: (id: number) => Mark | undefined,
  fmt: (mhz: number) => string,
  ghostLooks: number,
  quiet: (m: Mark) => boolean,
): LaneNews | null {
  const named = (list: number[]) => list.map(byId).filter((m): m is Mark => !!m && !quiet(m));
  const fresh = named(n.new),
    back = named(n.back),
    gone = named(n.not_seen);
  // one not seen this time isn't on the air: it isn't counted at all
  const hushed = [...n.new, ...n.back].map(byId).filter((m) => !!m && quiet(m)).length;
  const still = n.still.length + hushed;
  const line = (kind: NewsKind, text: string): LaneNews => ({
    receiver: n.receiver,
    kind,
    text,
    t: n.t,
  });
  if (fresh.length) return line("new", `New: ${findName(fresh[0], fmt)}${more(fresh.length - 1)}`);
  if (back.length)
    return line("back", `Back on the air: ${findName(back[0], fmt)}${more(back.length - 1)}`);
  if (gone.length) {
    const m = gone[0],
      k = Math.max(1, Math.min(ghostLooks, m.misses ?? 1));
    return line(
      "gone",
      `Not seen just now: ${findName(m, fmt)}, looking again (${k} of ${ghostLooks})${more(gone.length - 1)}`,
    );
  }
  return still ? line("still", `Checked: ${still} still on the air`) : null;
}

/** What a look found, counted from the sweeps of its stretches since it started (`started`, in
 * seconds; `runs`, its stretches in Hz): new places, still there, not seen. */
export function lookCounts(
  news: readonly MarkNews[],
  started: number,
  runs: readonly { lo_hz: number; hi_hz: number }[],
): { found: number; still: number; notSeen: number } {
  const c = { found: 0, still: 0, notSeen: 0 };
  for (const n of news) {
    if (
      n.by !== "sweep" ||
      n.t < started ||
      !runs.some((r) => Math.abs(r.lo_hz - n.lo_hz) < 1000 && Math.abs(r.hi_hz - n.hi_hz) < 1000)
    )
      continue;
    c.found += n.new.length;
    c.still += n.still.length + n.back.length;
    c.notSeen += n.not_seen.length;
  }
  return c;
}

/** The look's counts as its line says them ("found 3 · still there 5 · not seen 1"); empty where
 * it has found nothing yet. */
export function countsWords(c: { found: number; still: number; notSeen: number }): string {
  return [
    c.found ? `found ${c.found}` : null,
    c.still ? `still there ${c.still}` : null,
    c.notSeen ? `not seen ${c.notSeen}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The entries after `since` (a time in seconds), oldest first: what the page hasn't said yet. */
export const newsAfter = (news: readonly MarkNews[], since: number) =>
  news.filter((n) => n.t > since);
