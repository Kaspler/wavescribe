// Where the assistant runs (src/wavescribe/outside/, GET /api/manage/jobs), as the page says it:
// one line for where it runs and how it fares, the header's mark when what it is sent leaves this
// Mac, the line under an answer made elsewhere, what a test found, and where a key is kept. The
// server's own words where it has them (place, remote_why, why); never the key, only its last
// four characters. Pure: no imports at run time, so the node tests read it directly.

export type Where = "built_in" | "program" | "online";
export type JobState = "built_in" | "ready" | "on_built_in" | "not_running";
export type Source = "built_in" | "program" | "online";
/** Where the person chooses it to run, in the page's four places: a program on this Mac and one on
 * another computer of theirs are both `program` to the server (`mine` tells them apart). */
export type Place = "built_in" | "program" | "mine" | "online";

export interface KeyStatus {
  where: "keychain" | "file" | "environment" | string;
  ends: string | null;
  error?: string;
}

export interface JobStatus {
  job: string;
  source: Source;
  address?: string;
  model?: string;
  program?: string;
  mine?: boolean;
  plain_http?: boolean;
  fallback?: "built_in" | "none";
  where: Where;
  online: boolean;
  leaves: boolean;
  remote?: boolean;
  remote_why?: string | null;
  /** Where it runs now, as an answer would keep it, and the server's words for it. */
  place?: AnswerPlace;
  place_words?: string;
  tested?: boolean | null;
  program_name?: string | null;
  note?: string | null;
  key?: KeyStatus | null;
  state: JobState;
  why?: string | null;
  since?: number | null;
  built_in_available?: boolean;
  error?: string | null;
  warning?: string;
}

/** What the hub's status carries for the header (`jobs.assistant`): no address. */
export interface Brief {
  where: Where;
  online: boolean;
  leaves: boolean;
  state: JobState;
  model?: string | null;
}

/** A model program answering on this Mac (POST /api/manage/programs/look). */
export interface Found {
  address: string;
  name: string;
  program?: string;
  version?: string | null;
  models: string[];
  note?: string | null;
}

/** A kind of radio, and whether what it says may go to a model online (`classes`): `online` in
 * effect now (switched on and its send_out confirmation given); `confirmed`, that confirmation
 * given (broadcast asks none); `waits`, switched on but the confirmation taken back since, so it
 * waits for it and comes back the moment it is given again. */
export interface ClassRow {
  online: boolean;
  switchable: boolean;
  confirmed?: boolean;
  waits?: boolean;
  /** The plain words beside this kind's switch (null for broadcast). */
  warning?: string | null;
  /** A fact about this kind where there is one ("nothing of it to send today"), else null. */
  note?: string | null;
}

/** What a test found (POST /api/manage/jobs/<job>/test). */
export interface Tested {
  ok: boolean;
  where: Where;
  host?: string;
  model?: string;
  remote?: boolean;
  models?: number;
  model_listed?: boolean;
  answer?: string;
  ms?: number;
  error?: string;
  code?: string;
}

/** Settings → Languages, at Where models run (the page is the router's; the section scrolls in). */
export const RUN_HASH = "#/settings/languages/run";

export const PLACES: readonly Place[] = ["built_in", "program", "mine", "online"];

/** Where it is set to run, as one of the four places. */
export function placeOf(s: Pick<JobStatus, "source" | "mine"> | null | undefined): Place {
  if (!s || s.source === "built_in") return "built_in";
  if (s.source === "online") return "online";
  return s.mine ? "mine" : "program";
}

