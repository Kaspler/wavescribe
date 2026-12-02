// The server streams raw 16-bit mono PCM; it is scheduled on a Web Audio clock. This avoids the
// browsers' media players, which treat endless streams differently (WebKit especially).
import { fetchRead } from "./auth";
import { S, postAction, setNotice, stationsChanged } from "./live";
import { emit } from "./store";
import { type Trial, trialById } from "./trials";

const CUSHION_S = 0.4; // playout delay that absorbs network and chunking jitter
const MAX_AHEAD_S = 3; // live audio never queues more than this: older audio is dropped instead

interface Player {
  id: string | null;
  ctx: AudioContext;
  gain: GainNode;
  abort: AbortController;
  next: number;
  rate: number;
}

// One volume for everything the page plays, the tuner included, remembered in this browser.
const VOLUME_KEY = "ws-listen-volume";
export const MAX_VOLUME = 1.5;
function savedVolume(): number {
  try {
    const v = localStorage.getItem(VOLUME_KEY);
    return v !== null && Number.isFinite(+v) ? Math.min(MAX_VOLUME, Math.max(0, +v)) : 0.8;
  } catch {
    return 0.8;
  }
}

/** What plays: a live source's id (`playing`) or a recording (`replay`), its `label`, the volume
 * and whether the sound is off (`muted`, until the next sound or a change of volume). `waiting`
 * is the live source a recording took the sound from: it plays again when the recording ends,
 * or at once with backToLive(). */
export const A = {
  playing: null as string | null,
  label: "",
  replay: false,
  volume: savedVolume(),
  muted: false,
  waiting: null as { id: string; label: string } | null,
  /** The browser holds the sound back: its audio context stays suspended after the source
   * changed (Safari keeps one made or resumed outside a click so). goOn(), in a click, ends it. */
  held: false,
};
let audio: Player | null = null;

export function setVolume(v: number) {
  A.volume = v;
  A.muted = false;
  if (audio) audio.gain.gain.value = v;
  try {
    localStorage.setItem(VOLUME_KEY, String(v));
  } catch {
    /* private mode: not remembered */
  }
  emit("audio");
}

/** Turns the sound off or on again, leaving the volume as it was. */
export function setMuted(on: boolean) {
  A.muted = on;
  if (audio) audio.gain.gain.value = on ? 0 : A.volume;
  emit("audio");
}

function newPlayer(id: string | null): Player {
  const rate = S.audioRate;
  let ctx: AudioContext;
  try {
    ctx = new AudioContext({ sampleRate: rate }); // no per-chunk resampling
  } catch {
    ctx = new AudioContext();
  }
  ctx.resume(); // must happen inside the click, or autoplay rules block it
  const gain = ctx.createGain();
  gain.gain.value = A.muted ? 0 : A.volume;
  gain.connect(ctx.destination);
  return { id, ctx, gain, abort: new AbortController(), next: 0, rate };
}

function schedule(a: Player, pcm: Int16Array) {
  const buf = a.ctx.createBuffer(1, pcm.length, a.rate);
  const ch = buf.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
  const src = a.ctx.createBufferSource();
  src.buffer = buf;
  src.connect(a.gain);
  const now = a.ctx.currentTime;
  if (a.next < now + 0.02) a.next = now + CUSHION_S; // start, or recover after a gap
  // Live audio only (a replay queues its whole paragraph at once): when the context is suspended
  // (a phone asleep), drop what can't be played instead of queueing it.
  if (a.id !== null && a.next > now + MAX_AHEAD_S) return;
  src.start(a.next);
  a.next += buf.duration;
}

export function stopAudio() {
  if (audio) {
    audio.abort.abort();
    audio.ctx.close();
    audio = null;
  }
  A.held = false;
  A.playing = null;
  A.label = "";
  A.replay = false;
  A.muted = false;
  A.waiting = null;
  emit("audio");
}

export function toggleAudio(id: string) {
  if (A.playing === id) stopAudio();
  else playLive(id);
}

export function playLive(id: string) {
  stopAudio();
  play(begin(id));
}

/** Starts a station that is off and plays it, in one click: the audio context is made inside the
 * click (autoplay rules), and the stream is asked for once the server has started the station.
 * Where the server can, it is started only to play: listening isn't asking for a transcript, and
 * Start writes it down. */
export async function startAndPlay(id: string) {
  stopAudio();
  const a = begin(id);
  const onlyPlay = S.manage && Object.hasOwn(S.byId[id] || {}, "listen_only_run");
  const ok = onlyPlay
    ? await postAction(`/api/manage/stations/${id}/start`, { listen_only: true })
    : await postAction(`/api/stations/${id}/start`);
  if (!ok) {
    if (audio === a) stopAudio();
    return;
  }
  if (onlyPlay) stationsChanged().catch(() => {});
  if (audio === a) play(a);
}

