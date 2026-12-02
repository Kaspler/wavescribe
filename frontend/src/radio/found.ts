// Found (GET /api/manage/radio/found, radio/found.py on the server): every place where something
// was found, by itself, with what was learnt about it (`words`, the ladder's few words), whether it
// is on the air, quiet or not seen since, and the places saved by hand to look at later. Here: the
// answer read, each row's state as a label, and the calls (Save, Forget, Check again). A kind of
// radio that stays quiet until hearing it is confirmed shows as the server sends it, never with a
// nudge. Plain functions, so they can be tested.

import { UNLISTED } from "./offers";

export type FoundState = "here" | "active" | "quiet" | "seen" | "ghost" | "saved";

/** One place, as Found lists it. Its `id` is its frequency in Hz. */
export interface FoundRow {
  id: number;
  freq_hz: number;
  mhz: number;
  band: string | null;
  kind: string | null;
  privacy: string;
  /** The ladder's few words ("speech, sounds like French"), else its name; null for none. */
  words: string | null;
  name: string | null;
  state: FoundState;
  new: boolean;
  first_seen: number | null;
  last_seen: number | null;
  last_active: number | null;
  /** The mark it is, where a mark holds it. */
  mark: number | null;
  /** Saved by hand: when, with the name and note given. */
  saved: { t: number; name: string | null; note: string | null } | null;
}

export interface FoundList {
  rows: FoundRow[];
  total: number;
  offset: number;
  limit: number;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" ? (v as Record<string, unknown>) : {};
const STATES: readonly FoundState[] = ["here", "active", "quiet", "seen", "ghost", "saved"];

/** A row as the server sends it, or null where it can't be read. */
export function foundRowOf(v: unknown): FoundRow | null {
  const o = obj(v),
    f = num(o.freq_hz) ?? num(o.id);
  if (f == null) return null;
  const s = o.saved && typeof o.saved === "object" ? obj(o.saved) : null;
  return {
    id: num(o.id) ?? f,
    freq_hz: f,
    mhz: f / 1e6,
    band: str(o.band),
    kind: str(o.kind),
    privacy: str(o.privacy) ?? UNLISTED,
    words: str(o.words),
    name: str(o.name),
    state: STATES.includes(o.state as FoundState) ? (o.state as FoundState) : "seen",
    new: o.new === true,
    first_seen: num(o.first_seen),
    last_seen: num(o.last_seen),
    last_active: num(o.last_active),
    mark: num(o.mark),
    saved: s ? { t: num(s.t) ?? 0, name: str(s.name), note: str(s.note) } : null,
  };
}

/** Found's answer, newest first as sent; null where it can't be read. */
export function foundListOf(v: unknown): FoundList | null {
  const o = obj(v);
  if (!Array.isArray(o.found)) return null;
  const rows = o.found.map(foundRowOf).filter((r): r is FoundRow => !!r);
  return {
    rows,
    total: num(o.total) ?? rows.length,
    offset: num(o.offset) ?? 0,
    limit: num(o.limit) ?? rows.length,
  };
}

/** A row's state as its label: "on the air", "quiet", "not seen since 14:02", "saved by you"; a
 * place found and saved too says both. `at` writes a time. */
export function foundState(r: FoundRow, at: (t: number) => string): string {
  const base =
    r.state === "here" || r.state === "active"
      ? "on the air"
      : r.state === "quiet"
        ? "quiet"
        : r.state === "saved"
          ? "saved by you"
          : r.last_seen != null
            ? `not seen since ${at(r.last_seen)}`
            : "not seen just now";
  return r.saved && r.state !== "saved" ? `${base} · saved by you` : base;
}

/** What a row is called: the name given (saved, or yours), else its words, else nothing (the
 * frequency then says it). */
export const foundName = (r: FoundRow): string | null => r.saved?.name ?? r.name ?? r.words;

/** The bands the rows are in, in the order first met, for the band filter. */
export const foundBands = (rows: readonly FoundRow[]): string[] => [
  ...new Set(rows.map((r) => r.band).filter((b): b is string => !!b)),
];

/** Found's path: a band only, and how many from where. */
export const foundPath = (band: string | null = null, limit = 200, offset = 0) =>
  `/radio/found?limit=${limit}&offset=${offset}${band ? `&band=${encodeURIComponent(band)}` : ""}`;

type Call = (method: "GET" | "POST" | "DELETE", path: string, body?: unknown) => Promise<unknown>;

/** Found's calls, through the page's own request (data.ts foundCalls). */
export const foundApi = (call: Call) => ({
  list: async (band: string | null = null): Promise<FoundList | null> =>
    foundListOf(await call("GET", foundPath(band))),
  /** Saves a place by hand to look at later, with a name if given: nothing listens to it. */
  save: async (mhz: number, name?: string | null, note?: string | null): Promise<FoundRow | null> =>
    foundRowOf(
      obj(
        await call("POST", "/radio/found", {
          mhz,
          ...(name?.trim() ? { name: name.trim() } : {}),
          ...(note?.trim() ? { note: note.trim() } : {}),
        }),
      ).saved,
    ),
  /** Forgets a place: its mark until it is on the air again, what scans found there, and that it was saved. */
  forget: async (id: number): Promise<void> => {
    await call("DELETE", `/radio/found/${id}`);
  },
  /** Looks again at these places only (the walk, over the windows that hold them); the server
   * answers with the look itself, not wrapped as POST /radio/look's is. */
  check: async (ids: readonly number[], receivers?: readonly string[]): Promise<unknown> =>
    call("POST", "/radio/found/check", {
      ids,
      ...(receivers?.length ? { receivers } : {}),
    }),
});
