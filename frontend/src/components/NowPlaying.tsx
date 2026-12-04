// Now playing: the one bar for sound, at the foot of every page while something plays (or the ear
// or an internet address has something to say), absent otherwise. What plays (a kept station's
// name, a frequency and its band, or an internet address heard before it is kept), Stop, the
// volume and Mute. For a frequency heard live on this machine it is the tuner: the frequency large
// and typed over (Enter), a step down and up (↓ ↑ from anywhere a control doesn't use them; Shift
// for ten), the step chosen (the band's own first; radio/steps.ts), the receiver, a receiver lent
// to it with Keep and Send it back, and Add as a station where its kind may be added now (the
// server's table) and it isn't kept yet; Escape or ⌘. stops. For a recording, the live sound it
// paused and Back to live. Its words are playingBar.ts's. The bar takes its own room at the foot
// of the page (a flex row of .app), so it never covers anything. The one panel a hear may need
// (radio/HearAskDialog.tsx) lives here, so that it is there on every page.
import { useEffect, useRef, useState } from "react";
import {
  A,
  backToLive,
  goOn,
  MAX_VOLUME,
  playSource,
  setMuted,
  setVolume,
  stopAudio,
  switchSource,
} from "../lib/audio";
import { S } from "../lib/live";
import { emit, useTopics } from "../lib/store";
import { type Band, bandLabel } from "../manage/bands";
import { bandAt } from "../manage/dial";
import { api, v1 } from "../lib/http";
import { waitsForTerms } from "../lib/waitsForTerms";
import {
  EAR_SOURCE,
  EAR_STOPPED,
  type Ear,
  earOf,
  earRefusalOf,
  type HearAsk,
  hearsWords,
  nearestOffer,
  openSquelch,
  squelchStep,
} from "../radio/ear";
import { OpenSquelch, SubLine } from "./BarLine";
import { goTo } from "../radio/goto";
import { hearByRules } from "../radio/hearAsk";
import { HearAskDialog } from "../radio/HearAskDialog";
import { chooseStep, STEP_TOPIC, stepNow, stepped, stepsThere } from "../radio/steps";
import { stepOf as stepValue, stepReach } from "../radio/tune";
import { reachOf } from "../lib/reach";
import { ear, type Policies } from "../radio/data";
import { focusAfterKeep, keepMark } from "../radio/keepMark";
import { openNow } from "../lib/kinds";
import { hearNote, UNLISTED } from "../radio/offers";
import { openKeep } from "../shell/keep";
// a frequency in the same words as the Radio screen names it (446.00625, 92.35)
import { fmtMhz, mhzWords, policiesOf } from "../radio/words";
import { Icon } from "./Icon";
import {
  type BarRefusal,
  barView,
  earName,
  edgeWords,
  isTrial,
  opensAt,
  trialNow,
} from "./playingBar";
import { BAR_SAID_TOPIC, barSaid, barSay } from "./barSaid";
import { keepHere, loanLine } from "../radio/loan";
import { SaveHere } from "../radio/SaveHere";
import { Button, Select } from "./ui";
import "./nowPlaying.css";

/** The band plan, what each kind of radio asks first and where the kept stations are, from the
 * radio view (GET /api/v1/radio): asked once, when the ear first plays here. */
type Info = {
  bands: Band[];
  policies: Policies;
  receivers?: {
    id: string;
    tunes_mhz?: number[][];
    stations?: { id: string; mhz: number }[];
  }[];
};
let info: Info | null = null;
let asking: Promise<Info | null> | null = null;
function radioInfo(): Promise<Info | null> {
  asking ??= (v1("GET", "/api/v1/radio") as Promise<unknown>)
    .then(
      (v) =>
        (info = {
          bands: (v as Info).bands || [],
          policies: policiesOf(
            (v as Info).policies,
            (v as { confirmations?: unknown }).confirmations,
          ),
          receivers: (v as Info).receivers || [],
        }),
    )
    .catch(() => {
      asking = null; // asked again next time
      return null;
    });
  return asking;
}

