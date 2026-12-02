// An achievement the moment it is reached, as a calm note in the row above the map (achieved.ts):
// "Achievement: First words written", for one reached while the page is open, one at a time. It
// leaves after a few seconds, and stays while it is pointed at or has the focus; pressed, it opens
// the list of achievements where it lives (ACHIEVEMENTS_HOME). No sound, and nothing else on the
// page changes.
import { useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icon";
import { go } from "../lib/router";
import { ACHIEVEMENTS_HOME, NOTE_MS, newlyReached } from "./achieved";
import { achievementsNow } from "./data";
import type { Achievement } from "./setup/achievements";

/** How often the server is asked, while the page is visible. */
const ASK_MS = 20_000;

/** The achievements reached since the page opened, one at a time: the one to show, if any. */
export function useAchievementNote(on: boolean) {
  const since = useRef(Date.now() / 1000);
  const seen = useRef<Set<string> | null>(null);
  const [queue, setQueue] = useState<Achievement[]>([]);
  const [count, setCount] = useState<{ reached: number; total: number } | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true,
      timer = 0;
    const ask = async () => {
      if (!document.hidden) {
        const list = await achievementsNow();
        if (!live) return;
        if (list) {
          setCount((c) => {
            const reached = list.filter((a) => a.reached_at != null).length;
            return c && c.reached === reached && c.total === list.length
              ? c
              : { reached, total: list.length };
          });
          const r = newlyReached(seen.current, list, since.current);
          seen.current = r.seen;
          if (r.fresh.length) setQueue((q) => [...q, ...r.fresh]);
        }
      }
      if (live) timer = window.setTimeout(ask, ASK_MS);
    };
    void ask();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [on]);
  return { now: queue[0] ?? null, done: () => setQueue((q) => q.slice(1)), count };
}

/** In the receivers' row: how many achievements are reached, of how many, opening their list
 * where it lives. None before the server says, or where it keeps none. */
export function AchievementsEntry({ count }: { count: { reached: number; total: number } | null }) {
  if (!count || !count.total) return null;
  return (
    <button
      type="button"
      className="rd-achs"
      onClick={openAchievements}
      title={`Achievements: ${count.reached} of ${count.total} reached. Opens ${ACHIEVEMENTS_HOME.where}`}
    >
      <Icon name="medal" size={14} aria-hidden="true" />
      <span className="num">
        {count.reached} of {count.total}
      </span>
      <span className="sr-only"> achievements reached</span>
    </button>
  );
}

/** The list of achievements where it lives: its page, and the list, once drawn, brought into view. */
function openAchievements() {
  go(ACHIEVEMENTS_HOME.hash);
  let tries = 0;
  const look = () => {
    const h = document.getElementById(ACHIEVEMENTS_HOME.heading);
    if (h)
      return h.scrollIntoView({
        block: "start",
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
    if (++tries < 40) setTimeout(look, 75);
  };
  setTimeout(look, 75);
}

export function AchievementNote({ a, onDone }: { a: Achievement; onDone: () => void }) {
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (held) return;
    const t = setTimeout(onDone, NOTE_MS);
    return () => clearTimeout(t);
  }, [a.id, held]);
  return (
    <button
      type="button"
      className="rd-ach"
      title="Click to see it among the achievements"
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
      onClick={() => {
        onDone();
        openAchievements();
      }}
    >
      <Icon name="medal" size={14} />
      <span>
        Achievement: <b>{a.title}</b>
      </span>
      <span className="sr-only">. Opens {ACHIEVEMENTS_HOME.where} at the achievements.</span>
    </button>
  );
}
