// What you can follow from here (GET /api/manage/radio/plan, radio/plan.py on the server): what
// the last look around found, a plan for the receivers, and what else they and this Mac could
// carry, each part in the server's own words. The page works nothing out and words nothing of the
// plan itself: a tick asks the server for the plan of that choice, and Start sends it back
// (POST /api/manage/radio/plan). Here: the answer read, the rows of the sheet as the first plan
// sorts them (they stay where they are while ticks change), and what a row says now.
import type { KindOffer } from "../lib/kinds";
import { type Rules, UNLISTED } from "./offers";

/** The sheet's own address: in place of the dial (and of the list on a phone). */
export const PLAN_HASH = "#/radio/plan";

/** Finds chosen elsewhere (Found's Add as stations), by id, for the plan sheet to open with
 * ticked instead of its own proposal; taken once. */
let chosenElsewhere: string[] | null = null;
export const choosePlanFinds = (ids: readonly string[]) => {
  chosenElsewhere = [...ids];
};
export const takePlanFinds = (): string[] | null => {
  const c = chosenElsewhere;
  chosenElsewhere = null;
  return c?.length ? c : null;
};

export interface PlanFind {
  id: string;
  mhz: number;
  band: string | null;
  group: string | null;
  /** The kind of radio (broadcast, amateur, utility, private). */
  cls: string;
  mode: string | null;
  name: string | null;
  kind: "talk" | "music" | null;
  pty_name: string | null;
  snr_db: number | null;
  strength: "strong" | "fair" | "weak" | null;
  asks_first: boolean;
  /** The station that keeps it already, by name; null where none does. */
  kept: string | null;
  /** The few words a label shows after its frequency, as a mark's ladder gives them; null where
   * there are none. */
  short: string | null;
  /** A signal on medium wave or shortwave nobody has listened to yet: never ticked or added from
   * here; `note` is the server's sentence for it. */
  listen_first: boolean;
  note: string | null;
}
export interface PlanWindow {
  receiver: string;
  centre_mhz: number;
  moves: boolean;
  finds: string[];
  words: string;
  note: string | null;
}
export interface PlanChoose {
  find: string;
  instead_of: string[];
  words: string;
}
export interface PlanNot {
  find: string;
  reason: string;
  ticked: boolean;
  words: string;
  fix: string | null;
}
export interface PlanPart {
  id: string;
  words: string;
  /** The button's words ("Start with these (3)"); null when nothing would be followed. */
  start: string | null;
  now: string[];
  windows: PlanWindow[];
  choose: PlanChoose[];
  not: PlanNot[];
}
export interface PlanAnswer {
  from: "look" | "heard";
  look: { looked: string[]; not_looked: string[] } | null;
  /** `asks_first`: the kinds of radio whose finds are only counted, not named, until listening to
   * them is confirmed, each a group's count line in the server's words. */
  found: { finds: PlanFind[]; asks_first: { cls: string; words: string }[]; words: string };
  plan: PlanPart;
  /** `left_free_words`: the receivers the plan leaves free, in the server's words ("C free"), or
   * null for none; `left_free_receivers`: their ids, for their chips. */
  capacity: {
    receivers: string;
    mac: string;
    left_free: number;
    left_free_words: string | null;
    left_free_receivers: string[];
  };
  /** What the page says first. */
  words: string;
}

type O = Record<string, unknown>;
const obj = (x: unknown): O => (x && typeof x === "object" && !Array.isArray(x) ? (x as O) : {});
const arr = (x: unknown): unknown[] => (Array.isArray(x) ? x : []);
const str = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x : null);
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const strs = (x: unknown): string[] => arr(x).filter((s): s is string => typeof s === "string");
const one = <T extends string>(x: unknown, of: readonly T[]): T | null =>
  of.includes(x as T) ? (x as T) : null;

/** The plan part of an answer (also what a 409 `changed` carries); null where it isn't one. */
export function planPartOf(raw: unknown): PlanPart | null {
  const p = obj(raw);
  if (typeof p.id !== "string" || typeof p.words !== "string") return null;
  return {
    id: p.id,
    words: p.words,
    start: str(p.start),
    now: strs(p.now),
    windows: arr(p.windows)
      .map(obj)
      .filter((w) => typeof w.receiver === "string" && num(w.centre_mhz) != null)
      .map((w) => ({
        receiver: w.receiver as string,
        centre_mhz: w.centre_mhz as number,
        moves: w.moves === true,
        finds: strs(w.finds),
        words: str(w.words) ?? "",
        note: str(w.note),
      })),
    choose: arr(p.choose)
      .map(obj)
      .filter((c) => typeof c.find === "string")
      .map((c) => ({
        find: c.find as string,
        instead_of: strs(c.instead_of),
        words: str(c.words) ?? "",
      })),
    not: arr(p.not)
      .map(obj)
      .filter((n) => typeof n.find === "string")
      .map((n) => ({
        find: n.find as string,
        reason: str(n.reason) ?? "",
        ticked: n.ticked === true,
        words: str(n.words) ?? "",
        fix: str(n.fix),
      })),
  };
}