/** The receiver playing what the ear hears where it is lent (to Hear it, or to be looked at there,
 * as the radio view says it now), else null: one at its saved place. */
async function lentHere(e: Pick<Ear, "receiver" | "loan">): Promise<string | null> {
  const rx = e.receiver;
  if (!rx) return null;
  if (e.loan?.receiver === rx) return rx;
  try {
    const v = await v1("GET", "/api/v1/radio");
    return v.receivers?.some((r) => r.id === rx && r.loan) ? rx : null;
  } catch {
    return null; // "any" then: the receiver that covers it writes it
  }
}

/** The name of a station kept at `mhz`, if any: where the radio view had it, else its own. */
function keptNameAt(mhz: number): string | null {
  const near = (f: number) => Math.abs(f - mhz) <= 0.006;
  for (const rx of info?.receivers ?? [])
    for (const st of rx.stations ?? [])
      if (near(st.mhz) && S.byId[st.id]) return S.byId[st.id].name;
  return Object.values(S.byId).find((s) => s.fm_mhz?.some(near))?.name ?? null;
}

/** What the bar says of a refusal; nothing for one waiting for the terms of use, which their own
 * panel asks for. */
const refusalOf = (mhz: number, e: unknown): BarRefusal | null =>
  waitsForTerms(e)
    ? null
    : {
        mhz,
        code: (e as { code?: string | null }).code ?? null,
        message: (e as Error).message || "",
      };

/** The ear's kind of signal, and its band where it is heard that band's way (the step goes by its
 * channels or raster there). */
const tuneOf = (e: Ear, band: Band | null) => {
  const mode = e.mode || band?.mode || "nfm";
  return { mode, b: band && band.mode === mode ? band : null };
};
/** Where `n` steps from the ear go by the step chosen (radio/steps.ts), or null at an end. */
function stepOf(e: Ear, band: Band | null, n: number): number | null {
  const { mode, b } = tuneOf(e, band);
  return stepped(e.mhz, n, b, mode, stepReach(info?.receivers ?? [], e.receiver));
}

