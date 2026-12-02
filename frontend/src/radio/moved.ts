// What a receiver's move changed, as one calm line under the receivers: where it went, the kept
// stations it stopped (they stay kept), those written now by it or by another receiver, those that
// didn't start and why, with Undo; or why it didn't move. Built only from what the server answered
// (POST /api/manage/receivers/<id>/move and …/undo), so it never says more than happened. Pure
// functions, so they can be tested without a page.

/** A kept station as a move's answer names it. */
export interface Named {
  id: string;
  name: string;
}

/** A move's answer: where the receiver is now, and what that changed for the kept stations. */
export interface MoveResult {
  receiver: { id: string; center_mhz: number; moved: boolean };
  /** Written before, not now: they stay kept, and start again when a receiver hears them. */
  stopped: Named[];
  /** Written now that weren't before. */
  started: Named[];
  /** Written before and now, by another receiver than before (`to`). */
  handed: (Named & { to: string })[];
  /** Should have started and didn't, with the server's reason. */
  failed: (Named & { why: string })[];
  /** A free receiver, and where it would go to write every station this move stopped. */
  instead: { id: string; center_mhz: number } | null;
  /** Where the receiver was, for Undo; null when Undo has nothing to undo. */
  undo: { center_mhz: number } | null;
  /** Listening is paused: what started waits until it is resumed. */
  paused: boolean;
  /** The stations this move left waiting for their own receiver (it was covering for one still
   * out, and no other receiver is free to), by id, in the settings' order. */
  waiting: string[];
  /** The move was a look, lent there until sent back (loan.ts): its lane says so and what it
   * paused, so no line beside the receivers does. */
  look: boolean;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null =>
  typeof v === "string" && v.trim() ? v.trim() : typeof v === "number" ? String(v) : null;
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

function namedOf(v: unknown): Named | null {
  const o = obj(v),
    id = str(o.id);
  return id ? { id, name: str(o.name) ?? id } : null;
}

const listOf = <T>(v: unknown, f: (x: unknown) => T | null): T[] =>
  Array.isArray(v) ? v.map(f).filter((x): x is T => x != null) : [];

/** A receiver and a place, as `instead` names them; null for anything else. */
export function placeOf(v: unknown): { id: string; center_mhz: number } | null {
  const o = obj(v),
    id = str(o.id),
    c = num(o.center_mhz);
  return id && c != null ? { id, center_mhz: c } : null;
}

/** A move's answer as the screen keeps it. `id` is the receiver asked to move, and `to` where it
 * was asked to go, for an answer that leaves them out; anything malformed is left out. */
export function moveResultOf(v: unknown, id: string, to: number | null = null): MoveResult {
  const o = obj(v),
    rx = obj(o.receiver),
    undo = num(obj(o.undo).center_mhz);
  const centre = num(rx.center_mhz) ?? to ?? 0;
  return {
    receiver: {
      id: str(rx.id) ?? id,
      center_mhz: centre,
      moved: typeof rx.moved === "boolean" ? rx.moved : true,
    },
    stopped: listOf(o.stopped, namedOf),
    started: listOf(o.started, namedOf),
    handed: listOf(o.handed, (x) => {
      const n = namedOf(x),
        to = str(obj(x).to);
      return n && to ? { ...n, to } : null;
    }),
    failed: listOf(o.failed, (x) => {
      const n = namedOf(x);
      return n ? { ...n, why: str(obj(x).why) ?? "" } : null;
    }),
    instead: placeOf(o.instead),
    undo: undo == null ? null : { center_mhz: undo },
    paused: o.paused === true,
    waiting: idsOf(o.waiting),
    look: obj(rx.loan).for === "look" || obj(o.loan).for === "look",
  };
}

/** A list of station ids, as `waiting` gives them; anything else is none. */
export const idsOf = (v: unknown): string[] => listOf(v, str);

/** As the stations view says of a kept station now: it waits for a receiver (its `waiting_on`),
 * and it runs, on whichever receiver writes it (running, not waiting). */
export const waitsNow = (k: { waiting_on?: string | null } | null | undefined) => {
  const on = k?.waiting_on?.trim();
  return !!on && on !== "any";
};
export const runsNow = (k: { running?: boolean; waiting?: string | null } | null | undefined) =>
  !!k?.running && !k.waiting;

/** What stations left waiting by a move say, a sentence per receiver they wait for (`waitsFor`,
 * null where the page doesn't know): "Valley FM waits for A.", "Valley FM and Harbour Talk wait
 * for A.", "Valley FM, Harbour Talk and 1 more wait for A.". `name` gives a station's name. */
export function waitingWords(
  ids: readonly string[],
  name: (id: string) => string,
  waitsFor: (id: string) => string | null,
): string[] {
  const by = new Map<string | null, string[]>();
  for (const id of ids) {
    const rx = waitsFor(id);
    by.set(rx, [...(by.get(rx) ?? []), name(id)]);
  }
  return [...by].map(([rx, names]) => {
    const who =
      names.length > 2 ? `${names[0]}, ${names[1]} and ${names.length - 2} more` : andList(names);
    const one = names.length === 1;
    return rx
      ? `${who} ${one ? "waits" : "wait"} for ${letter(rx)}.`
      : `${who} ${one ? "waits for its" : "wait for their"} own receiver.`;
  });
}

/** A receiver's letter, as the page names receivers (words.ts rxName). */
const letter = (id: string) => id.toUpperCase();

/** "A", "A and B", "A, B and C". */
export function andList(names: readonly string[]): string {
  return names.length < 2
    ? names.join("")
    : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** A receiver's centre in words: "92.35 MHz", "446.1 MHz", to the kHz at most. */
export const centreWords = (mhz: number) => `${+mhz.toFixed(3)} MHz`;

/** A sentence ends with a full stop (or its own ! or ?). */
const stop = (s: string) => (/[.!?]$/.test(s) ? s : `${s}.`);

/** What the bar offers: put the receiver back, send another one where it writes what this move
 * stopped, move anyway (a refusal for pinned stations), or leave it where it is. */
export type BarAct =
  | { kind: "undo"; rx: string; mhz: number }
  | { kind: "instead"; rx: string; mhz: number }
  | { kind: "force"; rx: string; mhz: number }
  | { kind: "leave" }
  // a receiver set aside for another program: use it again (aside.ts)
  | { kind: "back"; rx: string };

export interface Bar {
  /** Its lamp: something stopped or was refused (trouble), something is written now (on), or
   * nothing to say about kept stations (none). */
  tone: "trouble" | "on" | "none";
  /** The first sentence, said strongest. */
  lead: string;
  /** The sentences after it. */
  rest: string[];
  acts: { act: BarAct; label: string; title?: string }[];
  /** What the line is about, for a screen reader; a move's where none is given. */
  label?: string;
}

/** The whole line, as a screen reader is told it once. */
export const barText = (b: Bar) => [b.lead, ...b.rest].join(" ");

export interface BarOpts {
  /** Whether a kept station is only shown live, never written (its kind's words aren't kept). */
  live?: (id: string) => boolean;
  /** The answer is Undo's: the receiver went back. */
  undid?: boolean;
  /** A kept station's name by id (the stations view), for those the answer names by id only. */
  name?: (id: string) => string | null;
  /** The receiver a station left waiting waits for: the one the moved receiver covered for. */
  waitsFor?: (id: string) => string | null;
  /** Whether a station the move left waiting still waits, as the stations view says now (its
   * `waiting_on`); unknown, it does. Those that don't are no longer named. */
  stillWaits?: (id: string) => boolean;
  /** Whether a station the move stopped runs again now, on whichever receiver; unknown, it
   * doesn't. Those that do are no longer said to have stopped. */
  runsAgain?: (id: string) => boolean;
}

/** The line after a move (or an Undo) from its answer. */
export function movedBar(r: MoveResult, o: BarOpts = {}): Bar {
  const live = o.live ?? (() => false),
    A = letter(r.receiver.id),
    rest: string[] = [];
  const lead = !r.receiver.moved
    ? `Receiver ${A} is already at ${centreWords(r.receiver.center_mhz)}.`
    : o.undid
      ? `Receiver ${A} is back at ${centreWords(r.receiver.center_mhz)}.`
      : `Receiver ${A} moved to ${centreWords(r.receiver.center_mhz)}.`;
  // what is written (or shown live) now, and by which receiver: what this one started, then what
  // another took over; a station shown live is never said to be written
  const failed = new Set(r.failed.map((f) => f.id));
  const by = new Map<string, Named[]>();
  const add = (rx: string, s: Named) => {
    const k = `${live(s.id) ? "shown live" : "written"} now by ${letter(rx)}`;
    by.set(k, [...(by.get(k) ?? []), s]);
  };
  // first, what the move left waiting for its own receiver and still waits (none are said to have
  // stopped; once none wait, nothing is said of them)
  const waits = new Set(r.waiting),
    waiting = r.waiting.filter((id) => o.stillWaits?.(id) ?? true);
  if (waiting.length) {
    const known = new Map(
      [...r.stopped, ...r.started, ...r.handed, ...r.failed].map((s) => [s.id, s.name]),
    );
    rest.push(
      ...waitingWords(
        waiting,
        (id) => known.get(id) ?? o.name?.(id) ?? id,
        (id) => o.waitsFor?.(id) ?? null,
      ),
    );
  }
  for (const s of r.started) if (!failed.has(s.id)) add(r.receiver.id, s);
  for (const s of r.handed) if (!failed.has(s.id)) add(s.to, s);
  for (const [k, ss] of by) rest.push(`${andList(ss.map((s) => s.name))}: ${k}.`);
  const stopped = r.stopped.filter((s) => !waits.has(s.id) && !(o.runsAgain?.(s.id) ?? false));
  if (stopped.length) {
    const n = stopped.length,
      names = andList(stopped.map((s) => s.name));
    rest.push(
      n === 1
        ? `${names} stopped; still your station, it starts again when a receiver hears it.`
        : `${names} stopped; still your stations, they start again when a receiver hears them.`,
    );
  }
  for (const f of r.failed)
    rest.push(f.why ? `${f.name} didn't start: ${stop(f.why)}` : `${f.name} didn't start.`);
  if (r.paused && by.size) rest.push("Listening is paused: nothing is written until you resume.");
  const acts: Bar["acts"] = [];
  // another receiver to write what this move stopped: while any of it still doesn't run
  const still = r.stopped.filter((s) => !(o.runsAgain?.(s.id) ?? false));
  if (r.instead && still.length) {
    const I = letter(r.instead.id),
      names = andList(still.map((s) => s.name));
    acts.push({
      act: { kind: "instead", rx: r.instead.id, mhz: r.instead.center_mhz },
      label: `Move ${I} there`,
      title: `Move receiver ${I} to ${centreWords(r.instead.center_mhz)}, where it writes ${names}`,
    });
  }
  if (r.undo && r.receiver.moved)
    acts.push({
      act: { kind: "undo", rx: r.receiver.id, mhz: r.undo.center_mhz },
      label: "Undo",
      title: `Put receiver ${A} back at ${centreWords(r.undo.center_mhz)}`,
    });
  const tone =
    stopped.length || r.failed.length || waiting.length ? "trouble" : by.size ? "on" : "none";
  return { tone, lead, rest, acts };
}

/** A refusal of a move, as an ApiError (lib/http.ts) carries it: the server's sentence, its code
 * and fields. */
export interface MoveRefusal {
  status: number;
  code: string | null;
  message: string;
  data: Record<string, unknown>;
}

/** The line when a receiver didn't move. Pinned stations name what it would stop, with Move anyway
 * and Leave it; anything else (a scan or the hand tuner holding it, a place it can't go) is the
 * server's own sentence and nothing more. `mhz` is where it was asked to go. */
export function refusedBar(rx: string, mhz: number, e: MoveRefusal, o: BarOpts = {}): Bar {
  if (e.code === "pinned") {
    const pinned = listOf(e.data.pinned, namedOf),
      A = letter(rx);
    if (pinned.length) {
      const live = o.live ?? (() => false),
        names = andList(pinned.map((s) => s.name)),
        n = pinned.filter((s) => live(s.id)).length;
      const verb = n === pinned.length ? "shown live" : n ? "written or shown live" : "written";
      return {
        tone: "trouble",
        lead: `Receiver ${A} stays: it is pinned to ${names}.`,
        rest: [
          `Moving it to ${centreWords(mhz)} would stop ${pinned.length === 1 ? "it" : "them"} being ${verb}.`,
        ],
        acts: [
          {
            act: { kind: "force", rx, mhz },
            label: "Move anyway",
            title: `Move receiver ${A} to ${centreWords(mhz)}: ${names} stop${pinned.length === 1 ? "s" : ""} until a receiver hears ${pinned.length === 1 ? "it" : "them"}`,
          },
          { act: { kind: "leave" }, label: "Leave it" },
        ],
      };
    }
  }
  // set aside for another program: the page's words, and the way to use it again
  if (e.code === "set_aside")
    return {
      tone: "trouble",
      lead: `Receiver ${letter(rx)} stays: it is set aside for another program.`,
      rest: ["Use it again before moving it."],
      acts: [{ act: { kind: "back", rx }, label: "Use it again" }],
    };
  return {
    tone: "trouble",
    lead: stop(e.message || `Receiver ${letter(rx)} didn't move.`),
    rest: [],
    acts: [],
  };
}

/** Where a move's line left its receiver (`at`, MHz; null where the page didn't know) and when the
 * line was shown (`shown`, ms). */
export interface LineAt {
  rx: string;
  at: number | null;
  shown: number;
}

/** Whether a move's line no longer holds: a radio view asked for after it was shown (`asked`, ms;
 * one asked before may predate the move) has its receiver somewhere else than the move left it
 * (the server moved it since: sent it to cover, or back). Its Undo and its offers would then act
 * on a move the line doesn't speak of, so the line goes. */
export function lineGone(
  line: LineAt,
  receivers: readonly { id: string; center_mhz: number }[],
  asked: number,
): boolean {
  if (line.at == null || asked < line.shown) return false;
  const rx = receivers.find((x) => x.id === line.rx);
  return !!rx && Math.abs(rx.center_mhz - line.at) > 0.0005;
}
