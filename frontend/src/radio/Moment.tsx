// Listen for a moment, on a find or the place tuned (momentAsk.ts): a quiet link under its buttons,
// and under it, as it comes, what the server says: waiting, listening, what it heard, or why it
// can't and the way out. A kind of radio not confirmed for listening shows the server's sentence
// to tick, never ticked for the person. Nothing plays and nothing is added; no words or sound are
// kept.
import { useEffect, useState } from "react";
import { Lamp, type Told, useTold } from "../components/ui";
import { shownRefusal } from "../manage/refusals";
import {
  afterRead,
  askMoment,
  asked,
  follows,
  MOMENT_NAME,
  type MomentState,
  NONE,
  readMoment,
} from "./momentAsk";
import { ListenTick } from "./need";

const now = () => Date.now() / 1000;
const TICK = "rd-moment-tick";
/** How often a moment that goes on is asked about again. */
const POLL_MS = 2000;

/** A tick shown for the same act elsewhere on the find (Hear it's): pressing points at it while it
 * isn't given; given, it confirms its kind. */
export interface OuterTick {
  says: string | null;
  kind: string | null;
  ticked: boolean;
  tell: () => void;
  /** The kind's warning, as the radio view words it, beside the tick a refusal asks for. */
  warningOf: (kind: string) => string | null;
}

/** The moment at `mhz`: what it says, asking, and the tick a refusal asks for. */
export function useMoment(mhz: number, outer: OuterTick) {
  const [mo, setMo] = useState<MomentState>(NONE);
  const told = useTold();
  useEffect(() => setMo(NONE), [mhz]);
  // asked again while it goes on, until it stops (afterRead): a read that fails counts
  useEffect(() => {
    if (!follows(mo)) return;
    let alive = true;
    const t = setTimeout(() => {
      readMoment(mhz)
        .then((m) => alive && setMo((s) => afterRead(s, m, now())))
        .catch(() => alive && setMo((s) => afterRead(s, undefined, now())));
    }, POLL_MS);
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [mo.answer, mo.fails, mo.stopped, mhz]);
  // the kind the moment's own refusal names comes first; else Hear it's tick, where it is shown
  const ask = async () => {
    const own = mo.refused?.code === "acknowledge" && mo.refused.says ? mo.refused : null;
    if (own && !mo.ticked) return told.tell(TICK);
    if (!own && outer.says && !outer.ticked) return outer.tell();
    const kind = own ? own.privacy : outer.says ? outer.kind : null;
    setMo((s) => ({ ...s, asking: true }));
    const r = await askMoment(mhz, kind);
    setMo((s) => asked(s, r, now()));
  };
  return {
    mo,
    onTicked: (on: boolean) => setMo((s) => ({ ...s, ticked: on })),
    onAsk: () => void ask(),
    told,
    warningOf: outer.warningOf,
  };
}

/** The link, the tick a refusal asks for, and what the server says. */
export function MomentLine({
  mo,
  onTicked,
  onAsk,
  told,
  warningOf,
}: {
  mo: MomentState;
  onTicked: (on: boolean) => void;
  onAsk: () => void;
  told: Told;
  /** The kind's warning, as the radio view words it, beside its tick. */
  warningOf?: (kind: string) => string | null;
}) {
  const no = mo.refused;
  const asks = no?.code === "acknowledge" ? no.says : null;
  const says = no
    ? (shownRefusal(no, MOMENT_NAME).said ?? no.text)
    : (mo.stopped ?? mo.answer?.words ?? null);
  return (
    <div className="rd-moment">
      {asks && (
        <ListenTick
          id={TICK}
          says={asks}
          warning={no?.privacy ? (warningOf?.(no.privacy) ?? null) : null}
          checked={mo.ticked}
          onChange={onTicked}
          told={told}
        />
      )}
      <p className="rd-hint">
        <button
          type="button"
          className="rd-link"
          data-act="moment"
          aria-busy={mo.asking || undefined}
          onClick={() => void (mo.asking || onAsk())}
          title="A receiver already on it listens for a few seconds; nothing plays; no words or sound are kept"
        >
          {MOMENT_NAME}
        </button>
      </p>
      <div role="status">
        {says && (
          <p className={no ? "rd-moment-says s-refused" : "rd-moment-says"}>
            {no && <Lamp state="trouble" />}
            <span>{says}</span>
          </p>
        )}
      </div>
    </div>
  );
}
