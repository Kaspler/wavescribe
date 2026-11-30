// What the listening bar says for a moment after a click that couldn't play: why, in a few words,
// where the person is looking for the sound. It shows even while nothing plays, and goes by
// itself after a while, or with the next sound.
import { emit } from "../lib/store";

export const BAR_SAID_TOPIC = "barsaid";
/** How long it stays, in ms. */
export const BAR_SAID_MS = 8000;

let said: { n: number; text: string } | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;

/** Says `text` in the bar for a while; an empty text clears it. */
export function barSay(text: string, ms = BAR_SAID_MS) {
  clearTimeout(timer);
  said = text ? { n: (said?.n ?? 0) + 1, text } : null;
  emit(BAR_SAID_TOPIC);
  if (said) timer = setTimeout(() => barSay(""), ms);
}

/** What the bar says now, if anything. */
export const barSaid = () => said;
