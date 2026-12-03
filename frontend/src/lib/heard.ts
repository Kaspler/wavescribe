// What was heard, as /api/v1 gives it (lib/api-types.ts), turned into what the page holds
// (lib/types.ts): in one place, so each screen reads the API's answer the same way.
import type { GetAlert, ListUtterances, Search } from "./api-types";
import type { Alert, Hit, SearchHit, Severity, Utterance } from "./types";

/** A line as GET /api/v1/utterances gives it (and each search result, as its `utterance`). */
export type ApiLine = ListUtterances["answer"]["utterances"][number];
/** An alert as GET /api/v1/alerts/{id} gives it, and GET /api/v1/alerts each. */
export type ApiAlert = GetAlert["answer"];
/** A search result as GET /api/v1/search gives it: the line, and where in it the words are. */
export type ApiResult = Search["answer"]["results"][number];

/** A line the API gave, as the page holds one: its station by id, keyed as its live line is
 * (station:id, so a line read back replaces the one already shown), and done, since a line read
 * back is no longer being written or translated. */
export function lineOf(u: ApiLine): Utterance {
  return {
    id: u.id,
    key: `${u.station.id}:${u.id}`,
    station: u.station.id,
    t_start: u.t_start ?? null,
    duration: u.duration ?? 0,
    language: u.language ?? null,
    text: u.text,
    translations: u.translations ?? {},
    pending: [],
    final: true,
    audio: !!u.audio,
    flags: u.flags ?? [],
    hits: (u.hits ?? []).map((h): Hit => ({
      rule: h.rule,
      severity: h.severity as Severity,
      spans: h.spans as [number, number][],
      ...(h.alert != null && { alert: h.alert }),
    })),
    freq_hz: u.freq_hz ?? null,
    band: u.band ?? null,
    channel: u.channel ?? null,
    label: u.label ?? null,
    caught: !!u.caught,
  };
}

/** A search result the API gave, as the page shows one: the line (as `lineOf` makes it), with the
 * text the words were found in (the line's own, or a translation's), cut about them. */
export function resultOf(r: ApiResult): SearchHit {
  const u = lineOf(r.utterance);
  return {
    id: u.id!,
    station: u.station,
    t_start: u.t_start,
    language: u.language ?? "",
    field: r.field ?? "source",
    field_lang: r.field_lang ?? u.language ?? "",
    snippet: r.snippet,
    text: u.text,
    translations: u.translations,
    audio: u.audio,
    flags: u.flags,
  };
}

/** An alert the API gave, as the page holds one (as its live event does): its stations by id, what
 * was said as its quote and that in the reader's languages as its summaries; how its delivery went,
 * where its words are and where a model judged it, as given. Every alert kept has its number. */
export function alertOf(a: ApiAlert): Alert {
  // whether a model's check answered: in the alert as events.py makes it, not yet in the
  // API's description
  const { checked } = a as ApiAlert & { checked?: boolean | null };
  return {
    id: a.id!,
    rule: a.rule ?? "",
    severity: (a.severity ?? "low") as Severity,
    first_at: a.first_at ?? 0,
    last_at: a.last_at ?? a.first_at ?? 0,
    stations: (a.stations ?? []).map((s) => s.id),
    language: a.language ?? "",
    quote: a.text,
    terms: a.terms ?? [],
    mentions: a.mentions ?? 1,
    segment_id: a.segment_id ?? null,
    status: a.status ?? "",
    actions: (a.actions ?? {}) as Alert["actions"],
    delivered_at: a.delivered_at ?? null,
    kind: a.kind ?? "keyword",
    reason: a.reason ?? null,
    checked: checked ?? null,
    spans: (a.spans ?? []) as [number, number][],
    exact_words: a.exact_words ?? null,
    summaries: a.translations ?? {},
    ...(a.place != null && {
      place: a.place,
      place_words: a.place_words ?? null,
      leaves: a.leaves ?? null,
    }),
  };
}
