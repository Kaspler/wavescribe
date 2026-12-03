// Check it: one receiver checked from its USB cable to its antenna (the server's check, seven
// steps, radio/check.py). Before it runs, one line says how long it takes and what stops
// meanwhile; while it runs, the path fills step by step; after, either one calm line or the first
// problem with what to try, the numbers folded under Details. The words are checkWords.ts's.
import { useCallback, useEffect, useRef, useState } from "react";
import { ActButton, Button } from "../../components/ui";
import { waitsForTerms } from "../../lib/waitsForTerms";
import { ApiError, v1 } from "../../lib/http";
import {
  type CheckRun,
  type CheckView,
  QUESTIONS,
  answer,
  beforeWords,
  CHECK,
  checking,
  cleanWords,
  details,
  finding,
  when,
} from "./checkWords";
import { rxName } from "./receivers";

/** A receiver's check as the server has it now: the last run (null before any) and what one
 * would stop. */
export const askCheck = async (id: string): Promise<CheckView> =>
  (await v1("GET", CHECK, { params: { id } })) as CheckView;

export function CheckSetup({ id, onDone }: { id: string; onDone?: () => void }) {
  const [v, setV] = useState<CheckView | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const name = rxName(id);
  const done = useRef(onDone);
  done.current = onDone;
  const load = useCallback(async () => {
    try {
      setV(await askCheck(id));
    } catch {
      /* an older server: no check here */
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);
  const running = checking(v);
  // While it runs, the path is asked about once a second; when it ends, the page around it reloads
  // (the stations it paused have started again).
  useEffect(() => {
    if (!running) return;
    const t = setInterval(async () => {
      const next = await askCheck(id).catch(() => null);
      if (!next) return;
      setV(next);
      if (!checking(next)) done.current?.();
    }, 1000);
    return () => clearInterval(t);
  }, [running, id]);
  if (!v) return null;
  const start = async () => {
    setSaid(null);
    try {
      const r = await v1("POST", CHECK, { params: { id } });
      setV({ ...v, check: r.check as CheckRun });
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
    setV({ ...v, check: r.check as CheckRun | null });
  };
  const run = v.check;
  const why = v.before.refusal; // said right above the button
  if (!run || run.state === "cancelled") {
    return (
      <div className="ck">
        <p className="m-hint ck-before">{beforeWords(v.before)}</p>
        {(said || why) && (
          <p className="m-line su-refused" role="status">
            {said || why?.error}
          </p>
        )}
        <div className="m-actions">
          <ActButton variant="secondary" icon="pulse" disabled={!!why} run={start}>
            Check Receiver {name}
          </ActButton>
        </div>
      </div>
    );
  }
  const problem = run.steps.find((s) => s.state === "problem");
  const found = problem ? finding(problem, name) : null;
  const notes = problem
    ? []
    : run.steps.map((s) => finding(s, name)).filter((x): x is NonNullable<typeof x> => !!x);
  const clean = cleanWords(run, name);
  const nums = run.state === "done" || run.state === "error" ? details(run) : "";
  return (
    <div className="ck">
      <ol className="ck-path" aria-label={`Checking Receiver ${name}`}>
        {run.steps.map((s) => (
          <li key={s.id} className={`is-${s.state}`}>
            <span className="ck-dot" aria-hidden="true" />
            <span>{QUESTIONS[s.id] || s.id}</span>
            <span className="ck-a">{answer(s)}</span>
          </li>
        ))}
      </ol>
      <div aria-live="polite">
        {running && (
          <div className="m-actions">
            <Button variant="ghost" onClick={cancel}>
              Stop the check
            </Button>
          </div>
        )}
        {found && (
          <div className="ck-found" role="status">
            <p className="ck-title">{found.title}</p>
            {found.tries.length === 1 && <p className="ck-try">{found.tries[0]}</p>}
            {found.tries.length > 1 && (
              <ol className="ck-tries">
                {found.tries.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ol>
            )}
          </div>
        )}
        {run.state === "error" && !found && (
          <p className="m-line su-refused">The check stopped: {run.error}</p>
        )}
        {clean && (
          <p className="ck-clean">
            <span className="ck-ok" aria-hidden="true" />
            {clean} {when(run.ended)}
          </p>
        )}
        {notes.map((f) => (
          <div key={f.title} className="ck-note">
            <p>{f.title}</p>
            {f.tries.length > 0 && <p className="m-hint">{f.tries.join(" ")}</p>}
          </div>
        ))}
        {!running && (
          <>
            {nums && (
              <details className="ck-nums">
                <summary>The numbers</summary>
                <p>{nums}</p>
              </details>
            )}
            {(said || why) && (
              <p className="m-line su-refused" role="status">
                {said || why?.error}
              </p>
            )}
            <div className="m-actions">
              <ActButton variant={found ? "primary" : "secondary"} disabled={!!why} run={start}>
                Check again
              </ActButton>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
