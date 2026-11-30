// A station's card asked for from elsewhere on the page: a column's "Write it down…" (with its
// editor open), or a station named in My setup's Band names that waits for a word on its card
// (shown in Read, at #/s/<id>). The column's ⋯ (reading/StationMenu.tsx) opens it once it is
// there; an ask its column never comes to take lapses, so it can't open a card later by surprise.
import { emit } from "../lib/store";
import { makeAsks } from "./asks";

const asks = makeAsks(5000);

export function askCard(id: string, edit = false) {
  asks.ask(id, edit);
  emit("cardask");
}

export const takeAsk = (id: string) => asks.take(id);
