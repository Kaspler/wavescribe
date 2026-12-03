// What Wavescribe asks once per kind of radio, on the page (src/wavescribe/radio/confirmations.py):
// the person's own tick (components/ui NeedTick: one tick everywhere) beside the server's
// sentence word for word, never ticked for them; the lines of what waits for a confirmation, each
// with its honest choices; and taking a confirmation back where it was given, saying what stopped.
// Ticking is the confirmation, its own call; nothing else confirms.
import { useEffect, useRef, useState } from "react";
import { Button, NeedTick, toast } from "../components/ui";
import { kindWarning } from "../lib/kinds";
import { S } from "../lib/live";
import { AskedAgain } from "./AskedAgain";
import type { ConfirmRadioKind, SetPolicy } from "../lib/api-types";
import { v1 } from "../lib/http";
import {
  ACT_WORDS,
  BACK_WORDS,
  type Act,
  type Ask,
  type Confirmations,
  type Given,
  type Waiting,
  askFor,
  asksTwice,
  backLabel,
  byWords,
  removeLabel,
  stoppedWords,
  takeBackHere,
} from "./confirmWords";
import "./confirm.css";

/** A kind of radio, as /api/v1's routes for one take it; the server refuses any other. */
export type KindOfRadio = SetPolicy["params"]["cls"];

type Kind = ConfirmRadioKind["params"]["kind"];
const at = (kind: string, act: Act) => ({ params: { kind: kind as Kind, act } });
/** Ticking: the confirmation's own call, as every place that confirms makes it (/api/v1). */
const confirm = (kind: string, act: Act) =>
  v1("POST", "/api/v1/radio/confirmations/{kind}/{act}", at(kind, act));
/** Taking it back: the answer says what that stopped (`stopped`, `taking_back`). */
const takeBack = async (kind: string, act: Act) =>
  (await v1("DELETE", "/api/v1/radio/confirmations/{kind}/{act}", at(kind, act))) as unknown as {
    stopped?: Record<string, unknown> | null;
    taking_back?: unknown;
  };

/** Before taking back the one that removes (keep-more): what it does, whole, in place, with the
 * two ways on. No dialog over the page; the sentence can run to three lines on a phone. */
function BackAsk({
  sentence,
  count,
  busy,
  onYes,
  onNo,
}: {
  sentence: string | null;
  count: number | null;
  busy: boolean;
  onYes: () => void;
  onNo: () => void;
}) {
  const said = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    said.current?.focus();
  }, []);
  return (
    <div className="cf-back-ask" role="group" aria-label={BACK_WORDS.twice}>
      <p ref={said} tabIndex={-1}>
        {sentence || BACK_WORDS.removes}
      </p>
      <div className="cf-choices">
        <Button size="sm" variant="secondary" busy={busy} onClick={onYes}>
          {removeLabel(count)}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onNo}>
          {BACK_WORDS.leave}
        </Button>
      </div>
    </div>
  );
}

/** What taking it back does, beside the way to do it, for the ones taken back in one press. */
const BackWhat = ({ sentence }: { sentence: string | null }) =>
  sentence ? (
    <p className="cf-back-what">
      <span className="cf-back-lead">{BACK_WORDS.lead}</span> {sentence}
    </p>
  ) : null;

/** The person's tick for one ask: unticked until they tick it. Ticking confirms it, then `then`
 * does what waited for it (the change they asked for). With `given`, the tick shows it given, and
 * unticking takes it back here, saying what that stopped; `back` is what taking it back does, in
 * the server's words (keep-more asks once more after it). Until it is given, the kind's plain
 * warning (kind_names' `warning`) stands above it; `warning={false}` where the place shows its
 * own beside it (where models run). */
