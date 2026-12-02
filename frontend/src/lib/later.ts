// When a station's translation gives way and how the lines it left untranslated can be translated
// afterwards, in the page's words. While the Mac falls behind, the server pauses the translation of
// one station at a time (the status's `translation_paused` on that station: since, lines, message)
// and says so in the load's reason; its words are still written down and alerts still work. Once it
// has resumed, or for any line marked "no translation" because the Mac was busy or no model was
// ready, the station's untranslated lines can be asked for (POST /api/manage/stations/<id>/
// translate-later), and each request says how far it got (GET /api/manage/translate-later).
// Plain functions, so they can be tested without a page; reading/later.ts keeps the state.

export type LaterState = "queued" | "translating" | "held" | "done" | "cancelled" | "failed";

/** A request to translate a station's stored lines afterwards, as the server reports it. */
export interface LaterRequest {
  id: string;
  station: string;
  languages: string[];
  state: LaterState;
  total: number;
  done: number;
  failed: number;
  gone: number;
  found: number;
  skipped: number;
  /** The ids of the lines translated so far, so the page can show them translated in place. */
  translated: number[];
  message: string;
}

/** A station's translation while it is paused: since when, how many lines were left untranslated
 * since, and the server's sentence about it. */
export interface Paused {
  since: number;
  lines: number;
  message: string;
}

/** A pause this page saw end: the lines it left untranslated can be offered for translation. */
export interface Resumed {
  since: number;
  lines: number;
  at: number;
}

export const LATER_ACTION = "Translate this station's untranslated lines";
/** The station's label while its translation is paused. */
export const PAUSED_LABEL = "translation paused: catching up";
/** The header's word when the load is behind only because a station's translation is paused. */
export const PAUSED_HEAD = "Translation paused";
export const LATER_CHIP = "translated later";
export const LATER_CHIP_WHY =
  "Translated later, when it was asked for: this line had no translation when it was said.";

const STATES: LaterState[] = ["queued", "translating", "held", "done", "cancelled", "failed"];
const count = (v: unknown) =>
  typeof v === "number" && Number.isFinite(v) && v >= 0 ? Math.floor(v) : 0;

export const isEnded = (r: Pick<LaterRequest, "state">) =>
  r.state === "done" || r.state === "cancelled" || r.state === "failed";

/** A request from the server's answer, or null when it isn't one. */
export function laterOf(x: unknown): LaterRequest | null {
  const r = x as Record<string, unknown> | null;
  if (
    !r ||
    typeof r.id !== "string" ||
    typeof r.station !== "string" ||
    !STATES.includes(r.state as LaterState)
  )
    return null;
  return {
    id: r.id,
    station: r.station,
    languages: Array.isArray(r.languages)
      ? r.languages.filter((l): l is string => typeof l === "string")
      : [],
    state: r.state as LaterState,
    total: count(r.total),
    done: count(r.done),
    failed: count(r.failed),
    gone: count(r.gone),
    found: count(r.found),
    skipped: count(r.skipped),
    translated: Array.isArray(r.translated)
      ? r.translated.filter((n): n is number => Number.isInteger(n))
      : [],
    message: typeof r.message === "string" ? r.message : "",
  };
}

/** A station's pause from its status, or null while it isn't paused. */
export function pausedOf(x: unknown): Paused | null {
  const p = x as Record<string, unknown> | null | undefined;
  if (!p || typeof p !== "object" || typeof p.message !== "string") return null;
  return {
    since: typeof p.since === "number" ? p.since : 0,
    lines: count(p.lines),
    message: p.message,
  };
}

const lines = (n: number) => `${n} line${n === 1 ? "" : "s"}`;

/** "12 of 40 lines": how far a request got. */
export const laterProgress = (r: Pick<LaterRequest, "done" | "total">) =>
  `${r.done} of ${lines(r.total)}`;

/** What a request is doing, or what came of it, in a sentence or two. */
export function laterWords(r: LaterRequest, machine = "Mac"): string {
  const of = laterProgress(r);
  switch (r.state) {
    case "queued":
      return `Waiting for the lines asked for before: ${of}.`;
    case "held":
      return `Waiting while the ${machine} catches up with live translation: ${of}.`;
    case "translating":
      return `Translating behind what is being said now: ${of}.`;
    case "cancelled":
      return `Stopped after ${of}.`;
    case "failed": {
      const said = r.message.trim();
      return said ? (/[.!?]$/.test(said) ? said : `${said}.`) : `Translating stopped after ${of}.`;
    }
    case "done": {
      const parts = [`Translated ${of}.`];
      if (r.failed) parts.push(`The model couldn't translate ${r.failed} of them.`);
      if (r.gone)
        parts.push(
          `${lines(r.gone)} ${r.gone === 1 ? "was" : "were"} no longer kept, or already translated.`,
        );
      const more = r.found - r.total;
      if (more > 0)
        parts.push(
          `${more} more line${more === 1 ? " has" : "s have"} no translation: ask again for them.`,
        );
      return parts.join(" ");
    }
  }
}