export function NowPlaying() {
  useTopics("audio", "status", "state", BAR_SAID_TOPIC, STEP_TOPIC);
  // the frequency being typed over, until Enter or Escape
  const [draft, setDraft] = useState<string | null>(null);
  // why a click on the Radio page didn't play, said here for a while (barSaid.ts)
  const told = barSaid();
  const [refusal, setRefusal] = useState<BarRefusal | null>(null);
  const [kept, setKept] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  // a step pressed at the band's end, said in the bar while the ear stays where it was
  const [edge, setEdge] = useState<{ mhz: number; text: string } | null>(null);
  const [, setInfo] = useState<Info | null>(info);
  const e = S.manage ? earOf(S.status?.ear) : null;
  // the last ear heard: Back to live and Hear again ask for it again where the server let it go
  const last = useRef<Ear | null>(null);
  if (e) last.current = e;
  // and the channels it went round, if it heard whoever talks (a stopped ear says none)
  const lastScan = useRef<Ear["scan"]>(null);
  if (e && !e.stopped) lastScan.current = e.scan;
  // the internet address played in this window: while it plays, waits under a recording, or says
  // why it stopped until closed; something else played lets it go. The ids the status has listed,
  // so that one it lists no more reads as ended (and one just asked for, not yet listed, doesn't)
  const lastTrial = useRef<string | null>(null);
  if (isTrial(A.playing)) lastTrial.current = A.playing;
  else if (A.playing || (A.replay && A.waiting?.id !== lastTrial.current)) lastTrial.current = null;
  const seen = useRef(new Set<string>());
  for (const t of S.trials ?? []) seen.current.add(t.id);
  const [, setClosed] = useState(0);
  useEffect(() => {
    if (e && !info) radioInfo().then(setInfo);
  }, [!!e]);
  // a new ear (from the Radio page) starts with nothing refused
  useEffect(() => setRefusal(null), [e?.started, e?.mhz]);

  const band = e?.band && info ? (info.bands.find((b) => b.id === e.band) ?? null) : null;
  const atEdge = edge && e && Math.abs(edge.mhz - e.mhz) < 0.0005 ? edge.text : null;
  // what may be done with the ear's kind now: the server's table, as fresh as the page has it
  const rules = S.kindRules ?? info?.policies ?? null;
  const v = barView({
    sound: {
      playing: A.playing,
      label: A.label,
      replay: A.replay,
      muted: A.muted,
      waiting: A.waiting,
      held: A.held,
    },
    earSource: EAR_SOURCE,
    ear: e,
    stationName: (id) => S.byId[id]?.name ?? null,
    stationFreq: (id) => {
      const f = S.byId[id]?.fm_mhz?.[0];
      return f == null ? null : fmtMhz(f, f >= 87.5 && f <= 108 ? "wfm" : null);
    },
    bandName: (id) => {
      const b = info?.bands.find((x) => x.id === id);
      return b ? bandLabel(b) : null;
    },
    fmt: fmtMhz,
    open: !e || !info ? null : openNow(rules, e.privacy ?? UNLISTED, "add"),
    kept,
    refusal,
    here: !!S.manage,
    steps: e ? { down: stepOf(e, band, -1), up: stepOf(e, band, 1) } : { down: null, up: null },
    // the class at the station nearest as the band plan says it: none offered until it is known
    hears: e ? hearsWords(e) : null,
    hearNote: e ? hearNote(rules, e.privacy) : null,
    nearest:
      e && info
        ? nearestOffer(
            e,
            (mhz) => bandAt(info!.bands, mhz)?.privacy,
            (mhz) => fmtMhz(mhz, e.mode),
            keptNameAt,
            rules,
          )
        : null,
    trial: trialNow(
      S.trials,
      lastTrial.current,
      !!lastTrial.current && seen.current.has(lastTrial.current),
    ),
    lastTrial: lastTrial.current,
    trialsKnown: S.trials != null,
  });
  // an address ends at once when the person stops or closes it (it would stop by itself 5 s after
  // nobody listens): two sources never overlap in their ear
  // (a stopped one is forgotten by it, so its Close is said once)
  const endTrial = (id: string) => {
    if (A.playing === id) stopAudio();
    if (lastTrial.current === id) lastTrial.current = null;
    v1("DELETE", "/api/v1/hear/{id}", { params: { id } }).catch(() => {});
    setClosed((n) => n + 1);
  };

  const label = (x: Ear) => {
    // hearing whoever talks: its band
    const b = x.scan && x.band && info ? info.bands.find((y) => y.id === x.band) : null;
    if (b) return bandLabel(b);
    const n = earName(x, (id) => S.byId[id]?.name ?? null),
      f = mhzWords(x.mhz, x.mode, x.band);
    return n ? `${n} · ${f}` : f;
  };
  // asks the server for the last ear again, for Hear again and Back to live: whoever talks on the
  // same channels where it went round them, on the same receiver
  const again = (x: Ear) => async () => {
    try {
      const sc = x.scan ?? lastScan.current;
      if (sc)
        await ear.scan!({
          freqs_mhz: sc.freqs_mhz,
          mode: sc.mode,
          acknowledge: null,
          receiver: x.receiver,
        });
      else await ear.hear({ mhz: x.mhz, mode: x.mode, acknowledge: false });
      return true;
    } catch (err) {
      setRefusal(refusalOf(x.mhz, err));
      return false;
    }
  };
  const act = async (f: () => Promise<unknown>) => {
    setBusy(true);
    setRefusal(null);
    try {
      await f();
    } finally {
      setBusy(false);
    }
  };
  const step = (n: number) => {
    const to = n < 0 ? v.can.down && stepOf(e!, band, n) : v.can.up && stepOf(e!, band, n);
    if (!e || busy) return;
    // at the band's end: said, never greyed out
    if (to == null || to === false)
      return setEdge({ mhz: e.mhz, text: edgeWords(n, band ? bandLabel(band) : null) });
    act(() =>
      ear
        .hear({ mhz: to, mode: e.mode, acknowledge: false, ...squelchStep(e.mhz, to, e.mode) })
        .catch((err) => setRefusal(refusalOf(to, err))),
    );
  };
  // only noise here: the ear goes to the station nearest instead (the person's click)
  const toNearest = () => {
    const n = v.nearest;
    if (!e || !n || busy) return;
    const md = (info && bandAt(info.bands, n.mhz)?.mode) || e.mode;
    act(() =>
      ear
        .hear({ mhz: n.mhz, mode: md, acknowledge: false })
        .catch((err) => setRefusal(refusalOf(n.mhz, err))),
    );
  };
  const stop = () => {
    // the person's Stop: the sound, and the ear with it (the only time the page ends the ear), or
    // the internet address it played
    const theEar =
      A.playing === EAR_SOURCE || A.waiting?.id === EAR_SOURCE || v.kind === "elsewhere";
    const trial = v.trial ?? (isTrial(A.waiting?.id) ? A.waiting!.id : null);
    stopAudio();
    if (theEar) {
      ear.stop().catch(() => {});
      emit(EAR_STOPPED);
    }
    if (trial) endTrial(trial);
    barSay("");
  };
  const close = () => (v.trial ? endTrial(v.trial) : ear.stop().catch(() => {}));
  // a receiver lent to what you hear (radio/loan.ts): it goes back with Stop or Send it back, or
  // stays where it is with Keep receiver here, which the server says the cost of
  const loan =
    e && !e.stopped && (v.kind === "ear" || v.kind === "elsewhere") ? (e.loan ?? null) : null;
  const keepRx = () =>
    act(async () => {
      try {
        const r = await keepHere(api);
        if (r.words) barSay(r.words);
      } catch (err) {
        setRefusal(refusalOf(e!.mhz, err));
      }
    });
  const back = () => {
    const w = A.waiting,
      x = last.current;
    backToLive(w?.id === EAR_SOURCE && x && (!e || e.stopped) ? again(x) : undefined);
  };
  // Keep: the one Keep. For an address heard before it is kept: once kept, it ends at once and
  // the player goes on with the station it became (where it runs), so two never overlap. For what
  // the ear hears: written by whichever receiver covers it (the ear's own as the fallback); once
  // kept, the bar names it. Either way the focus comes back to the bar.
  const keep = async () => {
    const trial = v.kind === "trial" ? v.trial : null;
    if (trial) {
      openKeep(
        { trial },
        {
          onKept: (st) => {
            // the station it became plays on the sound already playing (no new audio context after
            // the network call, which Safari would hold back), then the address ends
            if ((st as { running?: boolean }).running) {
              if (A.playing === trial) switchSource(st.id, st.name);
              else playSource(st.id, st.name, async () => true);
            }
            endTrial(trial);
            focusAfterKeep(() => document.querySelector<HTMLElement>(".np"));
          },
        },
      );
      return;
    }
    if (!e || !info) return;
    // its receiver lent where it plays (to Hear it, or to be looked at there): Add sends that
    // receiver, which stays there to write it, never "any"
    const lent = await lentHere(e);
    const mark = keepMark({
      mhz: e.mhz,
      mode: e.mode,
      cls: e.privacy ?? UNLISTED,
      band: band ? bandLabel(band) : null,
      auto: band?.auto_note ?? null,
      name: earName(e, () => null),
      cover: e.receiver,
      lent,
      free: null,
      movable: null,
      policies: info.policies,
      retention: null,
    });
    if (!mark) return;
    setRefusal(null);
    openKeep(
      { mark },
      {
        onKept: () => {
          setKept(e.mhz);
          focusAfterKeep(() => document.querySelector<HTMLElement>(".np"));
        },
      },
    );
  };

  // a frequency typed over the bar's: heard by the rules of a click (radio/hearAsk.ts), the one
  // panel asked where it needs one, what can't play said here
  const hearTyped = (text: string) => {
    // read as Go to reads it, but whether a receiver reaches it is the server's to say, in its own
    // words: the page only offers the kHz the same digits name (a broadcast channel below 30 MHz,
    // or where only the kHz is in reach), never taken unasked
    const bands = info?.bands ?? [];
    const g = goTo(text, [], bands);
    setDraft(null);
    if (!g || !e) return;
    if ("error" in g) return barSay(g.error);
    // the kHz offered only where a receiver here reaches it; with none known, as the digits read
    const rxs = info?.receivers ?? [];
    const reached = rxs.length
      ? goTo(
          text,
          rxs.map((r) => reachOf(r.tunes_mhz)),
          bands,
        )
      : g;
    const offer = reached?.offer;
    const khz = offer ? +(offer.mhz * 1000).toFixed(3) : 0;
    const goThere = offer ? { label: "Go there", run: () => hearTyped(`${khz}k`) } : undefined;
    const offered = offer ? (offer.words ?? `If you meant ${khz} kHz, type ${khz}k.`) : "";
    let spoke = false;
    const b = info ? (bandAt(info.bands, g.mhz) ?? null) : null,
      mode = b?.mode ?? e.mode,
      f = fmtMhz(g.mhz, mode);
    void hearByRules(
      {
        hear: async (req: HearAsk) => {
          try {
            await ear.hear(req);
            return null;
          } catch (err) {
            if (waitsForTerms(err)) return null;
            return earRefusalOf(req.mhz, err as Parameters<typeof earRefusalOf>[1]);
          }
        },
        // the server's sentence, then the offer beside it
        say: (t) => {
          spoke = true;
          barSay(offered ? `${t} ${offered}` : t, undefined, goThere);
        },
        remember: (take) => {
          v1("POST", "/api/v1/radio/ear/take", { body: { take } }).catch(() => {});
        },
      },
      { mhz: g.mhz, mode, acknowledge: false, label: f, f, name: null, kind: b?.privacy ?? null },
    ).then(() => {
      // it plays: the offer alone
      if (offered && !spoke) barSay(offered, undefined, goThere);
    });
  };
  // ↑ ↓ step what is heard (Shift: ten), from anywhere a control doesn't use them first (a
  // receiver's handle keeps them for its window); Escape, where nothing else takes it, or ⌘.
  // stops it
  const keys = useRef(step);
  keys.current = step;
  const stopKey = useRef(stop);
  stopKey.current = stop;
  const can = useRef(v.can);
  can.current = v.can;
  // the page's own Escape (back, in App.tsx) leaves a key this has taken
  useEffect(() => {
    const on = (k: KeyboardEvent) => {
      const stepping = can.current.step,
        stoppable = can.current.stop;
      if ((!stepping && !stoppable) || k.defaultPrevented || k.ctrlKey || k.altKey) return;
      const t = k.target as HTMLElement;
      if (
        (k.key === "Escape" &&
          !k.metaKey &&
          !t.closest?.(
            "input, textarea, select, [contenteditable], [role=dialog], dialog, [role=menu]",
          )) ||
        (k.metaKey && k.key === ".")
      ) {
        if (!stoppable) return;
        k.preventDefault();
        return stopKey.current();
      }
      if (!stepping || k.metaKey || (k.key !== "ArrowUp" && k.key !== "ArrowDown")) return;
      if (
        t.closest?.(
          "input, textarea, select, [contenteditable], [role=dialog], dialog, [role=listbox], [role=menu]",
        )
      )
        return;
      // a receiver's handle keeps ↑ ↓ for its window; Shift with them steps what you hear
      if (!k.shiftKey && t.closest?.("[role=slider]")) return;
      k.preventDefault();
      keys.current((k.key === "ArrowUp" ? 1 : -1) * (k.shiftKey ? 10 : 1));
    };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, []);
  const tune = e ? tuneOf(e, band) : null;

  // told to a screen reader once per change: the region is there before the bar and after it
  const said = (
    <>
      <span className="sr-only" role="status">
        {v.say}
      </span>
      <HearAskDialog />
    </>
  );
  if (v.kind === "none" && told) {
    return (
      <>
        <section className="np np-said" aria-label="Now playing" tabIndex={-1}>
          <span className="np-ic off" aria-hidden="true">
            <Icon name="speaker" size={17} />
          </span>
          <div className="np-what">
            <span className="np-sub np-told" role="status" key={told.n}>
              {told.text}
            </span>
          </div>
          <div className="np-ctl">
            <Button
              variant="ghost"
              size="sm"
              icon="close"
              aria-label="Close"
              title="Close"
              onClick={() => barSay("")}
            />
          </div>
        </section>
        {said}
      </>
    );
  }
  if (v.kind === "none") return said;
  const icon = v.kind === "recording" ? "play" : A.muted ? "mute" : "speaker";
  const off = v.kind === "stopped" || v.kind === "elsewhere";
  return (
    <>
      <section className={`np np-${v.kind}`} aria-label="Now playing" tabIndex={-1}>
        <span className={`np-ic${off ? " off" : ""}`} aria-hidden="true">
          <Icon name={icon} size={17} />
        </span>
        <div className="np-what">
          <b dir="auto">
            {v.name && <span>{v.name}</span>}
            {v.name && v.freq && " · "}
            {v.freq && v.can.step && e ? (
              // the tuner's frequency: typed over, Enter goes there, Escape leaves it as it was
              <span className="np-f np-tune">
                <input
                  className="np-fin"
                  value={draft ?? fmtMhz(e.mhz, e.mode)}
                  inputMode="decimal"
                  spellCheck={false}
                  size={Math.max(4, (draft ?? fmtMhz(e.mhz, e.mode)).length)}
                  style={{
                    width: `${Math.max(4, (draft ?? fmtMhz(e.mhz, e.mode)).length) + 0.5}ch`,
                  }}
                  aria-label="Frequency in MHz: type another and press Enter"
                  title="Type another frequency and press Enter"
                  onFocus={(x) => x.currentTarget.select()}
                  onChange={(x) => setDraft(x.target.value)}
                  onBlur={() => setDraft(null)}
                  onKeyDown={(x) => {
                    if (x.key === "Enter") {
                      x.preventDefault();
                      hearTyped(x.currentTarget.value);
                      x.currentTarget.blur();
                    } else if (x.key === "Escape") {
                      x.preventDefault();
                      setDraft(null);
                      x.currentTarget.blur();
                    }
                  }}
                />
                <span className="np-unit" aria-hidden="true">
                  MHz
                </span>
              </span>
            ) : (
              v.freq && <span className="np-f">{v.freq}</span>
            )}
          </b>
          <SubLine v={v} atEdge={atEdge} />
          {loan && <span className="np-sub np-loan">{loanLine(loan)}</span>}
          {told && (
            <span className="np-sub np-told" role="status" key={told.n}>
              {told.text}
              {told.act && (
                <>
                  {" "}
                  <button type="button" className="rd-link" onClick={told.act.run}>
                    {told.act.label}
                  </button>
                </>
              )}
            </span>
          )}
        </div>
        {v.held && (
          <div className="np-near">
            <Button size="sm" icon="play" onClick={goOn}>
              Hear it
            </Button>
          </div>
        )}
        {opensAt(v, e) != null && !v.held && e && (
          <OpenSquelch
            busy={busy}
            press={() =>
              act(() =>
                openSquelch((r) => ear.hear(r), e, v.freq ?? "").catch((err) =>
                  setRefusal(refusalOf(e.mhz, err)),
                ),
              )
            }
          />
        )}
        {v.nearest && !v.held && (
          <div className="np-near">
            <Button
              size="sm"
              icon="speaker"
              busy={busy}
              onClick={toNearest}
              title={`Hear ${v.nearest.name ? `${v.nearest.name} on ` : ""}${fmtMhz(v.nearest.mhz, e?.mode ?? null)} MHz instead`}
            >
              {v.nearest.words}
            </Button>
          </div>
        )}
        <div className="np-ctl">
          {v.can.step && tune && (
            <>
              <Button
                icon="down"
                aria-label="Down one step"
                title="Down one step (↓; Shift for ten)"
                disabled={busy}
                onClick={() => step(-1)}
              />
              <Button
                icon="up"
                aria-label="Up one step"
                title="Up one step (↑; Shift for ten)"
                disabled={busy}
                onClick={() => step(1)}
              />
              <Select
                className="np-step"
                aria-label="Step"
                title="How far a step goes"
                value={String(stepNow(tune.b, tune.mode))}
                options={stepsThere(tune.b, tune.mode).map(
                  (o) => [o.value, o.label] as [string, string],
                )}
                onChange={(x) => chooseStep(tune.b, tune.mode, stepValue(x.target.value))}
              />
            </>
          )}
          {loan && (
            <>
              <Button
                size="sm"
                busy={busy}
                onClick={keepRx}
                title={`Receiver ${loan.receiver.toUpperCase()} stays here after you stop; what it was doing waits until a receiver covers it`}
              >
                <span className="np-long">Keep receiver {loan.receiver.toUpperCase()} here</span>
                <span className="np-short">Keep {loan.receiver.toUpperCase()}</span>
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={stop}
                title={`Stops listening; receiver ${loan.receiver.toUpperCase()} goes back to what it was doing`}
              >
                Send it back
              </Button>
            </>
          )}
          {v.can.keep && (
            <Button
              icon="plus"
              size="sm"
              busy={busy}
              onClick={keep}
              title={
                v.kind === "trial"
                  ? "Add as a station"
                  : "Add as a station: written whenever a receiver covers it"
              }
              aria-label="Add as a station…"
            >
              <span className="np-long">Add as a station…</span>
              <span className="np-short">Add…</span>
            </Button>
          )}
          {/* a frequency heard live can be saved in Found, to look at later */}
          {v.can.step && e && <SaveHere mhz={e.mhz} name={v.name ?? null} />}
          {v.can.back && (
            <Button size="sm" aria-label="Back to live" onClick={back}>
              <span className="np-long">Back to live</span>
              <span className="np-short">Live</span>
            </Button>
          )}
          {v.can.play && (
            <Button size="sm" icon="play" onClick={() => e && playSource(EAR_SOURCE, label(e))}>
              Play here
            </Button>
          )}
          {v.can.again && last.current && (
            <Button
              size="sm"
              icon="speaker"
              onClick={() => playSource(EAR_SOURCE, label(last.current!), again(last.current!))}
            >
              Hear again
            </Button>
          )}
          {v.can.mute && (
            <Button
              variant="ghost"
              size="sm"
              className="np-mute"
              icon={A.muted ? "mute" : "speaker"}
              aria-pressed={A.muted}
              onClick={() => setMuted(!A.muted)}
            >
              {A.muted ? "Muted" : "Mute"}
            </Button>
          )}
          {v.can.stop && (
            <Button
              variant="ghost"
              size="sm"
              className="np-stop"
              icon="stop"
              aria-label="Stop"
              title="Stop the sound; writing goes on"
              onClick={stop}
            >
              <span className="np-long">Stop</span>
            </Button>
          )}
          {v.can.close && (
            <Button
              variant="ghost"
              size="sm"
              icon="close"
              aria-label="Close"
              title="Close"
              onClick={close}
            />
          )}
          {v.can.volume && (
            <input
              className="np-vol"
              type="range"
              min={0}
              max={MAX_VOLUME * 100}
              step={5}
              value={Math.round(A.volume * 100)}
              aria-label="Volume"
              aria-valuetext={`${Math.round(A.volume * 100)}%`}
              title="Volume, for everything you hear"
              onChange={(x) => setVolume(+x.target.value / 100)}
            />
          )}
        </div>
      </section>
      {said}
    </>
  );
}
