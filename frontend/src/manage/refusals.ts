// What a refusal from the server asks of the page: its sentence for the person, and its code with
// the fields that go with it for the page (src/wavescribe/refusal.py), so the page never judges
// from the words. A plain function, so it can be tested without a page.

export interface Refused {
  /** The server's sentence, shown as it is. */
  text: string;
  /** What it is, for the page: "retune", "too_wide", "acknowledge", "busy"…; null without one. */
  code: string | null;
  /** retune, busy: the running stations the change would stop, by name. */
  stops: string[];
  /** too_wide: a slice of the band one receiver hears whole, in MHz, as the server offers it. */
  slice: [number, number] | null;
  /** acknowledge: the kind of radio to confirm (private, utility…). */
  privacy: string | null;
  /** acknowledge: the server's sentence the person confirms for it ("I may listen to…"). */
  says: string | null;
  /** retune, for a station heard by hand: the gain its receiver would take (`gain_db`), and the
   * stations on that receiver that would run at it too (`gain_stations`; empty where the
   * caller isn't given their kinds), null where it isn't that question. */
  gainDb: number | null;
  gainStations: { id: string; name: string; running: boolean }[] | null;
}

const finite = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

/** `message` and `data`: the server's 400 answer (`error`, and `code` with its fields). A field
 * of the wrong shape counts as absent. */
export function refused(message: string, data?: Record<string, unknown> | null): Refused {
  const code = typeof data?.code === "string" ? data.code : null;
  const holders = Array.isArray(data?.holders)
    ? data.holders.filter((h): h is string => typeof h === "string")
    : [];
  const s = data?.slice_mhz;
  const slice =
    Array.isArray(s) && s.length === 2 && finite(s[0]) && finite(s[1]) && s[0] < s[1]
      ? ([s[0], s[1]] as [number, number])
      : null;
  return {
    text: message,
    code,
    stops: code === "retune" || code === "busy" ? holders : [],
    slice: code === "too_wide" ? slice : null,
    privacy: code === "acknowledge" && typeof data?.privacy === "string" ? data.privacy : null,
    says:
      code === "acknowledge" && typeof data?.says === "string" && data.says.trim()
        ? data.says
        : null,
    gainDb: code === "retune" && finite(data?.gain_db) ? data.gain_db : null,
    gainStations:
      code === "retune" && Array.isArray(data?.gain_stations)
        ? data.gain_stations.flatMap((o: unknown) => {
            return o &&
              typeof o === "object" &&
              "id" in o &&
              "name" in o &&
              typeof o.id === "string" &&
              typeof o.name === "string"
              ? [{ id: o.id, name: o.name, running: "running" in o && o.running === true }]
              : [];
          })
        : null,
  };
}

/** A refusal as a panel shows it (manage/Refusal): one the page knows by its code in the page's
 * own words (`said`), the server's sentence under Details (`raw`); any other, the server's as it
 * is. Asked first for a kind of radio, a person ticks the sentence above and presses `again`
 * (the panel's button) again; the server's words for it name the call a program makes. */
export function shownRefusal(no: Refused, again: string): { said?: string; raw: string } {
  return no.code === "acknowledge"
    ? {
        said: `Listening to this kind of radio asks you first: tick the sentence above if it's true for you, then ${again} again.`,
        raw: no.text,
      }
    : { raw: no.text };
}
