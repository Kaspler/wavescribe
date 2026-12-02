// An Add that kept a lent receiver where it was lent (Hear it or a look had it there): the answer
// of the add or the tune carries `loan_kept`, whose `moved` is a move's answer (what the receiver
// left stopped, with its Undo). Add as a station tells it here once it is added; the Radio screen
// says it in the line it says any move in (moved.ts), with Undo.
import { emit } from "../lib/store";
import { type MoveResult, moveResultOf } from "./moved";

export const KEPT_MOVE_TOPIC = "radio-kept-move";
let kept: MoveResult | null = null;

/** Tells the Radio screen what an add's answer says the kept loan changed, where it says so. */
export function tellKeptMove(answer: unknown): void {
  const o =
    answer && typeof answer === "object" ? (answer as Record<string, unknown>).loan_kept : null;
  const lk = o && typeof o === "object" ? (o as Record<string, unknown>) : null;
  const rx = typeof lk?.receiver === "string" ? lk.receiver : null;
  if (!lk || !rx || !lk.moved || typeof lk.moved !== "object") return;
  kept = moveResultOf(lk.moved, rx);
  emit(KEPT_MOVE_TOPIC);
}

/** What was told, once: null after it was taken. */
export function takeKeptMove(): MoveResult | null {
  const r = kept;
  kept = null;
  return r;
}
