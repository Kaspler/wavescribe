// What the page knows of stations' paused translation and of the requests to translate their lines
// afterwards, on the Wavescribe machine (lib/later.ts has the words). Pauses come with every
// status; a pause that ends is remembered here, so its station's column can offer its untranslated
// lines. Requests are asked for when a column or a chip needs them, and every 2 s while one runs;
// the lines it translated are read again from the store and shown translated where they are, since
// no event carries a translation made afterwards.
import { useEffect, useRef } from "react";
import {
  type LaterRequest,
  type Paused,
  type Resumed,
  isEnded,
  laterOf,
  newlyTranslated,
  trackPauses,
  translatedIn,
} from "../lib/later";
import { S, refreshLines } from "../lib/live";
import { emit, on, useTopics } from "../lib/store";
import type { Utterance } from "../lib/types";
import { v1 } from "../lib/http";

const POLL_MS = 2000;

export const LT: {
  requests: LaterRequest[];
  paused: Record<string, Paused>;
  resumed: Record<string, Resumed>;
  /** Ended requests put away on this page. */
  dismissed: Set<string>;
} = { requests: [], paused: {}, resumed: {}, dismissed: new Set() };

const shown = new Map<string, Set<number>>(); // per request, the lines already read again
let timer = 0;
let asking: Promise<void> | null = null;

on("status", () => {
  const next = trackPauses(
    LT.paused,
    S.live as Record<string, { translation_paused?: unknown }>,
    LT.resumed,
    Date.now() / 1000,
  );
  const changed =
    JSON.stringify(next) !== JSON.stringify({ paused: LT.paused, resumed: LT.resumed });
  LT.paused = next.paused;
  LT.resumed = next.resumed;
  if (changed) emit("later");
});

/** The request shown for a station: the newest not put away. */
export function requestFor(station: string): LaterRequest | null {
  for (let i = LT.requests.length - 1; i >= 0; i--) {
    const r = LT.requests[i];
    if (r.station === station && !LT.dismissed.has(r.id)) return r;
  }
  return null;
}

function take(list: unknown) {
  if (!Array.isArray(list)) return;
  LT.requests = list.map(laterOf).filter((r): r is LaterRequest => r !== null);
  for (const r of LT.requests) showTranslated(r);
  emit("later");
  clearTimeout(timer);
  if (LT.requests.some((r) => !isEnded(r)))
    timer = window.setTimeout(() => void loadLater(), POLL_MS);
}

/** Lines a request translated since last looked at, read again where they are loaded. */
function showTranslated(r: LaterRequest) {
  const { fresh, seen } = newlyTranslated(shown.get(r.id) ?? new Set(), r.translated);
  shown.set(r.id, seen);
  if (!fresh.length) return;
  void refreshLines(r.station, fresh).catch(() => {});
  justTranslated.set(r.station, new Set(fresh));
  emit(`later:${r.station}`);
}

/** Per station, the lines translated afterwards that came last. */
const justTranslated = new Map<string, Set<number>>();

/** Calls `reload` when a line of `lines`, a window of older lines of `station` that isn't kept
 * with the live ones, has just been translated afterwards. */
export function useLaterIn(
  station: string,
  lines: readonly Utterance[] | null,
  reload: () => void,
) {
  const v = useTopics(`later:${station}`);
  const at = useRef(v); // what came before the window opened is already in it
  useEffect(() => {
    if (v !== at.current && translatedIn(lines, justTranslated.get(station))) reload();
  }, [v]);
}

/** Asks for the requests, once at a time; nothing on another device. */
export function loadLater(): Promise<void> {
  if (!S.manage) return Promise.resolve();
  asking ??= v1("GET", "/api/v1/translate-later")
    .then((v) => take(v.requests))
    .catch(() => {})
    .finally(() => {
      asking = null;
    });
  return asking;
}

/** Asks for a station's untranslated lines of the last 24 hours to be translated; a refusal
 * throws the server's ApiError, with its code. */
export async function startLater(station: string): Promise<LaterRequest | null> {
  const v = await v1("POST", "/api/v1/stations/{id}/translate-later", { params: { id: station } });
  const r = laterOf(v.request);
  delete LT.resumed[station];
  if (r) LT.requests = [...LT.requests.filter((x) => x.id !== r.id), r];
  emit("later");
  await loadLater();
  return r;
}

/** Stops a request: the line under way finishes, no other starts. */
export async function stopLater(id: string): Promise<void> {
  const v = await v1("DELETE", "/api/v1/translate-later/{id}", { params: { id } });
  const r = laterOf(v.request);
  if (r) LT.requests = LT.requests.map((x) => (x.id === r.id ? r : x));
  emit("later");
  await loadLater();
}

/** Puts away what a station's column says about its translation: an ended request, and the
 * offer after a pause. */
export function dismissLater(station: string) {
  for (const r of LT.requests) if (r.station === station && isEnded(r)) LT.dismissed.add(r.id);
  delete LT.resumed[station];
  emit("later");
}
