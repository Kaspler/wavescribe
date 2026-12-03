// Earlier's moments and words (shell/Earlier.tsx): the days the shown stations have text on, a
// day's name, the parts of a day, the moment a day and a time of day make, the moment Earlier
// opens on, and how long text and sound are kept. Plain functions of their inputs, in the
// browser's own time zone, so they can be tested without a page.
import { audioDaysOf, type Retention, textDaysOf } from "../lib/retention";

/** A day a station has text on, as GET /api/v1/utterances/days gives it: "YYYY-MM-DD" in the reader's
 * time zone, and the first and last line's time that day (seconds since 1970). */
export interface Day {
  date: string;
  first: number;
  last: number;
}

/** The days any of the shown stations has text on, newest first, each spanning from the first
 * line of any of them to the last. */
export function mergeDays(lists: Day[][]): Day[] {
  const by = new Map<string, Day>();
  for (const list of lists) {
    for (const d of list) {
      const had = by.get(d.date);
      by.set(
        d.date,
        had
          ? { date: d.date, first: Math.min(had.first, d.first), last: Math.max(had.last, d.last) }
          : { ...d },
      );
    }
  }
  return [...by.values()].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "2026-11-27" for a moment, in this browser's time zone. */
export function dateOf(t: number): string {
  const d = new Date(t * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Minutes since that day's midnight, for a moment. */
export function minutesOf(t: number): number {
  const d = new Date(t * 1000);
  return d.getHours() * 60 + d.getMinutes();
}

/** The moment a day and a time of day make (seconds since 1970), in this browser's time zone. */
export function momentOf(date: string, minutes: number): number {
  const [y, m, d] = date.split("-").map(Number);
  return Math.round(new Date(y, m - 1, d, Math.floor(minutes / 60), minutes % 60).getTime() / 1000);
}

/** "Today", "Yesterday", else "Wed 26 Nov". */
export function dayWords(date: string, now: number): string {
  if (date === dateOf(now)) return "Today";
  if (date === dateOf(momentOf(dateOf(now), 0) - 3600)) return "Yesterday";
  const [y, m, d] = date.split("-").map(Number);
  return new Date(y, m - 1, d)
    .toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })
    .replace(",", "");
}

/** The parts of a day, each a time to go to; the part a time of day falls in is the one lit. */
export const PARTS: { name: string; at: number; from: number; to: number }[] = [
  { name: "Morning", at: 8 * 60, from: 5 * 60, to: 12 * 60 },
  { name: "Afternoon", at: 14 * 60, from: 12 * 60, to: 17 * 60 },
  { name: "Evening", at: 19 * 60, from: 17 * 60, to: 22 * 60 },
  { name: "Night", at: 23 * 60, from: 22 * 60, to: 29 * 60 },
];
export function partOf(minutes: number): string {
  const m = minutes < 5 * 60 ? minutes + 24 * 60 : minutes;
  return PARTS.find((p) => m >= p.from && m < p.to)?.name ?? "Night";
}

/** "18:30" for minutes since midnight. */
export const clockOf = (minutes: number) =>
  `${pad(Math.floor(minutes / 60) % 24)}:${pad(minutes % 60)}`;

/** Minutes since midnight for "18:30", or null for anything else. */
export function minutesFrom(text: string): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(text.trim());
  if (!m) return null;
  const h = Number(m[1]),
    min = Number(m[2]);
  return h < 24 && min < 60 ? h * 60 + min : null;
}

/** Where Earlier opens: an hour ago when there is text today, else the end of the newest day
 * with text; an hour ago too when nothing is known of the days yet. */
export function openingMoment(days: Day[], now: number): number {
  const newest = days[0];
  if (!newest) return now - 3600;
  if (newest.date === dateOf(now)) return Math.max(newest.first, Math.min(now - 3600, newest.last));
  return newest.last;
}

/** How long text and sound are kept, as Settings → Storage holds them (`store.retention`,
 * lib/retention.ts): text_days "keep" keeps text with no age limit; audio_days "never" or null
 * (none recorded on this run) keeps no sound; audio_max_gb caps the sound kept. Null when the
 * page doesn't know (another device). */
export function keptWords(r: Partial<Retention> | null | undefined): string | null {
  if (!r || r.text_days == null) return null;
  const n = (x: number) => +x.toFixed(1);
  const t = textDaysOf(r),
    a = audioDaysOf(r);
  const text = t
    ? `Text is kept ${n(t)} ${t === 1 ? "day" : "days"}`
    : "Text is kept with no age limit";
  if (r.recording === false || !a)
    return `${text}; the sound of speech isn't kept, so lines don't play.`;
  const cap =
    r.audio_max_gb && r.audio_max_gb > 0 ? `, or until it fills ${n(r.audio_max_gb)} GB` : "";
  return `${text}; the sound of speech ${n(a)} ${a === 1 ? "day" : "days"}${cap}.`;
}