export function ConfirmTick({
  ask,
  given = null,
  back = null,
  backCount = null,
  then,
  onChanged,
  warning = true,
}: {
  ask: Ask;
  given?: Given;
  back?: string | null;
  backCount?: number | null;
  then?: () => Promise<unknown> | void;
  onChanged?: () => Promise<unknown> | void;
  warning?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const on = !!given;
  const change = async (v: boolean, sure = false) => {
    if (busy || v === on || (!v && !takeBackHere(given))) return;
    if (!v && asksTwice(ask.act) && !sure) return setAsking(true);
    setAsking(false);
    setBusy(true);
    setSaid(null);
    try {
      if (v) {
        await confirm(ask.kind, ask.act);
        await then?.();
      } else {
        const r = await takeBack(ask.kind, ask.act);
        setSaid(stoppedWords(ask.act, r?.stopped, r?.taking_back));
      }
      await onChanged?.();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  const warn = warning && !on ? kindWarning(S.kindNames, ask.kind) : null;
  return (
    <div className="cf-tick">
      {warn && <p className="cf-warn">{warn}</p>}
      {!on && (
        <AskedAgain
          what="confirmations"
          before="If you confirmed this before"
          className="cf-warn"
        />
      )}
      <NeedTick
        id={`confirm-${ask.kind}-${ask.act}`}
        checked={on || (busy && !given)}
        onChange={(v) => change(v)}
        disabled={busy || asking || (on && !takeBackHere(given))}
      >
        {ask.says}
      </NeedTick>
      {on && (
        <p className="cf-by">
          {takeBackHere(given)
            ? byWords(given)
            : back || `${byWords(given)}: ${BACK_WORDS.fileOnly}`}
        </p>
      )}
      {on && takeBackHere(given) && !asksTwice(ask.act) && <BackWhat sentence={back} />}
      {asking && (
        <BackAsk
          sentence={back}
          count={backCount}
          busy={busy}
          onYes={() => change(false, true)}
          onNo={() => setAsking(false)}
        />
      )}
      {said && (
        <p className="cf-said" role="status">
          {said}
        </p>
      )}
    </div>
  );
}

/** A confirmation given, as one line: what it lets the kind do, who gave it and when, and Take back
 * with what that does (`back`, the server's words). Keep-more, which removes what was kept, asks a
 * second press after its sentence; one given in the stations file says where to take it back. */
export function ConfirmedLine({
  kind,
  act,
  given,
  back: what = null,
  backCount = null,
  onChanged,
}: {
  kind: string;
  act: Act;
  given: Given;
  back?: string | null;
  backCount?: number | null;
  onChanged: (said: string) => Promise<unknown> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const here = takeBackHere(given);
  const twice = asksTwice(act);
  const leave = () => {
    setAsking(false);
    requestAnimationFrame(() => opener.current?.focus());
  };
  const back = async () => {
    setBusy(true);
    try {
      const r = await takeBack(kind, act);
      await onChanged(stoppedWords(act, r?.stopped, r?.taking_back));
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="cf-given">
      <span className="cf-given-row">
        <span>{ACT_WORDS[act]}</span>
        {!here && what ? (
          <span className="cf-by">{what}</span>
        ) : (
          <span className="cf-by">{byWords(given)}</span>
        )}
        {!here ? (
          !what && <span className="cf-by">{BACK_WORDS.fileOnly}</span>
        ) : twice ? (
          <button
            ref={opener}
            type="button"
            className="cf-link"
            aria-expanded={asking}
            onClick={() => setAsking(true)}
            disabled={busy || asking}
          >
            {BACK_WORDS.twice}
          </button>
        ) : (
          <button type="button" className="cf-link" onClick={back} disabled={busy}>
            {BACK_WORDS.once}
          </button>
        )}
      </span>
      {here && !twice && <BackWhat sentence={what} />}
      {asking && (
        <BackAsk sentence={what} count={backCount} busy={busy} onYes={back} onNo={leave} />
      )}
    </li>
  );
}

/** What waits for a confirmation (after an upgrade, or a choice from the stations file), each in
 * the server's line with its honest choices: Confirm… opens the sentence to tick, and where the
 * server offers one, back to the default days. Calm: nothing is lost while it waits. */
export function WaitingLines({
  lines,
  confs,
  then,
}: {
  lines: Waiting[];
  confs?: Confirmations | null;
  then: () => Promise<unknown> | void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<Confirmations | null>(null);
  const c = confs ?? loaded;
  useEffect(() => {
    if (!confs && lines.length && !loaded)
      v1("GET", "/api/v1/radio/confirmations").then(
        (c) => setLoaded(c as unknown as Confirmations),
        () => undefined,
      );
  }, [confs, lines.length, loaded]);
  const back = async (w: Waiting) => {
    try {
      await v1("POST", "/api/v1/radio/policy/{cls}", {
        params: { cls: w.kind as KindOfRadio },
        body: {
          text_days:
            w.back_to_days == null ? "keep" : w.back_to_days === 0 ? "never" : w.back_to_days,
        },
      });
      toast("Saved");
      await then();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  return (
    <ul className="cf-waiting">
      {lines.map((w, i) => {
        const key = `${w.kind}-${w.act}-${i}`;
        const ask = askFor(c, w.kind, w.act);
        return (
          <li key={key}>
            <p>{w.line}</p>
            <div className="cf-choices">
              <Button
                size="sm"
                aria-expanded={open === key}
                onClick={() => setOpen(open === key ? null : key)}
              >
                Confirm…
              </Button>
              {"back_to_days" in w && (
                <Button size="sm" variant="ghost" onClick={() => back(w)}>
                  {backLabel(w.back_to_days)}
                </Button>
              )}
            </div>
            {open === key && ask && (
              <ConfirmTick
                ask={ask}
                then={async () => {
                  setOpen(null);
                  toast("Confirmed");
                  await then();
                }}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}
