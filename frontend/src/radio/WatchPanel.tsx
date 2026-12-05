// Watching a band (src/wavescribe/radio/watch.py): a receiver listens to every channel of a band
// at once and writes down whatever is said, with its channel (or, for a kind of radio whose words
// aren't kept, shows it live in Read). The panel that starts one, asking what the kind of radio
// and the receiver need first, whether this Wavescribe watches bands at all, and a band's name
// as a watch says it. Radio's band view uses it; it outlives the page it came from (Find → On
// the air), which imports it from here.
import { useEffect, useRef, useState } from "react";
import { fetchRead } from "../lib/auth";
import { kindWarning } from "../lib/kinds";
import { S } from "../lib/live";
import { waitsForTerms } from "../lib/waitsForTerms";
import { ActButton, Button, toast, useTold } from "../components/ui";
import { addedToast } from "../manage/added";
import { type Any, ApiError, v1 } from "../lib/http";
import { andWords } from "../lib/words";
import { type Band, bandName } from "../manage/bands";
import { windowWords } from "../manage/catches";
import { Refusal } from "../manage/Refusal";
import { type Refused, refused, shownRefusal } from "../manage/refusals";
import { rxName } from "../manage/Receivers";
import { addWatch, watchTick } from "./addWatch";
import { ListenTick } from "./need";

let known: Promise<boolean> | null = null;

/** Whether this Wavescribe watches bands: one that doesn't answers 404 for its catches. */
function watchesHere(): Promise<boolean> {
  known ||= fetchRead("/api/catches?hours=1&limit=1").then(
    (r) => r.status !== 404,
    () => {
      known = null; // not an answer: ask again next time
      return false;
    },
  );
  return known;
}

export function useWatchesHere(): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    let live = true;
    watchesHere().then((x) => live && setOn(x));
    return () => {
      live = false;
    };
  }, []);
  return on;
}

/** A band's everyday name ("Walkie-talkies"), from the radio view's band plan. */
export const bandNamer = (bands: Band[]) => (id: string) => {
  const b = bands.find((x) => x.id === id);
  return b ? bandName(b) : null;
};

const WHAT_IT_DOES =
  "Listens to every channel of the band at once and turns whatever is said into text, with its channel. One receiver is busy with it while it runs.";

/** Whether two watch windows are the same: a band's id, or a range in MHz. */
const sameWindow = (a: string | number[], b: string | number[]) =>
  typeof a === "string" || typeof b === "string"
    ? a === b
    : Math.abs(a[0] - b[0]) < 1e-6 && Math.abs(a[1] - b[1]) < 1e-6;

/** A watch asked for: on which receiver, and the band or the slice of it. */
interface Want {
  dev: string;
  spec: string | [number, number];
}

/** A watch kept already, started again; `retune` says yes to moving its receiver. */
const startAgain = (id: string, retune: boolean) =>
  v1("POST", "/api/v1/stations/{id}/start", { params: { id }, body: { retune } });

/** A watch switched off on the page, switched on again. */
const switchOn = (id: string) =>
  v1("POST", "/api/v1/stations/{id}", { params: { id }, body: { disabled: null } });

/** The second action on a band whose channels talk now and then: watch it with a receiver.
 * Asks for the confirmation the kind of radio needs (unless it was asked outside the panel:
 * `acked`, the person's tick there, which the panel then goes by), and lets a receiver tuned by
 * hand go. The
 * server makes the watch station and starts it, beside the stations the receiver hears: it moves
 * a receiver that doesn't hear the band, and asks first when that leaves stations out. A watch
 * made before for this band (or slice) and receiver is started again, the same way. A refusal is
 * said in words. */
