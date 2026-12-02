// The terms of use, as the page needs them (GET /api/manage/setup/terms, src/wavescribe/terms.py):
// which screen comes first, what a refusal asked for, and the text without its own title. Pure:
// the tests read it as it is.
import type { Block } from "../help/markdown";

export type TermsView = {
  available: boolean;
  version?: string;
  sha256?: string;
  heading?: string;
  /** The Terminal's three lines, word for word. */
  summary?: string[];
  markdown?: string;
  /** What a new version changed, two or three lines, when the server says. */
  /** The new version's few lines, when an older version was accepted (may be empty). */
  what_changed?: string[] | null;
  accepted: boolean;
  changed: boolean;
  accepted_at?: number | null;
  accepted_previous?: { version: string; at: number | null } | null;
  /** Whether anything waits for the terms; off, nothing asks for them. */
  required: boolean;
};

export type Screen = "first" | "changed" | null;

/** The screen shown before the app: the terms the first time, or what changed when a new
 * version waits; none once accepted, when nothing asks for them, or after Skip for now. */
export function screenFor(v: TermsView | null, skipped: boolean): Screen {
  if (!v || !v.available || !v.required || v.accepted || skipped) return null;
  return v.changed ? "changed" : "first";
}

/** What the page says wherever a request refused for the terms would show its words. Never the
 * server's: they tell a Terminal or an agent how to accept, and here the panel asks (TermsAsk). */
export const TERMS_WAIT =
  "What you asked for waits until you accept the terms of use. Read and accept them first.";

/** An error thrown for a request refused until the terms are accepted, by any of the page's fetch
 * helpers (ApiError and the like carry the answer as `data`; others copy its `code`). */
export function waitsForTerms(e: unknown): boolean {
  const x = e as { code?: unknown; data?: { code?: unknown } | null } | null;
  return !!x && typeof x === "object" && (x.code === "terms" || x.data?.code === "terms");
}

/** A refusal that waits for the terms: always 409 with code "terms". */
export function isTermsRefusal(status: number, data: unknown): boolean {
  return (
    status === 409 &&
    !!data &&
    typeof data === "object" &&
    (data as { code?: unknown }).code === "terms"
  );
}

/** What the person tried to do, in words after "To …", from the refused address. */
export function whatFor(url: string): string {
  const path = url.replace(/^[a-z]+:\/\/[^/]+/i, "").split(/[?#]/)[0];
  if (/\/stations\/[^/]+\/start$/.test(path)) return "hear or add a station";
  if (/\/manage\/hear$/.test(path)) return "hear a station";
  if (/\/stations\/[^/]+\/translate-later$/.test(path)) return "translate what was already heard";
  if (/\/receivers\/[^/]+\/move$/.test(path)) return "move a receiver";
  if (/\/receivers\/[^/]+\/monitor$/.test(path)) return "listen with a receiver";
  if (/\/receivers\/[^/]+\/check$/.test(path)) return "check a receiver";
  if (/\/radio\/(look|scan)$/.test(path) || /\/live\/[^/]+\/scan$/.test(path))
    return "look around with a receiver";
  if (/\/radio\/tune$/.test(path) || /\/live\/[^/]+$/.test(path)) return "listen with a receiver";
  if (/\/models\/[^/]+\/fetch$/.test(path) || /\/setup\/downloads$/.test(path))
    return "download a model";
  if (/^\/api\/ask(\/|$)/.test(path)) return "ask about what was said";
  if (/^\/api\/digest(\/|$)/.test(path)) return "make a summary";
  if (/\/outputs\/[^/]+\/test$/.test(path)) return "send a test";
  // what goes online, or listens, waits for the terms on a home that never accepted them
  if (/\/ear(\/scan)?$/.test(path)) return "listen with a receiver";
  if (/\/catalog\/stations\/refresh$/.test(path)) return "download the station directory";
  if (/\/catalog\/stations$/.test(path)) return "search the station directory online";
  if (/\/catalog\/models$/.test(path)) return "find a model online";
  if (/\/manage\/playlist$/.test(path)) return "read a playlist from its address";
  if (/\/manage\/remote\/probe$/.test(path)) return "reach another Wavescribe";
  if (/\/manage\/probe$/.test(path)) return "check a stream address";
  if (/\/rules\/suggest$/.test(path)) return "suggest words for a rule";
  return "do this";
}

/** The text's blocks (parseMarkdown's) without its own title and version line: the page says
 * those itself. */
export function textBlocks(blocks: Block[]): Block[] {
  let i = 0;
  if (blocks[i]?.t === "h" && (blocks[i] as { level: number }).level === 1) i++;
  const b = blocks[i];
  if (b?.t === "p" && b.c[0]?.t === "text" && /^Version\b/.test(b.c[0].v)) i++;
  return blocks.slice(i);
}

/** "29 November 2026", in this browser's way of writing dates. */
export function dayWords(at: number | null | undefined): string | null {
  if (typeof at !== "number" || !Number.isFinite(at)) return null;
  return new Intl.DateTimeFormat([], { dateStyle: "long" }).format(at * 1000);
}

/** The line under the read-again page's heading. */
export function acceptedLine(v: TermsView): string | null {
  if (!v.accepted) return null;
  const when = dayWords(v.accepted_at);
  return `You accepted version ${v.version}${when ? ` on ${when}` : ""}.`;
}

/** The lead of the changed screen. A version or a day the record doesn't hold is left out, never
 * shown as a placeholder. */
export function changedLead(v: TermsView): string {
  const p = v.accepted_previous;
  const when = p ? dayWords(p.at) : null;
  const now = v.version ? `Version ${v.version}` : "This version";
  if (p?.version)
    return `${now} replaces version ${p.version}${when ? `, which you accepted on ${when}` : ""}.`;
  return `${now} replaces the version you accepted${when ? ` on ${when}` : " before"}.`;
}

export const W = {
  eyebrowFirst: "Welcome to Wavescribe",
  first: "Before you start",
  changed: "The terms of use have changed",
  read: "Terms of use",
  leadFirst: "Please read this once. It's always in Help.",
  leadNotYet:
    "Wavescribe starts receiving, downloading and writing once you've read and accepted these.",
  whatChanged: "What changed:",
  // the first sentence is the server's own (terms.py KEEP_RUNNING), word for word
  carriesOn:
    "Stations that are already running keep running. Starting anything new waits until you accept.",
  tick: "I have read the terms of use and I accept them.",
  tickFirst: "Tick the box first.",
  acceptContinue: "Accept and continue",
  accept: "Accept",
  notNow: "Not now",
  quit: "Quit",
  skip: "Read them later",
  save: "Save a copy",
  version: (v: string) => `Terms of use · version ${v}`,
  back: "Back",
  accepted: "Accepted. Wavescribe can start now.",
  askHead: "First, the terms of use",
  ask: (what: string) => `To ${what}, read and accept the terms of use, once.`,
  askRead: "Read the terms",
  /** Said on the first run's downloads before the press, so the panel isn't a surprise. */
  downloadWaits: "Downloading waits until you accept the terms of use. Read and accept them first.",
  banner:
    "The terms of use have changed. Stations that are already running keep running; starting anything new waits until you accept.",
  bannerSee: "See what changed",
  failed: "Couldn't load the terms of use: is Wavescribe still running?",
  saveFailed: "Couldn't save a copy here: the terms are also in Help.",
};