/** An answer read; null where it isn't one. */
export function planOf(raw: unknown): PlanAnswer | null {
  const a = obj(raw),
    plan = planPartOf(a.plan);
  if (!plan) return null;
  const f = obj(a.found),
    look = a.look == null ? null : obj(a.look),
    cap = obj(a.capacity);
  return {
    from: a.from === "heard" ? "heard" : "look",
    look: look && { looked: strs(look.looked), not_looked: strs(look.not_looked) },
    found: {
      finds: arr(f.finds)
        .map(obj)
        .filter((x) => typeof x.id === "string" && num(x.mhz) != null)
        .map((x) => ({
          id: x.id as string,
          mhz: x.mhz as number,
          band: str(x.band),
          group: str(x.group),
          cls: str(x.class) ?? UNLISTED,
          mode: str(x.mode),
          name: str(x.name),
          kind: one(x.kind, ["talk", "music"] as const),
          pty_name: str(x.pty_name),
          snr_db: num(x.snr_db),
          strength: one(x.strength, ["strong", "fair", "weak"] as const),
          asks_first: x.asks_first === true,
          kept: str(obj(x.kept).name),
          short: str(x.short),
          listen_first: x.listen_first === true,
          note: x.listen_first === true ? str(x.note) : null,
        })),
      asks_first: arr(f.asks_first)
        .map(obj)
        .flatMap((x) => {
          const words = str(x.words);
          return words ? [{ cls: str(x.class) ?? UNLISTED, words }] : [];
        }),
      words: str(f.words) ?? "",
    },
    plan,
    capacity: {
      receivers: str(obj(cap.receivers).words) ?? "",
      mac: str(obj(cap.mac).words) ?? "",
      left_free: num(obj(cap.receivers).left_free) ?? 0,
      left_free_words: str(obj(cap.receivers).left_free_words),
      left_free_receivers: arr(obj(cap.receivers).left_free_receivers)
        .map((x) => str(obj(x).receiver))
        .filter((s): s is string => !!s),
    },
    words: str(a.words) ?? plan.words,
  };
}

/** Adding a find as a station, as its kind's rule says (the server's table, offers.ts); for a kind
 * the table doesn't carry, the find's own `asks_first`. */
export function addOffer(
  f: Pick<PlanFind, "cls" | "asks_first">,
  rules: Rules | null | undefined,
): KindOffer {
  return (
    rules?.[f.cls]?.offers?.add ?? {
      now: !f.asks_first,
      after: f.asks_first ? "listen" : null,
      fact: null,
    }
  );
}

/** The sheet's rows as the first plan (the proposal) sorts them, each staying where it is while
 * ticks change: "You can add these now" (the proposal, ticked; and finds of a kind that asks
 * first that fit too, never ticked for the person), "You can, but choose" (the rest of what fits,
 * or fits instead of something), and "Not with this setup" (no tick: each says why). Whatever
 * the server proposes, the kind's rule holds: a find whose adding a fact rules out (digital
 * radio) never has a tick box, and one whose adding waits on a confirmation is never ticked for
 * the person. A signal to hear first (`listen_first`: medium wave or shortwave) is in `listen`
 * alone, with no tick box, wherever the server put it. */
export function sheetRows(
  a: PlanAnswer,
  rules?: Rules | null,
): { now: string[]; choose: string[]; not: string[]; listen: string[]; ticked: string[] } {
  const byId = new Map(a.found.finds.map((f) => [f.id, f]));
  const add = (id: string) => {
    const f = byId.get(id);
    return f ? addOffer(f, rules) : null;
  };
  const ruled = (id: string) => !!add(id)?.fact,
    waits = (id: string) => !add(id)?.now,
    heard = (id: string) => !byId.get(id)?.listen_first;
  const fits = a.plan.choose
    .filter((c) => waits(c.find) && !ruled(c.find) && !c.instead_of.length)
    .map((c) => c.find);
  const not = a.plan.not.map((n) => n.find);
  const all = [...a.plan.now, ...a.plan.choose.map((c) => c.find), ...not];
  return {
    now: [...a.plan.now.filter((id) => !ruled(id)), ...fits].filter(heard),
    choose: a.plan.choose
      .map((c) => c.find)
      .filter((id) => !fits.includes(id) && !ruled(id))
      .filter(heard),
    not: [
      ...not,
      ...[...a.plan.now, ...a.plan.choose.map((c) => c.find)].filter(
        (id) => ruled(id) && !not.includes(id),
      ),
    ].filter(heard),
    listen: all.filter((id, i) => !heard(id) && all.indexOf(id) === i),
    ticked: a.plan.now.filter((id) => !ruled(id) && !waits(id) && heard(id)),
  };
}

