// What you can follow from here (#/radio/plan, plan.ts): after a look around, what it found and
// the server's plan for the receivers, in place of the dial (of the list on a phone). It opens
// from a press, never by itself. A tick asks the server for the plan of that choice: the little
// map, each row's receiver or trouble and the count on Start follow its answer. Nothing moves
// until Start with these. The finds of a kind of radio whose listening isn't confirmed are only
// counted, each count line with that kind's tick: the server's sentence, which the person's own
// tick confirms there and then, and the plan is asked for again. Every sentence is the server's.
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../lib/http";
import { Button, toast, useTold } from "../components/ui";
import { FirstVisit } from "../help/FirstVisit";
import { go } from "../lib/router";
import { waitsForTerms } from "../lib/waitsForTerms";
import { confirmListen, followPlan, planNow, type Policies, type Retention } from "./data";
import { groupNames, LOOK_HASH, type LookGroup } from "./look";
import { ListenTick } from "./need";
import {
  addOffer,
  type Followed,
  kindsToConfirm,
  type PlanAnswer,
  type PlanFind,
  planPartOf,
  planX,
  rowOf,
  sheetRows,
  startOf,
  takePlanFinds,
  chosenTicks,
} from "./plan";
import type { Span } from "./scale";
import { fmtMhz, keepText, rxName } from "./words";

const ackId = (cls: string) => `rd-plan-ack-${cls}`;

/** What a find is, from what it sends (its programme type, else talk or music), and how it comes
 * in, as the server rates it. */
function findLine(f: PlanFind): string {
  const what =
    f.pty_name ?? (f.kind === "talk" ? "Talk" : f.kind === "music" ? "Mostly music" : null);
  const how = f.strength
    ? `${f.strength}${f.snr_db != null ? `, ${Math.round(f.snr_db)} dB over the noise` : ""}`
    : null;
  return [what, how].filter(Boolean).join(" · ");
}