export function WatchBand({
  band,
  device,
  holders,
  byHand,
  letGo,
  liveClosed,
  free,
  others,
  needsAck,
  acked,
  onNeed,
  watches,
  bands,
  onDone,
  onCancel,
}: {
  band: Band;
  device: string;
  /** Running stations on the receiver, by name. */
  holders: string[];
  /** The receiver is tuned by hand: listening that way ends first (`letGo`). */
  byHand: boolean;
  letGo: (dev: string) => Promise<unknown>;
  /** The server ended listening by hand on `dev` to make the watch. */
  liveClosed: (dev: string) => void;
  /** An idle receiver to offer instead. */
  free: string | null;
  /** Every other receiver, for when this one can't watch. */
  others: string[];
  /** Listening to the band's kind of radio isn't confirmed yet: its tick is asked (outside). */
  needsAck: boolean;
  /** The tick for the band's kind of radio, asked outside the panel; not asked again inside. */
  acked?: boolean;
  /** Pressed to watch while that tick outside isn't given: point at it there. */
  onNeed?: () => void;
  watches: Any[];
  bands: Band[];
  onDone: () => Promise<void>;
  onCancel: () => void;
}) {
  const [ack, setAck] = useState(false);
  // The kind of radio to confirm: the band's, or the one the server names when it asks, with the
  // server's sentence for it (asked here only for a kind the tick outside isn't for).
  const [ackFor, setAckFor] = useState<string | null>(needsAck || acked ? band.privacy : null);
  const [says, setSays] = useState<string | null>(null);
  // the band's own kind, ticked outside; another kind the server names is asked here
  const { outside, ticked, kind: tickedKind } = watchTick(ackFor, band.privacy, acked, ack);
  const [trouble, setTrouble] = useState<Refused | null>(null);
  // A watch of this window switched off on the page, whose start was refused for it, and how it
  // was to start: "Switch it on" switches it on and starts it so.
  const [off, setOff] = useState<{ id: string; want: Want } | null>(null);
  // The server's question before a move leaves stations out; nothing has changed while it is asked.
  const [asked, setAsked] = useState<(Want & { question: string; stops: string[] }) | null>(null);
  const box = useRef<HTMLDivElement>(null);
  // The panel replaces the button that opened it: the focus moves into it.
  useEffect(() => {
    box.current?.querySelector<HTMLElement>("input, button")?.focus();
  }, []);
  // The question's answers, or the slice offered, replace the buttons, and the other way round:
  // the focus goes along.
  const actions = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  const sliced = !!trouble?.slice;
  useEffect(() => {
    if (opened.current)
      (sliced
        ? box.current?.querySelector<HTMLElement>(".m-trouble button")
        : actions.current?.querySelector<HTMLElement>("button")
      )?.focus();
    opened.current = true;
  }, [!!asked, sliced]);
  const name = bandName(band);
  const start = async ({ dev, spec }: Want, confirmed = false) => {
    setTrouble(null);
    setOff(null);
    setAsked(null);
    const mine = watches.find((w) => w.device === dev && sameWindow(w.watch, spec));
    let made: Any = null;
    let again: Any = null;
    try {
      if (dev === device && byHand) await letGo(dev);
      // Started again, it moves the receiver as a new watch does, asking the same question first.
      if (mine) again = await startAgain(mine.id, confirmed);
      else {
        const named = typeof spec === "string" ? name : `${name} ${spec[0]}–${spec[1]}`;
        made = await addWatch(named, { dev, spec }, confirmed, tickedKind);
      }
    } catch (e) {
      // waiting for the terms of use: their own panel asks; the panel stays as it was
      if (waitsForTerms(e)) return;
      const no = e instanceof ApiError ? refused(e.message, e.data) : refused((e as Error).message);
      if (no.code === "retune" && !confirmed) {
        setAsked({ dev, spec, question: no.text, stops: no.stops });
        return;
      }
      if (no.privacy && no.privacy !== ackFor) {
        setAckFor(no.privacy);
        setSays(no.says);
        setAck(false);
      }
      setTrouble(no);
      if (no.code === "switched_off" && mine) setOff({ id: mine.id, want: { dev, spec } });
      return;
    }
    if ((made || again)?.live_closed) liveClosed(dev);
    const ok = `Watching ${typeof spec === "string" ? name : windowWords(spec, bandNamer(bands))} with Receiver ${rxName(dev)}`;
    const said = made
      ? addedToast(made, ok)
      : again?.start_error
        ? { text: `${mine!.name} didn't start: ${again.start_error}`, bad: true }
        : { text: ok, bad: false };
    toast(said.text, said.bad);
    await onDone();
  };
  const other = free || others[0] || null;
  const width = +(band.stop_mhz - band.start_mhz).toFixed(1);
  const busy = byHand || holders.length > 0;
  const go = byHand ? "Let it go and watch" : "Start watching";
  const unconfirmed = !!ackFor && !ticked && (outside || !!says);
  // never greyed out for the tick: pressed without it, a button points at it (outside, or here)
  // and says what it needs; it never ticks it
  const told = useTold();
  const watch = (w: Want) => async () => {
    if (!unconfirmed) return start(w);
    if (outside) onNeed?.();
    else told.tell("rd-watch-tick");
  };
  return (
    <div
      ref={box}
      className="m-panel rd-retune"
      role="group"
      aria-labelledby="rd-watch-h"
      onKeyDown={(e) => {
        // Escape closes the panel; the page's own Escape (back to reading) must not run too.
        if (e.key === "Escape") {
          e.stopPropagation();
          onCancel();
        }
      }}
    >
      <p id="rd-watch-h" className="m-line">
        {WHAT_IT_DOES}
      </p>
      {busy && (
        <p className="m-line">
          Receiver {rxName(device)} is{" "}
          {andWords([
            ...(byHand ? ["tuned by hand"] : []),
            ...(holders.length ? [`following ${andWords(holders)}`] : []),
          ])}
          .{byHand && " Watching with it ends listening by hand."}
          {holders.length > 0 &&
            ` ${holders.length === 1 ? "It keeps running" : "They keep running"} beside the watch; if the receiver has to move away from ${holders.length === 1 ? "it" : "them"}, you're asked first.`}
        </p>
      )}
      {ackFor && !outside && says && (
        <div className="m-line">
          <ListenTick
            id="rd-watch-tick"
            says={says}
            warning={kindWarning(S.kindNames, ackFor)}
            checked={ack}
            onChange={setAck}
            told={told}
          />
        </div>
      )}
      {asked && (
        <p className="m-line" role="status">
          {asked.question}
        </p>
      )}
      {trouble &&
        (trouble.slice ? (
          <Refusal
            raw={trouble.text}
            said={`${name} is ${width} MHz wide, more than one receiver hears at once. Watch a slice of it instead:`}
          >
            <ActButton
              size="sm"
              variant="secondary"
              run={watch({ dev: device, spec: trouble.slice! })}
            >
              Watch {trouble.slice[0].toFixed(3)}–{trouble.slice[1].toFixed(3)} MHz
            </ActButton>
          </Refusal>
        ) : (
          <Refusal {...shownRefusal(trouble, go)}>
            {off && (
              <ActButton
                size="sm"
                variant="secondary"
                icon="power"
                run={async () => {
                  await switchOn(off.id);
                  await start(off.want);
                }}
              >
                Switch it on
              </ActButton>
            )}
            {other && trouble.code !== "acknowledge" && !off && (
              <ActButton size="sm" variant="secondary" run={watch({ dev: other, spec: band.id })}>
                Use Receiver {rxName(other)}
              </ActButton>
            )}
          </Refusal>
        ))}
      <div ref={actions} className="m-actions">
        {asked ? (
          <>
            <ActButton variant="primary" icon="antenna" run={() => start(asked, true)}>
              {asked.stops.length ? `Stop ${andWords(asked.stops)} and watch` : "Move it and watch"}
            </ActButton>
            <Button variant="ghost" onClick={() => setAsked(null)}>
              Keep it as it is
            </Button>
          </>
        ) : (
          <>
            {!trouble?.slice && (
              <ActButton
                variant="primary"
                icon="antenna"
                run={watch({ dev: device, spec: band.id })}
              >
                {go}
              </ActButton>
            )}
            {free && busy && (
              <ActButton variant="secondary" run={watch({ dev: free, spec: band.id })}>
                Watch with Receiver {rxName(free)}, which is free
              </ActButton>
            )}
            <Button variant="ghost" onClick={onCancel}>
              Cancel
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
