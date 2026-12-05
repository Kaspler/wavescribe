// How long the store keeps what is heard (Settings → Storage and privacy, How long it's kept), as
// the server writes it in `store.retention`: `audio_days` a number of days or "never" (speech
// audio is not recorded; null: this run records none, and `audio_off` says why), `text_days` a
// number of days or "keep" (no age limit). 0 is neither: an older server wrote 0 for both, read
// the same here. Also what the form's Save sends, which refuses 0 as the server does. Pure, so
// the node tests read it directly.

import { num, obj } from "./guards";

export interface Retention {
  recording: boolean;
  audio_days: number | "never" | null;
  audio_max_gb?: number | null;
  text_days: number | "keep" | null;
  audio_off?: string | null;
}

/** `store.retention` as GET /api/v1/health says it, read; null where it says none (a run with
 * no store) or can't be read. */
export function retentionOf(health: unknown): Retention | null {
  const r = obj(obj(obj(health)?.store)?.retention);
  if (typeof r?.recording !== "boolean") return null;
  const audio = r.audio_days,
    text = r.text_days;
  return {
    recording: r.recording,
    audio_days: audio === "never" ? audio : num(audio),
    audio_max_gb: num(r.audio_max_gb),
    text_days: text === "keep" ? text : num(text),
    audio_off: typeof r.audio_off === "string" ? r.audio_off : null,
  };
}

type Days =
  | { audio_days?: Retention["audio_days"] | 0; text_days?: Retention["text_days"] | 0 }
  | null
  | undefined;

/** Speech audio's days as a number; null where none is recorded ("never", or none this run). */
export function audioDaysOf(r: Days): number | null {
  const d = r?.audio_days;
  return typeof d === "number" && d > 0 ? d : null;
}

/** Text's days as a number; null with no age limit ("keep") or where it isn't known. */
export function textDaysOf(r: Days): number | null {
  const d = r?.text_days;
  return typeof d === "number" && d > 0 ? d : null;
}

/** Whether text is kept with no age limit (and an older server's 0). */
export const textKeptAlways = (r: Days): boolean => r?.text_days === "keep" || r?.text_days === 0;

/** Whether speech audio is not recorded by choice (an older server's 0 too); false where this
 * run records none, which `audio_off` says. */
export const audioNever = (r: Days): boolean => r?.audio_days === "never" || r?.audio_days === 0;

// What the form says when Save can't send what it holds; nothing is changed then.
export const AUDIO_ZERO =
  "Days kept must be more than 0, so nothing was changed. To record no speech audio, tick Never.";
export const TEXT_ZERO =
  "Days kept must be more than 0, so nothing was changed. To keep text with no age limit, tick No age limit.";
export const AUDIO_EMPTY =
  "No number of days was given for speech audio, so nothing was changed. Type the days, or tick Never.";
export const TEXT_EMPTY =
  "No number of days was given for text, so nothing was changed. Type the days, or tick No age limit.";
/** The most days each is kept, as the store takes them (retention.py) and /api/v1 refuses more. */
export const AUDIO_DAYS_MAX = 3650;
export const TEXT_DAYS_MAX = 36500;
export const AUDIO_TOO_LONG = `Speech audio can be kept at most ${AUDIO_DAYS_MAX} days, so nothing was changed.`;
export const TEXT_TOO_LONG = `Text can be kept at most ${TEXT_DAYS_MAX} days, so nothing was changed.`;

/** The form as the person left it: each number as typed, and the two ticks. */
export interface RetentionForm {
  audioNever: boolean;
  audioDays: string;
  audioGb: string;
  textKeep: boolean;
  textDays: string;
}

/** The form as it opens, from what the server says now. */
export function retentionForm(r: Partial<Retention> | null | undefined): RetentionForm {
  const n = (v: number | null) => (v === null ? "" : String(v));
  return {
    audioNever: audioNever(r),
    audioDays: n(audioDaysOf(r)),
    audioGb: String(r?.audio_max_gb ?? 0),
    textKeep: textKeptAlways(r),
    textDays: n(textDaysOf(r)),
  };
}

export type RetentionBody = {
  audio_days: number | "never" | null;
  audio_max_gb: number | null;
  text_days: number | "keep" | null;
};

/** What Save sends (`POST /retention`), or the sentence that says why nothing is sent: 0 days is
 * refused, as the server refuses it, so that a number never means something else, and so is more
 * than the store keeps, in its words. An emptied field keeps its value; one emptied with nothing to
 * keep says so. Where this run records no speech audio, its days aren't sent, and an audio cap the
 * server doesn't give isn't either. */
export function retentionBody(
  f: RetentionForm,
  r: Partial<Retention> | null | undefined,
): RetentionBody | { refused: string } {
  const days = <W extends string>(
    typed: string,
    ticked: boolean,
    word: W,
    old: number | null,
    zero: string,
    empty: string,
    most: number,
    tooLong: string,
  ): number | W | { refused: string } => {
    if (ticked) return word;
    if (typed.trim() === "") return old ?? { refused: empty };
    const v = +typed;
    if (!(Number.isFinite(v) && v > 0)) return { refused: zero };
    return v > most ? { refused: tooLong } : v;
  };
  const audio =
    r?.audio_days == null
      ? null
      : days(
          f.audioDays,
          f.audioNever,
          "never",
          audioDaysOf(r),
          AUDIO_ZERO,
          AUDIO_EMPTY,
          AUDIO_DAYS_MAX,
          AUDIO_TOO_LONG,
        );
  if (audio !== null && typeof audio === "object") return audio;
  const text = days(
    f.textDays,
    f.textKeep,
    "keep",
    textDaysOf(r),
    TEXT_ZERO,
    TEXT_EMPTY,
    TEXT_DAYS_MAX,
    TEXT_TOO_LONG,
  );
  if (typeof text === "object") return text;
  const gb = r?.audio_max_gb == null ? null : f.audioGb.trim() === "" ? r.audio_max_gb : +f.audioGb;
  return { audio_days: audio, audio_max_gb: gb, text_days: text };
}
