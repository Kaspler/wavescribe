// The Radio screen's hooks: asking the server again and again while the page is visible, knowing
// an element's size, and holding the receivers' troubles; and the focus once something shows.
import { useCallback, useEffect, useRef, useState } from "react";
import type { RadioReceiver } from "./data";
import { OPENING_MS, troubleNews, type Troubles, troublesOf } from "./trouble";
import {
  type Covering,
  coverReturns,
  hearingNothing,
  hearsNothingNews,
  troubleBack,
  troubleSentence,
} from "./words";

/** The focus on `sel` once it is on the page (what was chosen or changed shows on a later
 * render: a few frames are waited for), else on `fallback`. */
export function focusSoon(sel: string, fallback?: string, frames = 60) {
  const el = document.querySelector<HTMLElement>(sel);
  if (el) el.focus();
  else if (frames > 0) requestAnimationFrame(() => focusSoon(sel, fallback, frames - 1));
  else if (fallback) document.querySelector<HTMLElement>(fallback)?.focus();
}

/** Loads with `fn`, then again every `ms` while the page is visible (straight away when it shows
 * again); never two at once. Keeps the last good answer; `error` is the last failure's message,
 * cleared by the next success. An answer `same` as the last keeps the last one, so nothing that
 * reads it draws again. `reload()` asks now and settles once an answer asked for after the call
 * is in: one already on its way may have left before a change, so one more follows it, a single
 * one however many reloads are asked meanwhile. */
export function usePoll<T>(
  fn: () => Promise<T>,
  ms: number,
  on = true,
  same?: (a: T, b: T) => boolean,
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ask = useRef(fn);
  ask.current = fn;
  const alike = useRef(same);
  alike.current = same;
  const busy = useRef<Promise<void> | null>(null);
  const after = useRef<Promise<void> | null>(null);
  const alive = useRef(true);
  // the timer's and the wake's ask: an answer already on its way is as fresh as they need
  const poll = useCallback(() => {
    if (busy.current) return busy.current;
    busy.current = (async () => {
      try {
        const d = await ask.current();
        if (alive.current) {
          setData((was) => (was != null && alike.current?.(was, d) ? was : d));
          setError(null);
        }
      } catch (e) {
        if (alive.current) setError((e as Error).message);
      } finally {
        busy.current = null;
      }
    })();
    return busy.current;
  }, []);
  const reload = useCallback(() => {
    const flying = busy.current;
    if (!flying) return poll();
    after.current ??= flying.then(() => {
      after.current = null;
      return poll();
    });
    return after.current;
  }, [poll]);
  useEffect(() => {
    alive.current = true;
    if (!on)
      return () => {
        alive.current = false;
      };
    poll();
    const id = setInterval(() => {
      if (!document.hidden) poll();
    }, ms);
    const wake = () => {
      if (!document.hidden) poll();
    };
    document.addEventListener("visibilitychange", wake);
    return () => {
      alive.current = false;
      clearInterval(id);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [ms, on, poll]);
  return { data, error, reload };
}

/** The time in seconds, read again every `ms` while the page is visible: for what changes with
 * time alone (a New that ends, a ghost that fades), without drawing more often than that. */
export function useClock(ms: number): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const tick = () => {
      if (!document.hidden) setNow(Date.now() / 1000);
    };
    const id = setInterval(tick, ms);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [ms]);
  return now;
}

/** An element's size in CSS px, following it as it changes. */
export function useSize<E extends HTMLElement>(): [
  React.RefObject<E | null>,
  { w: number; h: number },
] {
  const ref = useRef<E>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      const w = Math.round(e.contentRect.width),
        h = Math.round(e.contentRect.height);
      setSize((s) => (s.w === w && s.h === h ? s : { w, h }));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size];
}

/** Whether the window is at least `px` wide. */
export function useWide(px: number): boolean {
  const q = `(min-width: ${px}px)`;
  const [wide, setWide] = useState(() => matchMedia(q).matches);
  useEffect(() => {
    const m = matchMedia(q),
      on = () => setWide(m.matches);
    m.addEventListener("change", on);
    on();
    return () => m.removeEventListener("change", on);
  }, [q]);
  return wide;
}

/** The receivers' troubles as each radio view says them (trouble.ts). `news` is what a screen
 * reader is told as they change, once as a receiver goes into trouble and once as it is back;
 * nothing is told of the troubles found as the page opens (OPENING_MS): its chips say them. */
export function useTroubles(receivers: readonly RadioReceiver[] | undefined) {
  const held = useRef<Troubles>({});
  const opened = useRef<number | null>(null);
  const [troubles, setTroubles] = useState<Troubles>({});
  const [news, setNews] = useState<{ n: number; text: string } | null>(null);
  useEffect(() => {
    if (!receivers) return;
    opened.current ??= Date.now();
    const was = held.current,
      now = troublesOf(was, receivers);
    if (now === was) return;
    held.current = now;
    setTroubles(now);
    const told = Date.now() - opened.current >= OPENING_MS;
    const text = told
      ? troubleNews(
          was,
          now,
          receivers.map((r) => r.id),
          troubleSentence,
          troubleBack,
        )
      : "";
    if (text) setNews((n) => ({ n: (n?.n ?? 0) + 1, text }));
  }, [receivers]);
  return { troubles, news };
}

/** The receivers that hear nothing (words.ts: not those in trouble), and what a screen reader is
 * told: each one's sentence once as it appears, nothing as it goes, nothing for those already so
 * as the page opens (OPENING_MS): their chips say it. */
export function useHearsNothing(
  receivers: readonly RadioReceiver[] | undefined,
  troubles: Troubles,
) {
  const ids = hearingNothing(receivers ?? [], (id) => !!troubles[id]);
  const key = ids.join(" ");
  const was = useRef<string[]>([]);
  const opened = useRef<number | null>(null);
  const [news, setNews] = useState<{ n: number; text: string } | null>(null);
  useEffect(() => {
    if (!receivers) return;
    opened.current ??= Date.now();
    const now = key ? key.split(" ") : [],
      before = was.current;
    was.current = now;
    const text = Date.now() - opened.current >= OPENING_MS ? hearsNothingNews(before, now) : "";
    if (text) setNews((n) => ({ n: (n?.n ?? 0) + 1, text }));
  }, [key, receivers]);
  return { ids: new Set(ids), news };
}

/** How long after the page moved a receiver a cover ending there is the person's doing. */
export const OWN_MOVE_MS = 15000;

/** What a screen reader is told as a receiver sent to cover goes back where it was by itself
 * ("B went back to 446.1 MHz."): once, as the radio view shows it there with no cover; nothing
 * for a move of the person's (`mine`), nor for the covers already there as the page opens. */
export function useCoverReturns(
  receivers: readonly RadioReceiver[] | undefined,
  mine?: (id: string) => boolean,
) {
  const was = useRef<Record<string, Covering | null> | null>(null);
  const [news, setNews] = useState<{ n: number; text: string } | null>(null);
  useEffect(() => {
    if (!receivers) return;
    const before = was.current;
    was.current = Object.fromEntries(receivers.map((rx) => [rx.id, rx.covering ?? null]));
    const text = before ? coverReturns(before, receivers, mine) : "";
    if (text) setNews((n) => ({ n: (n?.n ?? 0) + 1, text }));
  }, [receivers]);
  return news;
}