/** Whether, once a request has ended, the station still has lines to ask for. */
export const moreToAsk = (r: LaterRequest) => r.state !== "done" || r.found > r.total;

/** Why a request was refused, in plain words, by the server's code; its own words otherwise. */
export function refusalWords(
  code: string | undefined,
  name: string,
  said: string,
  skipped = 0,
  machine = "Mac",
): string {
  switch (code) {
    case "nothing_untranslated":
      return skipped
        ? `Nothing to translate: the ${lines(skipped)} of ${name} from the last 24 hours without a translation ${skipped === 1 ? "is one" : "are ones"} the model couldn't translate before, and asking again wouldn't change that.`
        : `Nothing to translate: every line ${name} said in the last 24 hours has its translation.`;
    case "no_languages":
      return `${name} isn't translated into any language. Choose one under Translate into first: ⋯ beside its name, then Edit.`;
    case "no_translator":
      return "No translation model is ready. Download one under Settings → Languages first.";
    case "too_many":
      return "Several stretches are waiting to be translated already. Let one finish, or stop one.";
    case "bad_range":
      return "That stretch of time can't be translated: its start must come before its end.";
    case "bad_limit":
      return "That is more lines than can be translated at once.";
    case "stopping":
      return "Wavescribe is stopping.";
    case "no_store":
      return `Nothing is kept on this run, so there is nothing to translate on this ${machine}.`;
    default: {
      const s = said.trim();
      return s ? (/[.!?]$/.test(s) ? s : `${s}.`) : "Translating couldn't start.";
    }
  }
}

/** The pauses seen in this status, and the pauses this page saw end: a station no longer paused
 * (resumed, or stopped) that left lines untranslated is offered for translation from `now`; one
 * paused again isn't, until that pause ends too. */
export function trackPauses(
  was: Record<string, Paused>,
  live: Record<string, { translation_paused?: unknown } | undefined>,
  resumed: Record<string, Resumed>,
  now: number,
): { paused: Record<string, Paused>; resumed: Record<string, Resumed> } {
  const paused: Record<string, Paused> = {};
  for (const [id, s] of Object.entries(live)) {
    const p = pausedOf(s?.translation_paused);
    if (p) paused[id] = p;
  }
  const out = { ...resumed };
  for (const id of Object.keys(paused)) delete out[id];
  for (const [id, p] of Object.entries(was)) {
    if (!paused[id] && p.lines > 0) out[id] = { since: p.since, lines: p.lines, at: now };
  }
  return { paused, resumed: out };
}

/** The load is behind only because stations' translation is paused: the header then says
 * "Translation paused" with the load's own reason, not "Behind" and "Text is reaching the page
 * late". Any other reason (text or translation late, lines lost) keeps "Behind". */
export function pausedOnly(
  st:
    | {
        load?: { state?: string; reason?: string | null } | null;
        stations?: Record<string, { translation_paused?: unknown } | undefined>;
      }
    | null
    | undefined,
): boolean {
  if (st?.load?.state !== "behind") return false;
  if (!Object.values(st.stations || {}).some((s) => pausedOf(s?.translation_paused))) return false;
  const reason = st.load.reason?.trim();
  return !reason || /^translation paused\b/i.test(reason);
}

/** The ids, among `ids`, not yet shown translated, and the set with them added. */
export function newlyTranslated(
  seen: ReadonlySet<number>,
  ids: number[],
): { fresh: number[]; seen: Set<number> } {
  const fresh = ids.filter((id) => !seen.has(id));
  return { fresh, seen: new Set([...seen, ...fresh]) };
}

/** Whether a window of older lines (`lines`) shows one of those just translated (`ids`): then it is
 * read again. */
export const translatedIn = (
  lines: readonly { id?: number | null }[] | null,
  ids: ReadonlySet<number> | undefined,
): boolean => !!lines && !!ids && lines.some((u) => u.id != null && ids.has(u.id));

/** Whether a line's flags say its translation into `lang` was made afterwards
 * (`translated:<language>:later`); `same` tells two tags of one language apart from others. */
export function translatedLater(
  flags: string[] | undefined,
  lang: string,
  same: (a: string, b: string) => boolean,
): boolean {
  return (flags || []).some((f) => {
    if (!f.startsWith("translated:")) return false;
    const [, l, when] = f.split(":");
    return when === "later" && same(l, lang);
  });
}

/** The reasons a line has no translation for which translating it afterwards can help. */
export const LATER_HELPS = new Set(["busy", "no_model"]);
