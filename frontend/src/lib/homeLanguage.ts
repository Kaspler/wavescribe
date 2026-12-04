// The home's language (GET/POST /api/v1/home-language): the languages the person chose to
// translate into, the first the main one; None, the original words; or not chosen yet. Nothing
// here picks one for them: with none chosen the page keeps the original words or asks. Plain
// functions over the server's JSON, so they can be tested without a page; manage/home.ts loads
// it and the forms draw it.

export type HomeState = "unset" | "none" | "set";

export interface Home {
  state: HomeState;
  /** Empty unless `state` is "set". */
  translate_to: string[];
  /** Where it was chosen: on the page, or in the stations file's [defaults]. */
  source: "page" | "file" | null;
  /** The stations a change takes along (they name no languages of their own), by name, in
   * their listed order; empty from a server that doesn't say. */
  following: string[];
}

/** What a form holds: the languages chosen, or None. Neither is the question not answered yet. */
export interface HomeChoice {
  langs: string[];
  none: boolean;
}

const tagsOf = (v: unknown): string[] | null =>
  Array.isArray(v)
    ? [
        ...new Set(
          v.filter((t): t is string => typeof t === "string" && !!t.trim()).map((t) => t.trim()),
        ),
      ]
    : null;

/** The home's language from the route's answer, or null when it can't be read: the page then does
 * as it would with none. */
export function homeFrom(body: unknown): Home | null {
  if (!body || typeof body !== "object") return null;
  const b = body as {
    state?: unknown;
    translate_to?: unknown;
    source?: unknown;
    following?: unknown;
  };
  const tags = b.translate_to === undefined ? [] : tagsOf(b.translate_to);
  if (!tags) return null;
  const source = b.source === "page" || b.source === "file" ? b.source : null;
  const following = Array.isArray(b.following)
    ? b.following.filter((n): n is string => typeof n === "string" && !!n.trim())
    : [];
  if (b.state === "set")
    return tags.length ? { state: "set", translate_to: tags, source, following } : null;
  if (b.state === "none") return { state: "none", translate_to: [], source, following };
  if (b.state === "unset") return { state: "unset", translate_to: [], source: null, following };
  return null;
}

/** Who a change takes along, said above Save: "Uno follows this.", "Uno and Dos follow this.",
 * "Uno, Dos and 3 more follow this."; null when nobody does. */
export function followLine(names: readonly string[]): string | null {
  if (!names.length) return null;
  if (names.length === 1) return `${names[0]} follows this.`;
  if (names.length === 2) return `${names[0]} and ${names[1]} follow this.`;
  return `${names[0]}, ${names[1]} and ${names.length - 2} more follow this.`;
}

/** The action that makes a station with languages of its own follow yours again: its button on
 * the station's card, and the name the lines that send a person there give it. */
export const USE_YOURS = "Use your languages";

/** Only a home never asked asks: None is an answer, kept as one. */
export const asks = (h: Home | null): boolean => h?.state === "unset";

/** The form's starting point: what was chosen, or nothing at all when it never was. */
export function choiceOf(h: Home | null): HomeChoice {
  if (h?.state === "set") return { langs: [...h.translate_to], none: false };
  return { langs: [], none: h?.state === "none" };
}

/** Whether a choice answers the question: a language, or None. */
export const answered = (c: HomeChoice): boolean => c.none || c.langs.length > 0;

/** What to send: the languages, the first the main one, or [] for None. */
export function homeBody(c: HomeChoice): { translate_to: string[] } {
  return { translate_to: c.none ? [] : (tagsOf(c.langs) ?? []) };
}

/** Whether saving `c` would change `h`. */
export function changes(h: Home | null, c: HomeChoice): boolean {
  if (!answered(c)) return false;
  if (h?.state !== "set" && h?.state !== "none") return true;
  const was = choiceOf(h);
  return was.none !== c.none || was.langs.join() !== homeBody(c).translate_to.join();
}

/** The languages a new station starts with: the home's; none while it was never chosen (the form
 * asks) or is None; and, with no such route on the server, `before`, what the page offered
 * before it. */
export function startTargets(h: Home | null, before: string[]): string[] {
  if (!h) return before;
  return h.state === "set" ? [...h.translate_to] : [];
}

const primaryOf = (t: string) => t.replace("_", "-").split("-")[0].toLowerCase();

/** The languages this person's own system reads, to offer first in a list of languages: the
 * page's "Read in" if one was chosen, then the browser's (navigator.languages), each once, by
 * its language alone ("en-GB" is "en"). Offered, never chosen for them. */
export function systemLanguages(browser: readonly string[], readIn: string | null): string[] {
  const out: string[] = [];
  for (const t of [readIn, ...browser]) {
    if (!t) continue;
    const p = primaryOf(t);
    if (p && p !== "auto" && !out.some((o) => primaryOf(o) === p))
      out.push(readIn && primaryOf(readIn) === p ? readIn : p);
  }
  return out;
}

