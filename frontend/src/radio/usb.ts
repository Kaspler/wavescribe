// What the page says where it offers no USB receiver, from what the server says beside the ones it
// lists (GET /api/manage/radio, /api/manage/receivers?scan=1): why the radio tools' listing failed,
// how many receivers macOS itself sees on USB, and what holds one the tools didn't list. Pure: no
// page or network here, so the node tests run it as it is.

/** Why the radio tools' listing of USB receivers failed: a plain reason, and the tool's own line
 * ("" when it said nothing). */
export interface Listing {
  error: string;
  detail: string;
}

/** What the server says of USB beside the receivers it lists. */
export interface Usb {
  /** Null when the listing worked. */
  listing: Listing | null;
  /** The receivers macOS itself sees on USB, set up or not; null where that can't be told. */
  seen: number | null;
  /** What holds each receiver macOS sees that neither the tools nor a receiver set up account
   * for: a program's name, or "another Wavescribe". */
  held: string[];
}

/** Nothing said: a server that says none of it, or a screen not told. */
export const NO_USB: Usb = { listing: null, seen: null, held: [] };

/** What macOS sees beyond the receivers already set up and plugged in (`ours`), for adding
 * another: its count less those, so "the Mac sees a receiver Wavescribe can't reach" is said only
 * of one more than Wavescribe uses, and "check the plug" where it sees no more. */
export function usbBeyond(u: Usb, ours: number): Usb {
  return u.seen == null ? u : { ...u, seen: Math.max(0, u.seen - Math.max(0, ours)) };
}

/** The server's `listing`: null when it is absent, or isn't a reason. */
export function listingOf(x: unknown): Listing | null {
  if (!x || typeof x !== "object") return null;
  const { error, detail } = x as Record<string, unknown>;
  return typeof error === "string" && error.trim()
    ? { error: error.trim(), detail: typeof detail === "string" ? detail : "" }
    : null;
}

/** The server's `listing`, `usb_seen` and `usb_held`, from a view that lists the receivers. */
export function usbOf(v: unknown): Usb {
  if (!v || typeof v !== "object") return NO_USB;
  const o = v as Record<string, unknown>;
  const seen = typeof o.usb_seen === "number" && o.usb_seen >= 0 ? Math.floor(o.usb_seen) : null;
  // Each as the server's `held_elsewhere` (trouble.ts heldOf): the program, or another Wavescribe.
  const held = (Array.isArray(o.usb_held) ? o.usb_held : [])
    .filter((h): h is Record<string, unknown> => !!h && typeof h === "object")
    .map((h) =>
      h.other_wavescribe === true
        ? "another Wavescribe"
        : typeof h.program === "string" && h.program.trim()
          ? h.program.trim()
          : "a program",
    );
  return { listing: listingOf(o.listing), seen, held };
}

/** Said after "Plug one in…" where macOS itself sees no receiver: for whoever has one plugged in,
 * what to check; no fault for whoever has none yet. */
export const UNSEEN =
  "If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or the hub.";

/** What is said where no receiver is offered and the radio tools are there:
 * - `unreachable`: macOS sees one, but the tools listed none or failed;
 * - `failed`: the listing failed, and macOS sees none or can't tell;
 * - `unseen`: macOS sees none: "plug one in", and what to check if one is;
 * null: nothing more than "plug one in" (macOS can't tell, and the listing worked).
 * `detail` is the tool's own line, for a Details fold ("" for none). */
export type UsbNote =
  | { kind: "unseen"; text: string }
  | { kind: "unreachable" | "failed"; text: string; detail: string };

export function usbNote(u: Usb): UsbNote | null {
  if (u.seen != null && u.seen > 0) {
    const why =
      u.listing?.error ??
      (u.held.length ? `another program holds it (${u.held[0]})` : "the radio tools don't find it");
    return {
      kind: "unreachable",
      text: `The Mac sees a receiver, but Wavescribe can't reach it: ${why}.`,
      detail: u.listing?.detail ?? "",
    };
  }
  if (u.listing)
    return {
      kind: "failed",
      text: `Wavescribe couldn't ask USB for receivers: ${u.listing.error}.`,
      detail: u.listing.detail,
    };
  return u.seen === 0 ? { kind: "unseen", text: UNSEEN } : null;
}

/** Where the radio tools themselves can't be found. The Mac app carries its own, so there one
 * missing means reinstalling the app, never a command to type: these are the app's words. Outside
 * it, the page names the tools to install (Receivers.tsx). */
export const APP_TOOLS_GONE = {
  /** Where a receiver would be offered. */
  see: "Wavescribe can't see USB receivers yet: the app's own receiver tools couldn't be found. Reinstall Wavescribe, and report it if it happens again.",
  /** Under "Not working?". */
  finds:
    "Wavescribe finds and tunes USB receivers with the app's own receiver tools, which couldn't be found: reinstall Wavescribe, and report it if it happens again.",
  /** Where a scan would start. */
  scan: "Scanning needs the app's own receiver tools, which couldn't be found: reinstall Wavescribe, and report it if it happens again.",
};
