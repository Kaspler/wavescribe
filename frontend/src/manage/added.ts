// What the server's answer for a new station says fell short of what was asked: it couldn't
// start, or it plays without text until a speech model that can write it down is there (a
// language to detect with no model that tells languages apart, for one). A plain function, so it
// can be tested without a page.

/** A station as the add routes answer it. */
export interface Made {
  name: string;
  start_error?: string | null;
  /** To be written down, but played without text for now; `reason` says why. */
  listen_only?: boolean;
  reason?: string | null;
  /** What to know first where it is, in the server's words (where voice is single sideband, that
   * AM gives noise rather than words); null for nothing to say. */
  note?: string | null;
  /** Its receiver as the answer gives it: where it took the gain heard by hand, `gain_words`, the
   * server's sentence saying so. */
  receiver?: unknown;
}

/** What the answer says of the gain its receiver took from the hand tuner, in the server's words
 * (`receiver.gain_words`); null where it took none. */
export function gainWords(made: Pick<Made, "receiver">): string | null {
  const r = made.receiver;
  const w = r && typeof r === "object" && "gain_words" in r ? r.gain_words : null;
  return typeof w === "string" && w.trim() ? w.trim() : null;
}

/** The toast for a station just added: the server's sentence where it fell short (`bad`), else
 * `ok`. */
export function addedToast(made: Made, ok: string): { text: string; bad: boolean } {
  if (made.start_error)
    return { text: `${made.name} was added and didn't start: ${made.start_error}`, bad: true };
  if (made.listen_only && made.reason)
    return { text: `${made.name} was added. ${made.reason}`, bad: true };
  return { text: ok, bad: false };
}

/** Keep's toast once kept: the sentence of whoever opened Keep (`theirs`, the Radio screen's,
 * which knows its listed stations), unless the server's says it fell short (`said`), with the
 * station's note after either. */
export function keptToast(
  made: Made,
  said: { text: string; bad: boolean },
  theirs?: string | void,
): { text: string; bad: boolean } {
  const text = typeof theirs === "string" && theirs && !said.bad ? theirs : said.text,
    note = [made.note?.trim(), gainWords(made)].filter(Boolean).join(" ");
  return {
    text: note ? `${/[.!?]$/.test(text) ? text : `${text}.`} ${note}` : text,
    bad: said.bad,
  };
}