/** `first`, then the rest of `all` in its own order, each once; a language `first` has by a
 * region ("pt-PT") isn't offered again without it ("pt"). Only `first` stands for its plain
 * language: elsewhere a regional tag ("fr-CA") never hides the plain one ("fr"). */
export function firstThen(first: string[], all: string[]): string[] {
  const out = [...first];
  for (const t of all) if (!out.includes(t) && !first.some((o) => primaryOf(o) === t)) out.push(t);
  return out;
}

// -- a new station's form (the one Keep: from the internet, on the air, from another Wavescribe) --

/** What a new station does: listened to, transcribed, or transcribed and translated. */
export type Does = "listen" | "transcribe" | "translate";

/** The mode a new station's form starts in, before it knows whether a speech model is there:
 * with the home's None, its original words (transcribed only); else transcribed and translated. */
export const startMode = (h: Home | null): Does =>
  h?.state === "none" ? "transcribe" : "translate";

/** The mode once the person answers the home's question in the form: None stops a station being
 * translated at its original words; languages again after None translate it again. */
export function modeAfter(does: Does, was: HomeChoice, now: HomeChoice): Does {
  if (now.none && does === "translate") return "transcribe";
  if (!now.none && was.none && does === "transcribe") return "translate";
  return does;
}

/** The answer once the person picks a mode: translating again takes None back. */
export const choiceAfter = (c: HomeChoice, does: Does): HomeChoice =>
  does === "translate" && c.none ? { langs: [], none: false } : c;

/** Whether adding waits for the home's answer: only while it was never asked, and only for a
 * station to be translated (a station listened to or transcribed doesn't need a language). */
export const waits = (h: Home | null, does: Does, c: HomeChoice): boolean =>
  asks(h) && does === "translate" && !answered(c);

/** What becomes the home's as the station is added: the answer given in the form, while it was
 * never asked; null otherwise. */
export const homeOnAdd = (h: Home | null, c: HomeChoice): HomeChoice | null =>
  asks(h) && answered(c) ? c : null;

// -- a station that follows the home, or has its own ----------------------------------------
// A station carries languages of its own only when the person chose something other than the
// home's for it. Sent without translate_to it follows the home (its languages change with the
// home's, None included); [] is its own: none; a list is its own. An edit sends translate_to
// null to follow again. Every form builds its request here.

const sameList = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && a.every((t, i) => t === b[i]);

/** The home's languages: none for None or not chosen. */
export const homeLangs = (h: Home | null): string[] =>
  h?.state === "set" ? [...h.translate_to] : [];

/** The home as it will be once a station is added: the answer given in the form becomes it
 * while it was never chosen. */
export function homeAfter(h: Home | null, c: HomeChoice): Home | null {
  const answer = homeOnAdd(h, c);
  if (!answer) return h;
  return answer.none
    ? { state: "none", translate_to: [], source: "page", following: h?.following ?? [] }
    : {
        state: "set",
        translate_to: homeBody(answer).translate_to,
        source: "page",
        following: h?.following ?? [],
      };
}

/** Whether a station that does `does`, translated into `into`, is the same as the home: then it
 * follows it. Listened to only, it has nothing to translate and follows. Never asked, a station
 * transcribed only is its own (nothing chosen to follow). A server without the route: never. */
export function sameAsHome(h: Home | null, does: Does, into: readonly string[]): boolean {
  if (!h) return false;
  if (does === "listen") return true;
  if (h.state === "unset") return false;
  const langs = does === "translate" ? into : [];
  return h.state === "none" ? langs.length === 0 : sameList(langs, h.translate_to);
}

export interface NewStationFields {
  translate_to?: string[];
  transcribe?: false;
  translate?: false;
}

/** What a new station is sent with, from the add forms (internet, on the air; Keep says the mode
 * as `does`, keepFields). Following, it leaves translate_to out, and is never "not translated"
 * by the home's None: it translates once the home has languages. */
export function newStationFields(h: Home | null, does: Does, c: HomeChoice): NewStationFields {
  const after = homeAfter(h, c);
  const into = does === "translate" && !c.none ? c.langs : [];
  const follows = sameAsHome(after, does, into);
  const out: NewStationFields = {};
  if (does === "listen") out.transcribe = false;
  else if (does === "transcribe" && !follows) out.translate = false;
  if (!follows) out.translate_to = [...into];
  return out;
}

/** The one Keep says the mode as `does` (transcribe: not translated): following, a station
 * transcribed for the home's None is sent as translating, into the home's languages. */
export function keepFields(
  h: Home | null,
  does: Does,
  c: HomeChoice,
): { does: Does; translate_to?: string[] } {
  const f = newStationFields(h, does, c);
  return {
    does: f.transcribe === false ? "listen" : f.translate === false ? "transcribe" : "translate",
    ...(f.translate_to ? { translate_to: f.translate_to } : {}),
  };
}

