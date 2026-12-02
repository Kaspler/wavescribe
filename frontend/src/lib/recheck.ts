// The second listen (GET/POST /api/manage/recheck, and `recheck` in /api/manage/models): a line
// written down in another language than its station's is heard again by a second speech model
// (a Whisper), which writes it again when it hears the station's language (asr/recheck.py). One
// switch for every station, on unless switched off. Plain functions, so they can be tested
// without a page.
import { type ModelEntry, type ModelsView, speaks } from "./models";

export interface Recheck {
  on: boolean;
  /** The installed model that does it for a station written down here; null: none, so nothing
   * is heard again even while on. */
  model: string | null;
  /** Waiting now, and since Wavescribe started: lines written again, left as heard, skipped. */
  waiting: number;
  replaced: number;
  kept: number;
  skipped: number;
}

/** The answer as the page uses it, or null from a server without the switch. */
export function recheckOf(x: unknown): Recheck | null {
  if (!x || typeof x !== "object" || typeof (x as Recheck).on !== "boolean") return null;
  const r = x as Partial<Recheck>;
  const n = (v: unknown) =>
    typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.round(v) : 0;
  return {
    on: !!r.on,
    model: typeof r.model === "string" && r.model ? r.model : null,
    waiting: n(r.waiting),
    replaced: n(r.replaced),
    kept: n(r.kept),
    skipped: n(r.skipped),
  };
}

export const RECHECK_LABEL = "Listen again to lines heard as another language";

/** The one sentence on what it gives and what it costs: the memory of the model that does it,
 * as the models list counts it, when known. */
export function recheckGives(needGb: number | null | undefined): string {
  const cost =
    typeof needGb === "number" && needGb > 0
      ? `about ${needGb.toFixed(1)} GB of memory`
      : "the memory it takes";
  return `A second speech model hears such a line again and writes it again when it hears the station's language: fewer misheard lines, at the cost of ${cost} while stations run.`;
}

export const RECHECK_NONE = "No second speech model is installed, so nothing is checked again.";
export const RECHECK_UNNEEDED =
  "None of the stations here needs it now, so nothing is checked again.";
export const RECHECK_OFF =
  "Off: such lines stay as first written down, and raise no alert above Low.";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The quiet line while it is on: which model listens, and how it went since Wavescribe started. */
export function recheckCounts(r: Recheck, name: string): string {
  const done = [
    r.replaced && count(r.replaced, "line written again", "lines written again"),
    r.kept && `${r.kept} left as heard`,
    r.skipped && `${r.skipped} skipped while busy`,
  ].filter(Boolean);
  const since = done.length
    ? `Since Wavescribe started: ${done.join(", ")}.`
    : "Nothing has needed it since Wavescribe started.";
  return `${name} listens again. ${since}${r.waiting ? ` ${r.waiting} waiting now.` : ""}`;
}

export const isWhisper = (e: { id: string; capability?: string }) =>
  e.capability === "asr" && /whisper/i.test(e.id);

/** The model to offer while none is installed: as the server looks for one, the first Whisper in
 * the speech models' order, then the others, that speaks a language written down here (any,
 * with none given) and fits this machine. Null when a Whisper is installed or none fits. */
export function recheckOffer(m: ModelsView, languages: readonly string[]): ModelEntry | null {
  if (m.models.some((e) => isWhisper(e) && e.installed)) return null;
  const byId = new Map(m.models.map((e) => [e.id, e]));
  const chain = (m.chains.asr || []).map((id) => byId.get(id)).filter((e): e is ModelEntry => !!e);
  const order = [...chain, ...m.models.filter((e) => !chain.includes(e))];
  return (
    order.find(
      (e) =>
        isWhisper(e) &&
        e.fit?.level !== "too_big" &&
        (!languages.length || languages.some((l) => speaks(e, l))),
    ) ?? null
  );
}
