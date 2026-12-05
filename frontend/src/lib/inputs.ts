// A radio of the person's own, heard through one of this machine's sound inputs (a station of kind
// "input", src/wavescribe/sound_input.py): what the page says of it. A microphone hears the room
// too, so its sound is never kept or played, and the radio is in the room already. Pure, so the
// node tests read it directly.
import type { ListInputs, TestInput } from "./api-types";

export type Via = "cable" | "microphone";

/** What any page is told of a station's input (/api/state): never the input's name. */
export interface InputBrief {
  via: Via;
  keeps_sound: boolean;
}

/** Whether a station's sound can be played: not another Wavescribe's (text only), and not a
 * microphone's (its sound is never kept or played). */
export const playsSound = (st: { kind?: string; input?: InputBrief | null }): boolean =>
  st.kind !== "remote" && (st.input?.keeps_sound ?? true);

/** Why a microphone's station has no Hear it. */
export const NOT_PLAYED =
  "No Hear it: a microphone's sound is never kept or played, and the radio is in the room already.";

/** The small mark after a radio of your own's name, its icon and its text name; null for any
 * other station (one a receiver tunes, one on the internet). */
export function inputMark(st: {
  input?: InputBrief | null;
}): { icon: "cable" | "mic"; name: string } | null {
  if (!st.input) return null;
  return st.input.via === "cable"
    ? { icon: "cable", name: "by cable" }
    : { icon: "mic", name: "by microphone" };
}

/** The header's words while a station on a microphone listens, on every page. */
export const MICROPHONE_ON = "Microphone on";
export const MICROPHONE_ON_HINT =
  "A station on a microphone is listening, and the microphone hears the room too.";

/** Whether a station on a microphone runs now, as the status says (`microphone_on`). */
export const microphoneOn = (status: { microphone_on?: boolean } | null | undefined): boolean =>
  status?.microphone_on === true;

// -- adding one, and testing its sound -----------------------------------------------------------

export type Listed = ListInputs["answer"]["inputs"][number];
/** What the person is told before choosing, as the server says it (GET /api/v1/inputs). */
export type InputSays = ListInputs["answer"]["says"];
export type Level = TestInput["answer"]["level"];
/** What the test heard, where the server says it (`heard`): the words, else why none, in its own
 * sentence. Absent from a server whose test says the level only. */
export interface Heard {
  state: "words" | "nothing" | "no_model" | "busy" | "no_language";
  language: string | null;
  words: string | null;
  says: string | null;
}
export type Tested = TestInput["answer"] & { heard?: Heard };

/** How an input is guessed to come in, as the list says it beside its name: a line input is a
 * cable; any other is taken as the microphone until said otherwise. */
export const viaGuess = (i: Pick<Listed, "cable">): string =>
  i.cable === "line" ? "a cable" : "the microphone";

/** What an input is added as (`cable` in GET /api/v1/inputs): a line input, a cable; one the
 * person may say is a cable, as they say; any other, the microphone (one that sounds like a
 * microphone counts as a cable only by an admin's own call, after it is added). */
export const addedVia = (i: Pick<Listed, "cable">, saysCable: boolean): Via =>
  i.cable === "line" || (i.cable === "yours" && saysCable) ? "cable" : "microphone";

/** Where a radio of your own is offered: Radio's Add, and the first screen's Radio door. */
export const OWN_RADIO = "A radio of your own";
export const OWN_RADIO_WHAT = "Plugged in by cable, or held to the microphone.";

export const OWN_INTRO =
  "Its sound comes into this Mac and is written down like a station. The radio is tuned by hand; nothing here can tune it.";
export const CABLE_HOW =
  "A cable goes from the radio's headphone socket into a USB sound card. A plain headphone cable into the Mac's own socket may carry no sound in.";
/** Said after the server's room sentence (`says.room` in GET /api/v1/inputs). */
export const ROOM_KEPT =
  "Its sound is never kept, only its words, and they stay on this Mac until you let them out.";
export const SOUNDS_LIKE_MIC = "It sounds like a microphone, so it is added as one.";
export const SCANNER_HINT =
  "A scanner that carries several kinds: choose the most private one it may carry.";
export const NOT_TESTED =
  "Not tested yet: Test the sound checks the level; it can be done now or later.";
export const TESTING = "Testing… listening for 10 seconds.";
export const HEARD_CAPTION =
  "What the test heard, as it was said. Translation starts once the station is added.";

