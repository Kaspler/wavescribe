// Now playing: the one bar for sound, at the foot of every page while something plays (or the ear
// or an internet address has something to say), absent otherwise. What plays (a kept station's
// name, a frequency and its band, or an internet address heard before it is kept), Stop, the
// volume and Mute; for a frequency heard live on this machine, a step down and up by its band's
// channel (⇧↓ ⇧↑ too) and Add as a station where its kind may be added now (the server's table)
// and it isn't kept yet; for a recording, the live sound it paused and Back to live. Its words are
// playingBar.ts's. The bar takes its own room at the foot of the page (a flex row of .app), so it
// never covers anything.
import { useEffect, useRef, useState } from "react";
import { A, backToLive, goOn, MAX_VOLUME, playSource, setMuted, setVolume, stopAudio, switchSource } from "../lib/audio";
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import { type Band, bandLabel } from "../manage/bands";
import { bandAt } from "../manage/dial";
import { defaultStep, stepFrom } from "../manage/tuning";
import { waitsForTerms } from "../lib/waitsForTerms";
import { type Call, EAR_SOURCE, type Ear, earClient, earOf, hearsWords, nearestOffer } from "../radio/ear";
import type { Policies } from "../radio/data";
import { focusAfterKeep, keepMark } from "../radio/keepMark";
import { openNow } from "../lib/kinds";
import { UNLISTED } from "../radio/offers";
import { openKeep } from "../shell/keep";
// a frequency in the same words as the Radio screen names it (446.00625, 92.35)
import { fmtMhz, policiesOf } from "../radio/words";
import { Icon } from "./Icon";
import { type BarRefusal, barView, earName, edgeWords, isTrial, trialNow } from "./playingBar";
import { Button } from "./ui";
import "./nowPlaying.css";