/** The finds chosen in Found that the sheet may tick for them: those it lists, whose adding no
 * fact rules out and no confirmation waits on (a kind's tick stays the person's own act). */
export function chosenTicks(a: PlanAnswer, ids: readonly string[], rules?: Rules | null): string[] {
  const byId = new Map(a.found.finds.map((f) => [f.id, f]));
  return ids.filter((id) => {
    const f = byId.get(id),
      o = f ? addOffer(f, rules) : null;
    return !!o && !o.fact && !!o.now && !f?.listen_first;
  });
}

/** What a row says under the plan `p` now: the receiver that would write it, the server's line
 * for it (what it would take, or why not), and, ticked without a receiver, its trouble. */
export function rowOf(
  p: PlanPart,
  id: string,
  ticked: boolean,
): {
  receiver: string | null;
  line: string | null;
  trouble: { words: string; fix: string | null } | null;
} {
  const receiver = p.windows.find((w) => w.finds.includes(id))?.receiver ?? null;
  const not = p.not.find((n) => n.find === id) ?? null,
    choose = p.choose.find((c) => c.find === id) ?? null;
  if (ticked)
    return { receiver, line: null, trouble: not ? { words: not.words, fix: not.fix } : null };
  return {
    receiver,
    line: choose?.words ?? (not ? [not.words, not.fix].filter(Boolean).join(" ") : null),
    trouble: null,
  };
}

/** The ticks as a query: `none` for nothing chosen, since an empty `finds` asks for the proposal. */
export const findsQuery = (ids: readonly string[]) => (ids.length ? ids.join(",") : "none");

/** Start as it stands: the server's words while something would be followed; else why not, in
 * sight beside it. */
export function startOf(
  p: PlanPart,
  ticked: number,
): { label: string; can: boolean; hint: string } {
  if (p.start)
    return {
      label: p.start,
      can: true,
      hint: "They are added as stations and written; sound only when you choose.",
    };
  return {
    label: "Start with these",
    can: false,
    hint: ticked ? "None of those ticked has a receiver now: each says why." : "Tick at least one.",
  };
}

/** The kinds of radio among the finds ticked whose listening isn't confirmed yet, in the order
 * ticked, each with the server's sentence: each asks for the person's own tick before Start sends
 * it. The server names a find of such a kind only once it is confirmed, so this is empty unless
 * a confirmation was taken back since the plan was asked for. */
export function kindsToConfirm(
  finds: readonly PlanFind[],
  ticked: readonly string[],
  policies: Readonly<Record<string, { asks?: string | null }>>,
): { cls: string; says: string }[] {
  const out: { cls: string; says: string }[] = [];
  for (const id of ticked) {
    const f = finds.find((x) => x.id === id),
      says = f?.asks_first ? policies[f.cls]?.asks : null;
    if (f && says && !out.some((k) => k.cls === f.cls)) out.push({ cls: f.cls, says });
  }
  return out;
}

/** Where `mhz` lies on the little map, in percent across, on the dial's own scale (by ratio,
 * as the dial is): `lo` at 0, `hi` at 100. */
export function planX(mhz: number, lo: number, hi: number): number {
  if (!(mhz > 0 && lo > 0 && hi > lo)) return 0;
  return Math.max(0, Math.min(100, (100 * Math.log(mhz / lo)) / Math.log(hi / lo)));
}

/** What following the choice did (POST's answer): each part as the server words it. */
export interface Followed {
  words: string;
  moved: string[];
  started: string[];
  waiting: string[];
  refused: { name: string; error: string }[];
}
export function followedOf(raw: unknown): Followed {
  const a = obj(raw);
  return {
    words: str(a.words) ?? "",
    moved: arr(a.moved)
      .map((m) => str(obj(m).words))
      .filter((s): s is string => !!s),
    started: arr(a.started)
      .map((s) => str(obj(s).name))
      .filter((s): s is string => !!s),
    waiting: arr(a.waiting)
      .map((w) => str(obj(w).words))
      .filter((s): s is string => !!s),
    refused: arr(a.refused)
      .map(obj)
      .map((r) => ({ name: str(r.name) ?? "", error: str(r.error) ?? "" }))
      .filter((r) => r.name || r.error),
  };
}