export const LEVEL_TITLE: Record<Level, string> = {
  silent: "Silent",
  low: "Too low",
  good: "Good",
  loud: "Too loud",
};

/** What to do about a level, by how the sound comes in; null where nothing needs doing. */
export function levelFix(level: Level, via: Via): string | null {
  if (level === "silent")
    return via === "cable"
      ? "Check that the radio is on and turned up, and that the cable sits in its headphone socket. A plain headphone cable into the Mac's own socket may carry no sound in: use a USB sound card."
      : "Check that the radio is on and turned up, and near the microphone.";
  if (level === "low")
    return via === "cable"
      ? "Turn the radio up, then test again. It can be added as it is."
      : "Turn the radio up, or move it closer to the microphone, then test again. It can be added as it is.";
  if (level === "loud") return "Turn the radio down a little, then test again.";
  return null;
}

/** Where a level in dBFS sits on the station list's scale, 0 to 1 (lib/station.ts levelOf). */
export const onScale = (db: number | null | undefined): number =>
  db == null ? 0 : Math.max(0, Math.min(1, (db + 60) / 60));

/** What Test the sound sends: the form's language where one is chosen (no station hears the input
 * yet, so the server has none of its own); nothing from a station's row, or while the language is
 * left to be told apart ("auto"), and the server goes by the station's. */
export function testRequest(id: string, language?: string | null) {
  const tag = language?.trim();
  return { params: { id }, body: tag && tag !== "auto" ? { language: tag } : undefined };
}

/** The tests made on this page, by the station each input was added as: honest within a visit
 * only, so a station added untested says so on its row, and one added after a silent test keeps
 * that line, until a test hears sound. */
export const TESTED = new Map<string, Tested>();

// -- its chip on Radio, beside the receivers ------------------------------------------------------

/** On its row, before any test on this page. */
export const NOT_TESTED_ROW = "Not tested yet: press Test the sound to check the level.";
/** Test the sound pressed on a stopped station whose input isn't plugged in now. */
export const NOT_PLUGGED_ROW =
  "Its sound input isn't plugged in. Plug it back in, then test again.";

/** Why a running station on an input hears nothing, as the status says (`input.state`). */
export type InputState =
  "unplugged" | "microphone_ask" | "microphone_unanswered" | "microphone_refused";

/** What the status says of a running station's input, beside its error or warning sentence. */
export interface LiveInput {
  input?: { level?: Level | null; level_db?: number | null; state?: InputState | null } | null;
  error?: string | null;
  warning?: string | null;
}

/** What its chip and row say: the lamp, a word, the server's sentence, what to do, the live level
 * in dBFS (null when none), and whether Test the sound is offered (stopped only, never unplugged: a
 * running one shows its live level instead). */
export interface OwnRow {
  lamp: "on" | "off" | "wait" | "trouble";
  /** The level the word names, where it names one. */
  level: Level | null;
  word: string | null;
  says: string | null;
  fix: string | null;
  db: number | null;
  testable: boolean;
}

export function ownRow(
  st: { running: boolean; available: boolean; reason: string | null; input: InputBrief },
  live: LiveInput | null | undefined,
  tested: Tested | null | undefined,
): OwnRow {
  const via = st.input.via;
  const why = st.running ? live?.input?.state : null;
  const none = { level: null, word: null, fix: null, db: null };
  if (why) {
    const says = live?.error ?? live?.warning ?? null;
    const lamp = why === "microphone_ask" ? "wait" : "trouble";
    return { ...none, lamp, says, testable: false }; // its sentence says what to do
  }
  if (st.running) {
    const level = live?.input?.level ?? null;
    const off = level && level !== "good" ? level : null;
    return {
      lamp: "on",
      level,
      word: off ? LEVEL_TITLE[off] : "Now",
      says: null,
      fix: off ? levelFix(off, via) : null,
      db: live?.input?.level_db ?? null,
      testable: false,
    };
  }
  if (!st.available && st.reason)
    return { ...none, lamp: "trouble", says: st.reason, testable: true };
  if (!tested) return { ...none, lamp: "off", says: NOT_TESTED_ROW, testable: true };
  return {
    ...none,
    lamp: "off",
    level: tested.level,
    word: LEVEL_TITLE[tested.level],
    says: tested.says,
    fix: levelFix(tested.level, via),
    testable: true,
  };
}