/** Plays live source `id` (its stream at /audio/<id>.pcm), called `label` wherever the page says
 * what plays. With `start`, the stream is asked for only once `start` says yes (it asked the
 * server for what streams there): the audio context is made first, inside the click, so that a
 * browser's autoplay rule lets it sound after the wait; a no or a throw from `start` ends it.
 * Whether it plays. */
export async function playSource(
  id: string,
  label: string,
  start?: () => Promise<boolean>,
): Promise<boolean> {
  stopAudio();
  const a = begin(id);
  A.label = label;
  emit("audio");
  let ok = true;
  if (start) ok = await start().catch(() => false);
  if (audio !== a) return false; // something else took the sound meanwhile
  if (!ok) {
    stopAudio();
    return false;
  }
  play(a);
  return true;
}

/** Plays live source `id` in place of what plays now, on the audio context already sounding:
 * no new context after a network call (Keep's answer), which Safari would keep suspended and
 * silent. Where nothing sounds, as playSource does (the bar then says if the browser holds the
 * sound back). */
export function switchSource(id: string, label: string): Promise<boolean> {
  const old = audio;
  if (!old || old.ctx.state === "closed") return playSource(id, label, async () => true);
  const a: Player = {
    id,
    ctx: old.ctx,
    gain: old.gain,
    abort: new AbortController(),
    next: 0,
    rate: old.rate,
  };
  audio = a; // the old stream's end leaves the sound alone: it isn't the player any more
  old.abort.abort();
  A.playing = id;
  A.label = label;
  A.replay = false;
  A.waiting = null;
  emit("audio");
  play(a);
  return Promise.resolve(true);
}

/** Goes on with the sound the browser held back: inside the person's click, where it may. */
export function goOn() {
  audio?.ctx.resume().catch(() => {});
}

/** How long a context may take to start running before the bar says the browser holds it. */
const HELD_AFTER_MS = 800;

/** Watches whether the browser holds `a`'s sound back, asking it to go on once by itself (which
 * a browser allows only where it would anyway). */
function watchHeld(a: Player) {
  const check = () => {
    const held = audio === a && a.ctx.state === "suspended";
    if (held !== A.held) {
      A.held = held;
      emit("audio");
    }
  };
  a.ctx.onstatechange = check;
  if (a.ctx.state === "suspended") a.ctx.resume().catch(() => {});
  setTimeout(check, HELD_AFTER_MS);
}

/** Ends a recording and plays the live source it took the sound from (`A.waiting`), as
 * playSource does (`start` asks the server for it again first, if it has to). */
export function backToLive(start?: () => Promise<boolean>): Promise<boolean> {
  const w = A.waiting;
  return w ? playSource(w.id, w.label, start) : Promise.resolve(false);
}

function begin(id: string): Player {
  const a = newPlayer(id);
  audio = a;
  A.playing = id;
  A.label = S.byId[id]?.name || id;
  emit("audio");
  return a;
}

/** An internet address heard before it is kept (lib/trials.ts): its id starts so, which no
 * station's does. */
const isTrial = (id: string | null): id is string => !!id && id.startsWith("trial.");

/** What the page says when live sound stops by itself (its stream was refused, or its connection
 * dropped and didn't come back): the server's reason, for a station, as it is where it is a
 * sentence of its own (else after "Audio stopped:"). For an address heard before it is kept,
 * never the stream's own words: nothing where its trial says it stopped, since Now playing says
 * why in the trial's words (Check's sentence for one that never played); otherwise the trial's
 * own error where it has one, or a plain sentence. */
export function stoppedNotice(
  id: string | null,
  message: string,
  trials: readonly Trial[] | null,
): string | null {
  if (!isTrial(id))
    return /^[A-Z].*[.!?]$/s.test(message.trim()) ? message.trim() : `Audio stopped: ${message}`;
  const t = trialById(trials, id);
  // stopped, or no longer listed (forgotten, so ended): Now playing says why
  if (t?.state === "stopped" || (trials && !t)) return null;
  return t?.error
    ? /[.!?]$/.test(t.error)
      ? t.error
      : `${t.error}.`
    : "The address stopped playing.";
}

function play(a: Player) {
  watchHeld(a);
  pump(a)
    .catch((e) => {
      if (e.name !== "AbortError" && audio === a) {
        const said = stoppedNotice(a.id, e.message, S.trials);
        if (said) setNotice(said);
      }
    })
    .finally(() => {
      if (audio === a) stopAudio();
    });
}

