// A line heard through hiss on a weak FM station: the server flags it `weak` (radio/weak.py).
import type { Utterance } from "./types";

/** Whether the line was heard through hiss. */
export const weakSignal = (u: Pick<Utterance, "flags">) => (u.flags || []).includes("weak");

/** Whether the line starts a run of weak lines in its paragraph, where its mark is shown once. */
export const weakStarts = (utts: Pick<Utterance, "flags">[], i: number) =>
  weakSignal(utts[i]) && !(i > 0 && weakSignal(utts[i - 1]));