/** One request to /api/manage, refused as the ear's client expects: status, code, data. */
const call: Call = async (method, path, body) => {
  const headers: Record<string, string> = { "X-Wavescribe": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(`/api/manage${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || `${r.status} ${r.statusText}`), { status: r.status, code: typeof data.code === "string" ? data.code : null, data });
  return data;
};
const ear = earClient(call);

/** The band plan, what each kind of radio asks first and where the kept stations are, from the
 * Radio page's own answer: asked once, when the ear first plays here. */
type Info = { bands: Band[]; policies: Policies; receivers?: { stations?: { id: string; mhz: number }[] }[] };
let info: Info | null = null;
let asking: Promise<Info | null> | null = null;
function radioInfo(): Promise<Info | null> {
  asking ??= call("GET", "/radio")
    .then((v) => (info = { bands: (v as Info).bands || [], policies: policiesOf((v as Info).policies, (v as { confirmations?: unknown }).confirmations), receivers: (v as Info).receivers || [] }))
    .catch(() => {
      asking = null; // asked again next time
      return null;
    });
  return asking;
}

/** The name of a station kept at `mhz`, if any: where the radio view had it, else its own. */
function keptNameAt(mhz: number): string | null {
  const near = (f: number) => Math.abs(f - mhz) <= 0.006;
  for (const rx of info?.receivers ?? []) for (const st of rx.stations ?? []) if (near(st.mhz) && S.byId[st.id]) return S.byId[st.id].name;
  return Object.values(S.byId).find((s) => s.fm_mhz?.some(near))?.name ?? null;
}

/** What the bar says of a refusal; nothing for one waiting for the terms of use, which their own
 * panel asks for. */
const refusalOf = (mhz: number, e: unknown): BarRefusal | null => (waitsForTerms(e) ? null : {
  mhz, code: (e as { code?: string | null }).code ?? null, message: (e as Error).message || "",
});

/** Where a step `n` from `mhz` goes on the ear's band (by its channels or raster), or null where
 * it doesn't move (an end of the band). */
function stepOf(e: Ear, band: Band | null, n: number): number | null {
  const mode = e.mode || band?.mode || "nfm";
  const b = band && band.mode === mode ? band : null;
  const range: [number, number] = b ? [b.start_mhz, b.stop_mhz] : [0.5, 6000];
  const to = stepFrom(e.mhz, n, defaultStep(b, mode), b, range);
  return Math.abs(to - e.mhz) < 0.0005 ? null : to;
}

export function NowPlaying() {
  useTopics("audio", "status", "state");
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

  const band = e?.band && info ? info.bands.find((b) => b.id === e.band) ?? null : null;
  const atEdge = edge && e && Math.abs(edge.mhz - e.mhz) < 0.0005 ? edge.text : null;
  // what may be done with the ear's kind now: the server's table, as fresh as the page has it
  const rules = S.kindRules ?? info?.policies ?? null;
  const v = barView({
    sound: { playing: A.playing, label: A.label, replay: A.replay, muted: A.muted, waiting: A.waiting, held: A.held },
    earSource: EAR_SOURCE,
    ear: e,
    stationName: (id) => S.byId[id]?.name ?? null,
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
    nearest: e && info ? nearestOffer(e, (mhz) => bandAt(info!.bands, mhz)?.privacy, (mhz) => fmtMhz(mhz, e.mode), keptNameAt, rules) : null,
    trial: trialNow(S.trials, lastTrial.current, !!lastTrial.current && seen.current.has(lastTrial.current)),
    lastTrial: lastTrial.current,
    trialsKnown: S.trials != null,
  });
  // an address ends at once when the person stops or closes it (it would stop by itself 5 s after
  // nobody listens): two sources never overlap in their ear
  // (a stopped one is forgotten by it, so its Close is said once)
  const endTrial = (id: string) => {
    if (A.playing === id) stopAudio();
    if (lastTrial.current === id) lastTrial.current = null;
    call("DELETE", `/hear/${encodeURIComponent(id)}`).catch(() => {});
    setClosed((n) => n + 1);
  };

  const label = (x: Ear) => {
    // hearing whoever talks: its band
    const b = x.scan && x.band && info ? info.bands.find((y) => y.id === x.band) : null;
    if (b) return bandLabel(b);
    const n = earName(x, (id) => S.byId[id]?.name ?? null), f = `${fmtMhz(x.mhz, x.mode)} MHz`;
    return n ? `${n} · ${f}` : f;
  };
  // asks the server for the last ear again, for Hear again and Back to live: whoever talks on the
  // same channels where it went round them, on the same receiver
  const again = (x: Ear) => async () => {
    try {
      const sc = x.scan ?? lastScan.current;
      if (sc) await ear.scan!({ freqs_mhz: sc.freqs_mhz, mode: sc.mode, acknowledge: false, receiver: x.receiver });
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
  const step = (n: -1 | 1) => {
    const to = n < 0 ? v.can.down && stepOf(e!, band, -1) : v.can.up && stepOf(e!, band, 1);
    if (!e || busy) return;
    // at the band's end: said, never greyed out
    if (to == null || to === false) return setEdge({ mhz: e.mhz, text: edgeWords(n, band ? bandLabel(band) : null) });
    act(() => ear.hear({ mhz: to, mode: e.mode, acknowledge: false }).catch((err) => setRefusal(refusalOf(to, err))));
  };
  // only noise here: the ear goes to the station nearest instead (the person's click)
  const toNearest = () => {
    const n = v.nearest;
    if (!e || !n || busy) return;
    const md = (info && bandAt(info.bands, n.mhz)?.mode) || e.mode;
    act(() => ear.hear({ mhz: n.mhz, mode: md, acknowledge: false }).catch((err) => setRefusal(refusalOf(n.mhz, err))));
  };
  const stop = () => {
    // the person's Stop: the sound, and the ear with it (the only time the page ends the ear), or
    // the internet address it played
    const theEar = A.playing === EAR_SOURCE || A.waiting?.id === EAR_SOURCE || v.kind === "elsewhere";
    const trial = v.trial ?? (isTrial(A.waiting?.id) ? A.waiting!.id : null);
    stopAudio();
    if (theEar) ear.stop().catch(() => {});
    if (trial) endTrial(trial);
  };
  const close = () => (v.trial ? endTrial(v.trial) : ear.stop().catch(() => {}));
  const back = () => {
    const w = A.waiting, x = last.current;
    backToLive(w?.id === EAR_SOURCE && x && (!e || e.stopped) ? again(x) : undefined);
  };
  // Keep: the one Keep. For an address heard before it is kept: once kept, it ends at once and
  // the player goes on with the station it became (where it runs), so two never overlap. For what
  // the ear hears: written by whichever receiver covers it (the ear's own as the fallback); once
  // kept, the bar names it. Either way the focus comes back to the bar.
  const keep = () => {
    const trial = v.kind === "trial" ? v.trial : null;
    if (trial) {
      openKeep({ trial }, {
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
      });
      return;
    }
    if (!e || !info) return;
    const mark = keepMark({
      mhz: e.mhz, mode: e.mode, cls: e.privacy ?? UNLISTED, band: band ? bandLabel(band) : null, name: earName(e, () => null),
      cover: e.receiver, free: null, movable: null, policies: info.policies, retention: null,
    });
    if (!mark) return;
    setRefusal(null);
    openKeep({ mark }, {
      onKept: () => {
        setKept(e.mhz);
        focusAfterKeep(() => document.querySelector<HTMLElement>(".np"));
      },
    });
  };

  // ⇧↑ ⇧↓ step what is heard, from anywhere but a field (a control that used the arrows first
  // keeps them)
  const keys = useRef(step);
  keys.current = step;
  const stepping = v.can.step;
  useEffect(() => {
    if (!stepping) return;
    const on = (k: KeyboardEvent) => {
      if (!k.shiftKey || k.metaKey || k.ctrlKey || k.altKey || k.defaultPrevented) return;
      if (k.key !== "ArrowUp" && k.key !== "ArrowDown") return;
      if ((k.target as HTMLElement).closest?.("input, textarea, select, [contenteditable], [role=dialog]")) return;
      k.preventDefault();
      keys.current(k.key === "ArrowUp" ? 1 : -1);
    };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, [stepping]);

  // told to a screen reader once per change: the region is there before the bar and after it
  const said = <span className="sr-only" role="status">{v.say}</span>;
  if (v.kind === "none") return said;
  const icon = v.kind === "recording" ? "play" : A.muted ? "mute" : "speaker";
  const off = v.kind === "stopped" || v.kind === "elsewhere";
  return (
    <>
    <section className={`np np-${v.kind}`} aria-label="Now playing" tabIndex={-1}>
      <span className={`np-ic${off ? " off" : ""}`} aria-hidden="true"><Icon name={icon} size={17} /></span>
      <div className="np-what">
        <b dir="auto">
          {v.name && <span>{v.name}</span>}
          {v.name && v.freq && " · "}
          {v.freq && <span className="np-f">{v.freq}</span>}
        </b>
        {(v.sub || v.warn || v.note || v.hears || atEdge) && (
          <span className="np-sub">
            {v.sub}
            {v.sub && v.hears && " · "}
            {v.hears && <span className="np-hears">{v.hears}</span>}
            {(v.sub || v.hears) && (v.warn || v.note) && " · "}
            {v.warn && <span className="np-warn">{v.warn}</span>}
            {v.note && <span className="np-note">{v.note}</span>}
            {atEdge && <>{(v.sub || v.hears || v.warn || v.note) && " · "}<span className="np-note" role="status">{atEdge}</span></>}
          </span>
        )}
      </div>
      {v.held && (
        <div className="np-near">
          <Button size="sm" icon="play" onClick={goOn}>Hear it</Button>
        </div>
      )}
      {v.nearest && !v.held && (
        <div className="np-near">
          <Button size="sm" icon="speaker" busy={busy} onClick={toNearest} title={`Hear ${v.nearest.name ? `${v.nearest.name} on ` : ""}${fmtMhz(v.nearest.mhz, e?.mode ?? null)} MHz instead`}>
            {v.nearest.words}
          </Button>
        </div>
      )}
      <div className="np-ctl">
        {v.can.step && (
          <>
            <Button icon="down" aria-label="Down one step" title="Down one step (⇧↓)" disabled={busy} onClick={() => step(-1)} />
            <Button icon="up" aria-label="Up one step" title="Up one step (⇧↑)" disabled={busy} onClick={() => step(1)} />
          </>
        )}
        {v.can.keep && (
          <Button icon="plus" size="sm" busy={busy} onClick={keep}
                  title={v.kind === "trial" ? "Add as a station" : "Add as a station: written whenever a receiver covers it"} aria-label="Add as a station…">
            <span className="np-long">Add as a station…</span><span className="np-short">Add…</span>
          </Button>
        )}
        {v.can.back && <Button size="sm" aria-label="Back to live" onClick={back}><span className="np-long">Back to live</span><span className="np-short">Live</span></Button>}
        {v.can.play && <Button size="sm" icon="play" onClick={() => e && playSource(EAR_SOURCE, label(e))}>Play here</Button>}
        {v.can.again && last.current && <Button size="sm" icon="speaker" onClick={() => playSource(EAR_SOURCE, label(last.current!), again(last.current!))}>Hear again</Button>}
        {v.can.mute && (
          <Button variant="ghost" size="sm" className="np-mute" icon={A.muted ? "mute" : "speaker"} aria-pressed={A.muted} onClick={() => setMuted(!A.muted)}>
            {A.muted ? "Muted" : "Mute"}
          </Button>
        )}
        {v.can.stop && <Button variant="ghost" size="sm" className="np-stop" icon="stop" aria-label="Stop" title="Stop the sound; writing goes on" onClick={stop}><span className="np-long">Stop</span></Button>}
        {v.can.close && <Button variant="ghost" size="sm" icon="close" aria-label="Close" title="Close" onClick={close} />}
        {v.can.volume && (
          <input className="np-vol" type="range" min={0} max={MAX_VOLUME * 100} step={5} value={Math.round(A.volume * 100)}
                 aria-label="Volume" aria-valuetext={`${Math.round(A.volume * 100)}%`} title="Volume, for everything you hear"
                 onChange={(x) => setVolume(+x.target.value / 100)} />
        )}
      </div>
    </section>
    {said}
    </>
  );
}
