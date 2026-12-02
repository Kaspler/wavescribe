// A soft sound for what a look or a sweep just found (news.ts), made the way Wavescribe's Valve
// alert sound is (make_alert_sounds.py's valve_note: even harmonics on two oscillators a hair
// apart, a fast attack, an exponential decay, a low-pass at 2300 Hz), but one short note, well
// under the alerts' loudness: up a fifth for something new, one note for something back, a lower
// one for something not seen, a quieter one for a check. It sounds only while the Radio screen is
// in front (shown, and its window has the focus), never in a hidden window, and not at all once
// muted by the toggle beside the scale; the choice is this browser's (a convenience: it may
// forget). Nothing here records or sends anything.
import type { NewsKind } from "./news";

/** Where this browser keeps that the find sound was muted. */
export const FIND_SOUND_KEY = "wavescribe.radio.findSound";

/** Whether the find sound is on: it is, unless muted here. */
export function findSoundOn(): boolean {
  try {
    return localStorage.getItem(FIND_SOUND_KEY) !== "off";
  } catch {
    return true;
  }
}
export function setFindSound(on: boolean) {
  try {
    localStorage.setItem(FIND_SOUND_KEY, on ? "on" : "off");
  } catch {
    /* for this visit only */
  }
}

/** Whether a sound may play now: the page is shown and its window has the focus. */
export const inFront = () =>
  typeof document !== "undefined" && document.visibilityState === "visible" && document.hasFocus();

/** Each kind's notes (Hz, and when each starts, in s) and how loud, against the alerts' 0.37. */
export const FIND_NOTES: Record<NewsKind, { notes: [number, number][]; gain: number }> = {
  new: {
    notes: [
      [587.33, 0],
      [880, 0.12],
    ],
    gain: 0.07,
  },
  back: { notes: [[880, 0]], gain: 0.06 },
  gone: { notes: [[440, 0]], gain: 0.05 },
  still: { notes: [[587.33, 0]], gain: 0.035 },
};

const HARMONICS: [number, number][] = [
  [1, 1.0],
  [2, 0.32],
  [3, 0.1],
  [4, 0.05],
];
const DETUNE = 2 ** (4 / 1200);
const LENGTH_S = 0.45,
  DECAY_S = 0.14,
  ATTACK_S = 0.012;

let ctx: AudioContext | null = null;

/** Plays one kind's note, where it may (on, in front); whether it was asked to play. */
export function playFind(kind: NewsKind): boolean {
  if (!findSoundOn() || !inFront() || typeof AudioContext === "undefined") return false;
  try {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") void ctx.resume().catch(() => {});
    const { notes, gain } = FIND_NOTES[kind],
      t0 = ctx.currentTime + 0.01;
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = 2300;
    lp.connect(ctx.destination);
    for (const [pitch, at] of notes) {
      const env = ctx.createGain(),
        s = t0 + at;
      env.gain.setValueAtTime(0, s);
      env.gain.linearRampToValueAtTime(gain, s + ATTACK_S);
      // exp(-t / decay), as the valve note decays
      env.gain.setTargetAtTime(0, s + ATTACK_S, DECAY_S);
      env.connect(lp);
      const sum = HARMONICS.reduce((a, [, l]) => a + l, 0) * 2;
      for (const d of [1, DETUNE])
        for (const [h, level] of HARMONICS) {
          const o = ctx.createOscillator(),
            g = ctx.createGain();
          o.frequency.value = pitch * d * h;
          g.gain.value = level / sum;
          o.connect(g).connect(env);
          o.start(s);
          o.stop(s + LENGTH_S + 0.05);
        }
    }
    return true;
  } catch {
    return false;
  }
}

/** The decay the notes are shaped with, for the tests. */
export const FIND_SHAPE = { LENGTH_S, DECAY_S, ATTACK_S };
