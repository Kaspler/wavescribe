// Server data in a view, all held one way: `usePoll`. It asks with `fn`, keeps the last good
// answer, and asks again now and then while the page is visible, or only when asked.
import { type SetStateAction, useCallback, useEffect, useRef, useState } from "react";

export type PollOptions<T> = {
  /** False: nothing is asked for (a view folded away, a scan not running). */
  on?: boolean;
  /** An answer `same` as the last keeps the last one, so nothing that reads it draws again. */
  same?: (a: T, b: T) => boolean;
  /** What `fn` asks about: when it changes the data is asked for again, and an answer for the
   * one before is let go, however late it comes. */
  key?: unknown;
};

/** Loads with `fn`, then again every `every` ms while the page is visible (straight away when it
 * shows again): null asks only when told to, and a function works it out from the answer held
 * (often while a download runs). Never two at once. Keeps the last good answer; `error` is the
 * last failure's message, cleared by the next success. `reload()` asks now and settles once an
 * answer asked for after the call is in: one already on its way may have left before a change, so
 * one more follows it, a single one however many reloads are asked meanwhile. `setData` puts in
 * place a view the page already has (what a save answered); an answer asked before it is let go. */
export function usePoll<T>(
  fn: () => Promise<T>,
  every: number | null | ((data: T | null) => number | null),
  { on = true, same, key }: PollOptions<T> = {},
) {
  const [data, setLoaded] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ms = typeof every === "function" ? every(data) : every;
  const ask = useRef(fn);
  ask.current = fn;
  const alike = useRef(same);
  alike.current = same;
  // Each answer is for the inputs and the view it was asked under: a new key or `setData` moves
  // `era` on, and what was asked before is then let go.
  const era = useRef(0);
  const busy = useRef<{ era: number; done: Promise<void> } | null>(null);
  const after = useRef<Promise<void> | null>(null);
  const alive = useRef(true);
  // the timer's and the wake's ask: an answer already on its way is as fresh as they need
  const poll = useCallback(() => {
    const now = era.current;
    if (busy.current?.era === now) return busy.current.done;
    // on its way from now: an answer, or a failure, lets it go only if nothing newer took its place
    const job = { era: now, done: Promise.resolve() };
    busy.current = job;
    job.done = (async () => {
      try {
        const d = await ask.current();
        if (alive.current && era.current === now) {
          setLoaded((was) => (was != null && alike.current?.(was, d) ? was : d));
          setError(null);
        }
      } catch (e) {
        if (alive.current && era.current === now) setError((e as Error).message);
      } finally {
        if (busy.current === job) busy.current = null;
      }
    })();
    return job.done;
  }, []);
  const reload = useCallback(() => {
    const flying = busy.current?.era === era.current ? busy.current.done : null;
    if (!flying) return poll();
    after.current ??= flying.then(() => {
      after.current = null;
      return poll();
    });
    return after.current;
  }, [poll]);
  const setData = useCallback((d: SetStateAction<T | null>) => {
    era.current++;
    setLoaded(d);
  }, []);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  // asked at once when it opens, is switched on, or asks about something else
  const asked = useRef(key);
  useEffect(() => {
    if (!Object.is(asked.current, key)) {
      asked.current = key;
      era.current++;
    }
    if (on) poll();
  }, [on, key, poll]);
  // then at its pace; a new pace (one the answer asked for) waits its turn, not asking again now
  useEffect(() => {
    if (!on || ms == null) return;
    const id = setInterval(() => {
      if (!document.hidden) poll();
    }, ms);
    const wake = () => {
      if (!document.hidden) poll();
    };
    document.addEventListener("visibilitychange", wake);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [ms, on, poll]);
  return { data, error, reload, setData };
}
