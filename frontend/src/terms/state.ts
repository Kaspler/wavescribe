// The terms of use on the page: the text and whether it is accepted (GET /api/v1/terms), accepting
// it (POST …/accept, its own explicit call, which the server records as the page's), and the one place every refusal with code
// "terms" lands, whichever request it came from, so the page asks the same way everywhere.
import { ApiError, onTermsRefusal, v1 } from "../lib/http";
import { emit } from "../lib/store";
import { type Screen, type TermsView, screenFor, whatFor } from "./words";

export const TS: {
  view: TermsView | null;
  /** Skip for now: the app until the next start; whatever waits for the terms still asks. */
  skipped: boolean;
  /** A refusal waiting for the terms: what the person tried, and where they were. */
  asked: { what: string; back: string } | null;
  /** Where to return after accepting from the read page. */
  back: string | null;
} = { view: null, skipped: false, asked: null, back: null };

export async function loadTerms(): Promise<TermsView | null> {
  try {
    TS.view = (await v1("GET", "/api/v1/terms")) as TermsView;
  } catch {
    TS.view = null; // another device: no terms here, so nothing waits for them
  }
  emit("terms");
  return TS.view;
}

/** Accepts the text as shown (its version and hash); the server refuses another. */
export async function acceptTerms(): Promise<{ ok: true } | { ok: false; error: string }> {
  const v = TS.view;
  if (!v?.version || !v.sha256) return { ok: false, error: "There is no text to accept." };
  try {
    TS.view = (await v1("POST", "/api/v1/terms/accept", {
      body: { version: v.version, sha256: v.sha256 },
    })) as TermsView;
  } catch (e) {
    if (!(e instanceof ApiError))
      return { ok: false, error: "Couldn't reach Wavescribe: is it still running?" };
    await loadTerms(); // a changed text: show the one on this Mac now
    return { ok: false, error: e.message };
  }
  TS.asked = null;
  emit("terms");
  return { ok: true };
}

export const screen = (): Screen => screenFor(TS.view, TS.skipped);

/** Whether something new would be refused for the terms now (a server that has none: never). */
export const termsWait = (): boolean =>
  !!TS.view?.available && !!TS.view.required && !TS.view.accepted;

/** Opens the terms to read and accept, coming back to `back` (where the person is) once accepted. */
export function readTerms(back = location.hash || "#/") {
  TS.back = back;
  closeAsk();
  location.hash = "#/terms";
}

export function skip() {
  TS.skipped = true;
  emit("terms");
}

export function closeAsk() {
  TS.asked = null;
  emit("terms");
}

function asked(url: string) {
  if (TS.view?.accepted) return;
  TS.asked = { what: whatFor(url), back: location.hash || "#/" };
  emit("terms");
}

/** Every request refused for the terms opens the one panel that asks for them, wherever the person
 * was; the refusal itself goes on to its caller. */
export function watchTerms() {
  onTermsRefusal(asked);
}

/** The Mac app's own bridge (the shell's `wavescribe` message handler); a browser tab has none. */
type Bridge = { postMessage: (m: unknown) => void };
const bridge = (): Bridge | null =>
  (window as unknown as { webkit?: { messageHandlers?: { wavescribe?: Bridge } } }).webkit
    ?.messageHandlers?.wavescribe ?? null;
export const canQuit = () => !!bridge();
export const quitApp = () => bridge()?.postMessage({ action: "quit" });

/** Save a copy: TERMS.md, the text exactly as shown. */
export function saveCopy(): boolean {
  const text = TS.view?.markdown;
  if (!text) return false;
  try {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
    a.download = "TERMS.md";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    return true;
  } catch {
    return false;
  }
}
