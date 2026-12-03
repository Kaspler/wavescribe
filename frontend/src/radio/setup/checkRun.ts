// A receiver's check as the page holds it (Check it, Check.tsx): the server's view of it, asked
// once and then once a second while it runs, and starting and stopping it. No drawing here, so the
// node tests run the hook mounted.
import { useEffect, useRef, useState } from "react";
import { ApiError, v1 } from "../../lib/http";
import { usePoll } from "../../lib/poll";
import { waitsForTerms } from "../../lib/waitsForTerms";
import { type CheckRun, type CheckView, CHECK, checking } from "./checkWords";

/** A receiver's check as the server has it now: the last run (null before any) and what one
 * would stop. */
export const askCheck = async (id: string): Promise<CheckView> =>
  (await v1("GET", CHECK, { params: { id } })) as CheckView;

/** Receiver `id`'s check: `v` the server's view (null before it answers, and from an older server
 * with no check), `said` what a refused start said, whether it is `running`, `start` and `cancel`.
 * While it runs the path is asked about once a second; when a run seen running ends, `onDone`
 * (the page around it reloads: the stations it paused have started again). A start's or a stop's
 * answer stands over a look asked before it, however late that comes. */
export function useCheck(id: string, onDone?: () => void) {
  const [said, setSaid] = useState<string | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  // asked as it opens, then once a second while it runs; an older server, with no check, leaves
  // it null
  const { data: v, setData } = usePoll(
    () => askCheck(id),
    (d) => (checking(d) ? 1000 : null),
    {
      key: id,
    },
  );
  const running = checking(v);
  // a start's or a stop's answer, put in over any look asked before it (setData)
  const now = useRef(v);
  now.current = v;
  const mine = useRef<CheckView | null>(null);
  const put = (check: CheckRun | null) => {
    const next = now.current && { ...now.current, check };
    mine.current = next;
    setData(next);
  };
  // a look that finds the run seen running ended, not a stop's own answer
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !running && v && v !== mine.current) done.current?.();
    was.current = running;
  }, [v, running]);
  const start = async () => {
    setSaid(null);
    try {
      const r = await v1("POST", CHECK, { params: { id } });
      put(r.check as CheckRun);
    } catch (e) {
      if (waitsForTerms(e)) return;
      if (e instanceof ApiError) {
        setSaid(e.message);
        return;
      }
      throw e;
    }
  };
  const cancel = async () => {
    const r = await v1("DELETE", CHECK, { params: { id } });
    put(r.check as CheckRun | null);
  };
  return { v, said, running, start, cancel };
}