/** The mode a station's editor shows: one that follows the home's None translates into nothing,
 * which is transcribing. */
export function shownMode(
  h: Home | null,
  follows: boolean,
  s: { transcribe?: boolean; translate?: boolean },
): Does {
  if (s.transcribe === false) return "listen";
  if (s.translate === false) return "transcribe";
  return follows && h?.state === "none" ? "transcribe" : "translate";
}

/** What a station's editor sends about its mode and languages: only what changes. `was`: whether
 * it followed the home, as the server said (null: a server that doesn't say: as before, the
 * languages when they changed); `own`: whether the person made them its own here; `targets` its
 * own languages; `saved` the mode and `savedTargets` the languages it had. Saved unchanged, a
 * following station stays so. */
export function editFields(o: {
  home: Home | null;
  was: boolean | null;
  own: boolean;
  mode: Does;
  saved: Does;
  targets: string[];
  savedTargets: string[];
}): { translate_to?: string[] | null; translate?: false | null; transcribe?: false | null } {
  const out: {
    translate_to?: string[] | null;
    translate?: false | null;
    transcribe?: false | null;
  } = {};
  if (o.mode !== o.saved) {
    out.transcribe = o.mode === "listen" ? false : null;
    out.translate = o.mode === "transcribe" ? false : null;
  }
  if (o.was === null || !o.home || o.home.state === "unset") {
    if (!sameList(o.targets, o.savedTargets)) out.translate_to = [...o.targets];
    return out;
  }
  if (o.mode === "listen") return out;
  if (editFollows(o.home, o.was, o.own, o.mode, o.targets)) {
    if (!o.was) out.translate_to = null;
    // Following is never "not translated": with the home's None it is transcribed, and it
    // translates once the home has languages.
    if (out.translate === false || !o.was) out.translate = null;
  } else {
    const into = o.mode === "translate" ? (o.own ? o.targets : homeLangs(o.home)) : [];
    if (o.was || !sameList(into, o.savedTargets)) out.translate_to = [...into];
  }
  return out;
}

/** Whether a station in the editor follows the home: the same as the home, and either following
 * already or put back to it ("Use your languages"). A station with languages of its own stays
 * its own until then, even where they match: saving a name doesn't change what it follows. */
export function editFollows(
  h: Home | null,
  was: boolean | null,
  own: boolean,
  mode: Does,
  targets: string[],
): boolean {
  if (!h || was === null) return false;
  const into = mode === "translate" ? (own ? targets : homeLangs(h)) : [];
  return sameAsHome(h, mode, into) && (was || !own);
}

/** An alert language list from a station's editor, sent when it changed: the home's languages,
 * for a station that follows, follow too (null). */
export const alertField = (h: Home | null, follows: boolean, alerts: string[]): string[] | null =>
  follows && h?.state === "set" && sameList(alerts, h.translate_to) ? null : [...alerts];

/** The line by a station's "Translate into": following your languages (or your None), or its
 * own. `names`: your languages in words ("French and German"). */
export function followSentence(h: Home, follows: boolean, names: string): string {
  const yours = h.state === "set" ? names : "none, so the original words";
  if (!follows) return `Its own languages: changing yours (${yours}) leaves this station as it is.`;
  return h.state === "set"
    ? `Follows your languages (${yours}). Change them under Settings → Languages.`
    : `Follows your choice (${yours}). Change it under Settings → Languages.`;
}

/** One station as Translate into's reach counts it, from GET /api/manage/stations. */
export interface ReachStation {
  id: string;
  name?: string;
  translate_to?: string[] | null;
  follows_home?: boolean;
}

/** What Translate into reaches: each language stations are translated into, with how many are
 * (yours first, then the others, the most used first), out of how many stations; and the
 * stations with languages of their own, which changing yours leaves as they are. Only a station
 * the server says doesn't follow (`follows_home` false) is named: an older server that doesn't
 * say names none. With nothing chosen yet there is nothing to follow, so none is named either. */
export function translateReachOf(
  stations: ReachStation[] | null | undefined,
  h: Home | null,
): { rows: { lang: string; n: number }[]; total: number; own: { id: string; name: string }[] } {
  const list = Array.isArray(stations) ? stations : [];
  const count = (t: string) => list.filter((s) => (s.translate_to || []).includes(t)).length;
  const yours = h?.state === "set" ? h.translate_to : [];
  const others = [...new Set(list.flatMap((s) => s.translate_to || []))]
    .filter((t) => !yours.includes(t))
    .sort((a, b) => count(b) - count(a));
  const own =
    h && h.state !== "unset"
      ? list
          .filter((s) => s.follows_home === false)
          .map((s) => ({ id: s.id, name: s.name || s.id }))
      : [];
  return {
    rows: [...yours, ...others].map((lang) => ({ lang, n: count(lang) })),
    total: list.length,
    own,
  };
}