/** A dropped connection (no answer at all, or the stream cut off): the stream is asked for again
 * after each of these waits, each longer than the last, and then the page says it stopped. A
 * refusal (an answer with its reason) is never asked again: nothing would change by asking, so
 * its reason is said at once. */
export const DROP_WAITS_MS = [500, 1000, 2000, 4000, 8000];
/** What the page says once a dropped connection didn't come back. */
export const DROPPED_WORDS =
  "The sound's connection dropped and didn't come back. Nothing else stopped; play it again to hear it.";

/** The reason a refusal gives: its sentence, or the `error` of a JSON answer (a token asked for). */
export function refusalWords(status: number, body: string): string {
  const text = body.trim();
  try {
    const o = JSON.parse(text);
    if (o && typeof o.error === "string") return o.error;
  } catch {
    /* a sentence, as the stream's refusals are */
  }
  return text || `the server answered ${status}`;
}

const stopped = (e: unknown) => (e as Error)?.name === "AbortError";

/** The wait before asking again after the `n`th drop in a row (from 0), cut short if the sound
 * stops meanwhile; the end, said, once the waits are all spent. */
function waitAfterDrop(a: Player, n: number): Promise<void> {
  if (n >= DROP_WAITS_MS.length) return Promise.reject(new Error(DROPPED_WORDS));
  return new Promise((ok, no) => {
    const end = () => {
      clearTimeout(t);
      no(new DOMException("stopped", "AbortError"));
    };
    const t = setTimeout(() => {
      a.abort.signal.removeEventListener("abort", end);
      ok();
    }, DROP_WAITS_MS[n]);
    if (a.abort.signal.aborted) end();
    else a.abort.signal.addEventListener("abort", end, { once: true });
  });
}

async function pump(a: Player) {
  for (let drops = 0; ;) {
    let r: Response;
    try {
      r = await fetchRead(`/audio/${a.id}.pcm`, { signal: a.abort.signal, cache: "no-store" });
    } catch (e) {
      if (stopped(e)) throw e;
      await waitAfterDrop(a, drops++); // no answer: the connection dropped
      continue;
    }
    if (!r.ok || !r.body) throw new Error(refusalWords(r.status, await r.text()));
    const reader = r.body.getReader();
    let carry = new Uint8Array(0);
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) return; // ended by the server: the station stopped, or the ear moved on
        if (value.length) drops = 0; // it played: a drop after this is a new spell
        const bytes = new Uint8Array(carry.length + value.length);
        bytes.set(carry);
        bytes.set(value, carry.length);
        const usable = bytes.length - (bytes.length % 2);
        carry = bytes.slice(usable);
        if (usable) schedule(a, new Int16Array(bytes.buffer.slice(0, usable)));
      }
    } catch (e) {
      if (stopped(e)) throw e;
    }
    await waitAfterDrop(a, drops++); // cut off mid-way
  }
}

/** Replays archived utterances back to back (a paragraph from its time, or one search hit). */
export function playReplay(ids: number[], label: string) {
  // live sound waits while it plays, and comes back after it (a recording over a recording keeps
  // the live one waiting)
  const waiting = A.playing ? { id: A.playing, label: A.label } : A.waiting;
  stopAudio();
  const a = newPlayer(null);
  audio = a;
  A.label = label;
  A.replay = true;
  A.waiting = waiting;
  emit("audio");
  (async () => {
    for (const id of ids) {
      const r = await fetchRead(`/api/segments/${id}/audio.pcm`, { signal: a.abort.signal });
      if (!r.ok) throw new Error(await r.text());
      const buf = await r.arrayBuffer();
      schedule(a, new Int16Array(buf.slice(0, buf.byteLength - (buf.byteLength % 2))));
    }
    await new Promise((done) =>
      setTimeout(done, Math.max(0, a.next - a.ctx.currentTime) * 1000 + 150),
    );
  })()
    .catch((e) => {
      if (e.name !== "AbortError" && audio === a) setNotice(`Replay stopped: ${e.message}`);
    })
    .finally(() => {
      if (audio !== a) return;
      if (A.waiting) relive(a, A.waiting);
      else stopAudio();
    });
}

/** The recording ended by itself: the live source it waited for plays again, on the recording's
 * own audio context (made in a click, so no autoplay rule stops it). */
function relive(a: Player, w: { id: string; label: string }) {
  a.id = w.id;
  a.next = 0;
  A.playing = w.id;
  A.label = w.label;
  A.replay = false;
  A.waiting = null;
  emit("audio");
  play(a);
}