export function PlanSheet({
  groups,
  ends,
  colours,
  stopped,
  policies,
  retention,
  onChanged,
  phone = false,
}: {
  groups: readonly LookGroup[];
  /** The dial's ends, for the little map. */
  ends: Span;
  colours: Readonly<Record<string, string>>;
  /** The look was stopped before it had swept everything. */
  stopped: boolean;
  policies: Policies;
  retention: Retention | null;
  /** Followed, or a kind of radio confirmed: the screen asks for the radio view and the kept
   * stations again. */
  onChanged: () => Promise<unknown>;
  phone?: boolean;
}) {
  const [first, setFirst] = useState<PlanAnswer | null>(null);
  const [cur, setCur] = useState<PlanAnswer | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [acks, setAcks] = useState<string[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [done, setDone] = useState<Followed | null>(null);
  const seq = useRef(0);
  const head = useRef<HTMLHeadingElement>(null);
  const told = useTold();
  const load = async () => {
    setFailed(null);
    try {
      // the finds ticked in Found open ticked here, with the plan for them
      const asked = takePlanFinds();
      const a = await planNow();
      if (!a) throw new Error("Wavescribe's answer couldn't be read. Try again in a moment.");
      setFirst(a);
      const want = asked ? chosenTicks(a, asked, policies) : [];
      const mine = want.length ? await planNow(want) : null;
      setCur(mine ?? a);
      if (mine) setTicked(want);
      else setTicked(sheetRows(a, policies).ticked);
    } catch (e) {
      if (!waitsForTerms(e)) setFailed((e as Error).message);
    }
  };
  useEffect(() => {
    head.current?.focus();
    void load();
  }, []);
  // a tick: the server's plan for that choice; only the latest answer counts
  const tick = async (id: string, on: boolean) => {
    const next = on ? [...ticked.filter((x) => x !== id), id] : ticked.filter((x) => x !== id);
    setTicked(next);
    setSaid(null);
    const n = ++seq.current;
    setAsking(true);
    try {
      const a = await planNow(next);
      if (n === seq.current && a) setCur(a);
    } catch (e) {
      if (n === seq.current && !waitsForTerms(e)) setSaid((e as Error).message);
    } finally {
      if (n === seq.current) setAsking(false);
    }
  };
  // a count line's tick: the person confirms listening to that kind there and then; its finds are
  // named from then on, so the plan is asked for again, the ticks given kept
  const confirmKind = async (cls: string) => {
    setConfirming(cls);
    setSaid(null);
    try {
      await confirmListen(cls);
      await onChanged();
      const a = await planNow();
      if (!a) throw new Error("Wavescribe's answer couldn't be read. Try again in a moment.");
      setFirst(a);
      setCur((await planNow(ticked)) ?? a);
    } catch (e) {
      if (!waitsForTerms(e)) setSaid((e as Error).message);
    } finally {
      setConfirming(null);
    }
  };
  const ask = cur ? kindsToConfirm(cur.found.finds, ticked, policies) : [];
  const start = async () => {
    if (!cur) return;
    const need = ask.find((k) => !acks.includes(k.cls));
    if (need) return told.tell(ackId(need.cls));
    setBusy(true);
    setSaid(null);
    try {
      const r = await followPlan({
        finds: ticked,
        acknowledge: acks.filter((k) => ask.some((a) => a.cls === k)),
        plan: cur.plan.id,
      });
      await onChanged();
      if (r.waiting.length || r.refused.length) {
        setDone(r);
        requestAnimationFrame(() => head.current?.focus());
      } else {
        toast(r.words);
        go("#/radio");
      }
    } catch (e) {
      if (waitsForTerms(e)) return;
      // the receivers changed meanwhile: the plan as it stands now, said so
      const now = e instanceof ApiError && e.code === "changed" ? planPartOf(e.data.plan) : null;
      if (now) setCur({ ...cur, plan: now, words: now.words });
      setSaid((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const back = (
    <a className="rd-back" href="#/radio">
      ← Radio
    </a>
  );
  // the heading, and under it the screen's first-visit note, the same in every state of the sheet
  const title = (
    <>
      <h1 className="rd-la-h" tabIndex={-1} ref={head}>
        Stations you can add from here
      </h1>
      <FirstVisit screen="plan" />
    </>
  );
  if (!first || !cur) {
    return (
      <div className={`rd-la rd-plan${phone ? " rd-phone" : ""}`}>
        {back}
        {title}
        {failed ? (
          <p className="rd-la-said bad" role="alert">
            {failed}{" "}
            <Button size="sm" variant="secondary" onClick={load}>
              Try again
            </Button>
          </p>
        ) : (
          <p className="rd-la-lead" role="status">
            Asking Wavescribe what your receivers can reach…
          </p>
        )}
      </div>
    );
  }
  if (done) {
    return (
      <div className={`rd-la rd-plan${phone ? " rd-phone" : ""}`}>
        {back}
        {title}
        <p className="rd-la-lead" role="status">
          {done.words}
        </p>
        <ul className="rd-plan-done">
          {done.moved.map((w) => (
            <li key={w}>{w}</li>
          ))}
          {done.waiting.map((w) => (
            <li key={w}>{w}</li>
          ))}
          {done.refused.map((r) => (
            <li key={r.name + r.error} className="bad">
              <b>{r.name}</b>
              {r.name && r.error ? ": " : ""}
              {r.error}
            </li>
          ))}
        </ul>
        <div className="rd-la-go">
          <a className="btn btn-primary" href="#/radio">
            Back to the dial
          </a>
        </div>
      </div>
    );
  }
  // nothing found at all: the server's one line and the way forward, a look around; nothing to
  // tick, so no tick prompt and no Start
  if (!cur.found.finds.length && !cur.found.asks_first.length) {
    return (
      <div className={`rd-la rd-plan${phone ? " rd-phone" : ""}`}>
        {back}
        {title}
        <p className="rd-la-lead">{cur.found.words}</p>
        <div className="rd-la-go">
          <a className="btn btn-primary" href={LOOK_HASH}>
            Look around for me
          </a>
        </div>
      </div>
    );
  }
  const rows = sheetRows(first, policies),
    byId = new Map(cur.found.finds.map((f) => [f.id, f]));
  // nothing to tick (only what this setup can't follow, or kinds still to confirm): no tick prompt
  // and no Start until there is
  const tickable = rows.now.length + rows.choose.length > 0;
  const kept = cur.found.finds.filter((f) => f.kept).map((f) => f.kept!);
  const st = startOf(cur.plan, ticked.length);
  // each kind that asks first asks once, under the first of its finds ticked
  const askAt = new Map(
    ask.map((k) => [k.cls, { id: ticked.find((id) => byId.get(id)?.cls === k.cls), says: k.says }]),
  );
  const row = (id: string, tickable: boolean) => {
    const f = byId.get(id);
    if (!f) return null;
    const on = ticked.includes(id),
      s = rowOf(cur.plan, id, on),
      first0 = rowOf(first.plan, id, false);
    // a find whose adding a fact rules out says that fact, in place of a tick; a signal to hear
    // first says the server's note
    const line = f.listen_first
      ? f.note
      : tickable
        ? s.line
        : (first0.line ?? addOffer(f, policies).fact);
    const f0 = fmtMhz(f.mhz, f.mode);
    const body = (
      <span className="rd-plan-t">
        {(f.name || f.short) && (
          <span className={f.name ? "rd-plan-n" : "rd-plan-n un"}>{f.name ?? f.short}</span>
        )}
        <span className="num">{f0} MHz</span>
        {on && s.receiver && (
          <span
            className="rd-rxc"
            style={{ "--c": colours[s.receiver] } as React.CSSProperties}
            title={`Receiver ${rxName(s.receiver)} would write it`}
          >
            {rxName(s.receiver)}
          </span>
        )}
      </span>
    );
    return (
      <li key={id} className={`rd-plan-r${s.trouble ? " cf" : ""}${tickable ? "" : " is-not"}`}>
        {tickable ? (
          <label className="rd-la-gl">
            <input
              type="checkbox"
              checked={on}
              disabled={busy}
              onChange={(e) => tick(id, e.target.checked)}
            />
            {body}
          </label>
        ) : (
          body
        )}
        <div className="rd-plan-more">
          {findLine(f) && <span className="rd-plan-w">{findLine(f)}</span>}
          {f.asks_first && (
            <span className="rd-plan-w">{keepText(f.cls, "band", policies, retention)}</span>
          )}
          {line && <span className="rd-plan-l">{line}</span>}
          {s.trouble && (
            <span className="rd-plan-cf" role="status">
              {s.trouble.words}
              {s.trouble.fix && <> {s.trouble.fix}</>}
            </span>
          )}
          {on && askAt.get(f.cls)?.id === id && (
            <ListenTick
              id={ackId(f.cls)}
              says={askAt.get(f.cls)!.says}
              warning={policies[f.cls]?.warning}
              checked={acks.includes(f.cls)}
              told={told}
              disabled={busy}
              onChange={(yes) =>
                setAcks((a) => (yes ? [...a, f.cls] : a.filter((k) => k !== f.cls)))
              }
            />
          )}
        </div>
      </li>
    );
  };
  const notLooked =
    cur.from === "look" && cur.look ? groupNames(cur.look.not_looked, groups) : null;
  const without = cur.plan.not.filter((n) => n.ticked).length;
  return (
    <div className={`rd-la rd-plan${phone ? " rd-phone" : ""}`}>
      {back}
      {title}
      <p className="rd-la-lead">
        {stopped && "Stopped early, so this is what was seen so far. "}
        {cur.found.words}
        {kept.length > 0 && ` Already your stations, unchanged: ${kept.join(", ")}.`}
        {tickable && " Tick what you want; the picture shows where the receivers would go."}
      </p>
      <p className="rd-plan-says" role="status">
        {cur.words}
      </p>
      <PlanMap a={cur} ticked={ticked} ends={ends} colours={colours} without={without} />
      {rows.now.length > 0 && (
        <section aria-labelledby="rd-plan-h1">
          <h2 className="rd-plan-h" id="rd-plan-h1">
            You can add these now
          </h2>
          <ul className="rd-plan-rows">{rows.now.map((id) => row(id, true))}</ul>
        </section>
      )}
      {rows.choose.length > 0 && (
        <section aria-labelledby="rd-plan-h2">
          <h2 className="rd-plan-h" id="rd-plan-h2">
            You can, but choose
          </h2>
          <ul className="rd-plan-rows">{rows.choose.map((id) => row(id, true))}</ul>
        </section>
      )}
      {rows.not.length > 0 && (
        <section aria-labelledby="rd-plan-h3">
          <h2 className="rd-plan-h" id="rd-plan-h3">
            Not with this setup
          </h2>
          <ul className="rd-plan-rows">{rows.not.map((id) => row(id, false))}</ul>
        </section>
      )}
      {rows.listen.length > 0 && (
        <section aria-labelledby="rd-plan-h4">
          <h2 className="rd-plan-h" id="rd-plan-h4">
            Signals to hear first
          </h2>
          <ul className="rd-plan-rows">{rows.listen.map((id) => row(id, false))}</ul>
        </section>
      )}
      {cur.found.asks_first.map((w) => {
        const says = policies[w.cls]?.asks;
        return (
          <div key={w.words} className="rd-plan-foot rd-plan-kind">
            <p className="rd-hint">{w.words}</p>
            {says && (
              <ListenTick
                id={`rd-plan-kind-${w.cls}`}
                says={says}
                warning={policies[w.cls]?.warning}
                checked={confirming === w.cls}
                disabled={busy || !!confirming}
                onChange={(yes) => {
                  if (yes) void confirmKind(w.cls);
                }}
              />
            )}
          </div>
        );
      })}
      {(cur.capacity.receivers || cur.capacity.mac) && (
        <p className="rd-hint rd-plan-foot">
          {[cur.capacity.receivers, cur.capacity.mac].filter(Boolean).join(" ")}
        </p>
      )}
      {cur.from === "look" && (
        <p className="rd-hint rd-plan-foot">
          {notLooked ? `Not looked at: ${notLooked}` : "Looked everywhere you can choose"}
          <span aria-hidden="true"> · </span>
          <a className="rd-lh-a" href={LOOK_HASH} aria-label="Change where to look">
            change
          </a>
        </p>
      )}
      {tickable && (
        <div className="rd-la-go">
          <Button
            variant="primary"
            icon="check"
            busy={busy || asking}
            disabled={!st.can}
            onClick={start}
          >
            {st.label}
          </Button>
          <span className="rd-hint">{st.hint}</span>
        </div>
      )}
      {said && (
        <p className="rd-la-said bad" role="alert">
          {said}
        </p>
      )}
    </div>
  );
}

/** The little map: the dial's scale across, a dot for each find ticked (marked where it has no
 * receiver), and each receiver's letter where the plan puts it (a receiver staying on its kept
 * stations drawn as staying); under it, each receiver's part in the server's words. */
function PlanMap({
  a,
  ticked,
  ends,
  colours,
  without,
}: {
  a: PlanAnswer;
  ticked: readonly string[];
  ends: Span;
  colours: Readonly<Record<string, string>>;
  without: number;
}) {
  const [lo, hi] = ends,
    x = (f: number) => `${planX(f, lo, hi).toFixed(2)}%`;
  const ticks = [30, 50, 100, 200, 500, 1000].filter((f) => f > lo && f < hi);
  const trouble = new Set(a.plan.not.filter((n) => n.ticked).map((n) => n.find));
  return (
    <div className="rd-pmap">
      <div className="rd-pm-axis" aria-hidden="true">
        {ticks.map((f) => (
          <span key={f} className="rd-pm-t" style={{ left: x(f) }}>
            {f}
          </span>
        ))}
        {ticked.map((id) => {
          const f = a.found.finds.find((y) => y.id === id);
          return f ? (
            <i
              key={id}
              className={`rd-pm-d${trouble.has(id) ? " cf" : ""}`}
              style={{ left: x(f.mhz) }}
            />
          ) : null;
        })}
        {a.plan.windows.map((w) => (
          <span
            key={w.receiver}
            className={`rd-pm-w${w.moves ? "" : " stays"}`}
            style={{ left: x(w.centre_mhz), "--c": colours[w.receiver] } as React.CSSProperties}
          >
            {rxName(w.receiver)}
          </span>
        ))}
        <span className="rd-pm-u">MHz</span>
      </div>
      <ul className="rd-pm-cap" aria-live="polite">
        {a.plan.windows.map((w) => (
          <li key={w.receiver}>
            <span
              className="rd-rxc"
              style={{ "--c": colours[w.receiver] } as React.CSSProperties}
              aria-hidden="true"
            >
              {rxName(w.receiver)}
            </span>
            <span>
              {w.words}
              {w.note && <span className="rd-hint"> {w.note}</span>}
            </span>
          </li>
        ))}
        {a.capacity.left_free_words && (
          // the receivers the plan leaves free, quiet, in the server's words
          <li className="idle">
            {a.capacity.left_free_receivers.map((rx) => (
              <span
                key={rx}
                className="rd-rxc"
                style={{ "--c": colours[rx] } as React.CSSProperties}
                aria-hidden="true"
              >
                {rxName(rx)}
              </span>
            ))}
            <span>{a.capacity.left_free_words}</span>
          </li>
        )}
        {without > 0 && <li className="cf">{without} without a receiver</li>}
      </ul>
    </div>
  );
}
