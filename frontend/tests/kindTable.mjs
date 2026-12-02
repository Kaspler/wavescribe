// The server's table of what may be done with each kind of radio (kind_rules, radio/offers.py),
// its kinds' names and warnings, the confirmations' sentences and the default policies, as the
// server gives them by default (fixtures/kindTable.json, written from the server's own functions
// and held the same by tests/web/test_page_kind_table.py), and the same once some kinds' listening is
// confirmed. For the tests only.
import { readFileSync } from "node:fs";

export const K = JSON.parse(
  readFileSync(new URL("./fixtures/kindTable.json", import.meta.url), "utf8"),
);

/** The acts a kind's listening gives (radio/offers.py `_listening`). */
const LISTENING = ["add", "hear", "watch", "ear"];

/** The table once `confirmed` kinds' listening is confirmed, as the server then gives it. */
export function rulesWith(confirmed = []) {
  const r = structuredClone(K.defaults);
  for (const k of confirmed) {
    for (const a of LISTENING) if (r[k].offers[a].after === "listen") r[k].offers[a].now = true;
    r[k].marks_quiet = false; // quiet on the dial only until listening to it is confirmed
  }
  return r;
}

/** The radio view's `confirmations`, with `confirmed` kinds' listening given. */
export function confirmationsWith(confirmed = []) {
  const kinds = {};
  for (const [k, says] of Object.entries(K.says)) {
    if (!Object.keys(says).length) continue;
    kinds[k] = {
      acts: Object.fromEntries(
        Object.keys(says).map((a) => [
          a,
          a === "listen" && confirmed.includes(k) ? { at: 1, by: "page" } : null,
        ]),
      ),
      says,
    };
  }
  return { kinds, kind_rules: rulesWith(confirmed), kind_names: K.kind_names };
}