/** The host of an address, or "" (shown beside where it runs; never anything of a key). */
export function hostOf(address: string | null | undefined): string {
  if (!address) return "";
  const m = /^[a-z][a-z0-9+.-]*:\/\/(?:[^@/?#]*@)?(\[[^\]]*\]|[^/:?#]*)/i.exec(address.trim());
  return m ? m[1].replace(/^\[|\]$/g, "") : "";
}

/** Plain http to another computer: then no key goes with it, and the server warns. */
export function isPlain(address: string): boolean {
  const a = address.trim().toLowerCase();
  if (!a.startsWith("http://")) return false;
  const h = hostOf(a);
  return !(h === "localhost" || h === "::1" || /^127\./.test(h));
}

const clock = (since: number | null | undefined): string | null => {
  if (!since) return null;
  const d = new Date(since * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

/** The one line for where it runs and how it fares. `head` is said first, in bold. */
export interface Line {
  icon: "laptop" | "network" | "globe" | "warn";
  trouble: boolean;
  head: string;
  rest: string;
  untested: boolean;
}

export function lineOf(s: JobStatus, builtIn: string | null): Line {
  const model = s.model || "a model";
  const inProgram = s.program_name ? `in ${s.program_name}: ${model}` : model;
  const host = hostOf(s.address);
  const at = clock(s.since);
  const why = s.why ? `${at ? `At ${at}, ` : ""}${s.why}` : null;
  const other = s.where === "online" ? "the service" : "the program";
  if (s.state === "on_built_in") {
    return {
      icon: "warn",
      trouble: true,
      head: "On this Mac for now.",
      untested: false,
      rest: ` ${why ? `${why}. ` : ""}For a minute the built-in model answers and nothing is sent; then the next job tries ${other} again.`,
    };
  }
  if (s.state === "not_running") {
    return {
      icon: "warn",
      trouble: true,
      head: "Not answering.",
      untested: false,
      rest: ` ${why ? `${why}. ` : ""}${s.built_in_available ? "It is set not to use the built-in model instead" : "There's no built-in model to answer instead"}, so jobs fail and say so; the next one tries ${other} again.`,
    };
  }
  if (s.where === "built_in") {
    return builtIn
      ? {
          icon: "laptop",
          trouble: false,
          head: "Runs on this Mac",
          rest: `, in the built-in model, ${builtIn}.`,
          untested: false,
        }
      : {
          icon: "warn",
          trouble: true,
          head: "Nothing answers yet.",
          rest: " Download a model that answers under This machine, or run the assistant somewhere else.",
          untested: false,
        };
  }
  if (s.remote) {
    return {
      icon: "globe",
      trouble: false,
      head: "Counts as online.",
      untested: true,
      rest: ` ${s.program_name || "The program"} runs ${model}, but ${s.remote_why || "it may run it elsewhere"}, so it gets only what may go online.`,
    };
  }
  if (s.where === "program" && s.leaves) {
    return {
      icon: "network",
      trouble: false,
      head: "Runs on another computer of yours",
      rest: `, ${host}, ${inProgram}.`,
      untested: true,
    };
  }
  if (s.where === "program")
    return {
      icon: "laptop",
      trouble: false,
      head: "Runs on this Mac",
      rest: `, ${inProgram}.`,
      untested: true,
    };
  return {
    icon: "globe",
    trouble: false,
    head: "Runs online",
    rest: `, at ${host}: ${model}.`,
    untested: true,
  };
}

/** The header's mark: shown whenever what the assistant is sent leaves this Mac, saying the true
 * state in a word; null when nothing leaves. */
export function markOf(
  b: Brief | null | undefined,
): { label: string; icon: "globe" | "network"; trouble: boolean; aria: string } | null {
  if (!b || !b.leaves) return null;
  // Online is the word for anything counted as online, a program's model run elsewhere included.
  const online = b.online || b.where === "online";
  const word = online ? "Online" : "Another computer";
  const icon = online ? "globe" : "network";
  const where = online ? "runs online" : "runs on another computer of yours";
  if (b.state === "on_built_in")
    return {
      label: `${word} · paused`,
      icon,
      trouble: true,
      aria: `The assistant ${where}, paused: the built-in model answers for now`,
    };
  if (b.state === "not_running")
    return {
      label: `${word} · not answering`,
      icon,
      trouble: true,
      aria: `The assistant ${where}, not answering: jobs fail until it answers`,
    };
  return { label: word, icon, trouble: false, aria: `The assistant ${where}` };
}

/** Where an answer's model ran, kept with the answer as it was then (Ask's done event, a kept
 * summary, an alert a model raised or checked): `place` and the server's `place_words`. Older
 * answers carry neither, and say nothing. */
export type AnswerPlace = "built_in" | "this_mac" | "own_computer" | "online";
export interface Placed {
  place?: AnswerPlace | string | null;
  place_words?: string | null;
  leaves?: boolean | null;
}

/** The line under an answer: the server's words for where its model ran, nothing for the
 * built-in model as set. `brief`, the header's status when it was answered (a question's only),
 * says an answer made here because the outside model failed. */
export interface Answered {
  icon: "laptop" | "network" | "globe";
  text: string;
  model: string;
}

const PLACE_ICON: Record<string, Answered["icon"]> = {
  this_mac: "laptop",
  own_computer: "network",
  online: "globe",
};

export function answeredBy(
  a: Placed & { model?: string | null },
  brief?: Brief | null,
): Answered | null {
  if (!a.place || !a.place_words) return null;
  const m = a.model || "a model";
  if (a.place === "built_in") {
    if (!brief || brief.where === "built_in" || brief.state !== "on_built_in") return null;
    return {
      icon: "laptop",
      text: `Answered ${a.place_words}, as ${brief.where === "online" ? "the online model" : "the program"} didn't answer, by`,
      model: m,
    };
  }
  return { icon: PLACE_ICON[a.place] || "globe", text: `Answered ${a.place_words} by`, model: m };
}

/** On an alert a model raised (a rule in words) or checked: where it ran, in the server's words;
 * nothing for the built-in model, a keyword-only alert or an older one. */
export function alertPlace(a: Placed & { kind?: string }): string | null {
  if (!a.place || !a.place_words || a.place === "built_in") return null;
  return `${a.kind === "llm" ? "Found" : "Checked"} by the assistant ${a.place_words}.`;
}

const and = (xs: string[]) =>
  xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** The stations a question didn't read because what they say doesn't go to a model off this Mac
 * (the answer's `left_out`), by name. */
export function leftOutLine(names: string[]): string | null {
  if (!names.length) return null;
  return names.length === 1
    ? `Didn't read ${names[0]}: its kind of radio doesn't go online.`
    : `Didn't read ${and(names)}: their kinds of radio don't go online.`;
}

/** What a test found, in a sentence. */
export function testWords(t: Tested): string {
  if (t.where === "built_in")
    return t.ok ? "The built-in model answers, on this Mac." : "No built-in model can answer yet.";
  if (!t.ok)
    return t.code === "terms"
      ? "Not asked: nothing goes to another computer or online until you accept the terms of use."
      : `No answer: ${t.error || "it didn't answer"}.`;
  const took = t.ms != null ? ` in ${(t.ms / 1000).toFixed(1)} s` : "";
  const m = t.model || "the model";
  if (t.remote) return `It answered${took}, but it runs ${m} elsewhere, so it counts as online.`;
  if (t.model_listed === false)
    return `It answered${took}, but doesn't list ${m} among its ${t.models ?? 0} models: check the model's name as it gives it.`;
  return `It answered${took}${t.models != null ? `, and lists ${m} among its ${t.models} model${t.models === 1 ? "" : "s"}` : ""}.`;
}

/** Where a key is kept, in words. */
export function keyWhere(k: KeyStatus | null | undefined): string {
  if (!k) return "";
  if (k.where === "keychain") return "in the Keychain";
  if (k.where === "file") return "in a file only you can read";
  if (k.where === "environment") return "from the environment";
  return k.where;
}
