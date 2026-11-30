// Radio with no receiver to show: none set up yet, or every one set up unplugged. What a receiver
// is, in a curious person's words, what to get, and what is true now of the ones there are; the
// screen draws it (NoReceiver.tsx). Nothing here is a fault: it is how Radio starts.
import type { Trouble } from "./trouble";
import type { UsbNote } from "./usb";

/** Where "Meanwhile: stations from around the world" leads: the page for internet stations. */
export const INTERNET_HASH = "#/internet";

/** My setup, where a receiver's antenna is chosen. */
export const SETUP_HASH = "#/radio/setup";

/** Why My setup has something to ask, said with its button: receivers not plugged in, and
 * receivers with no antenna chosen (by their letters); null where it asks nothing, and the way
 * there is a plain link. */
export function setupAsks(unplugged: readonly string[], noAntenna: readonly string[]): string | null {
  const parts: string[] = [];
  if (unplugged.length) parts.push(unplugged.length === 1 ? `Receiver ${unplugged[0]} isn't plugged in` : `Receivers ${andList(unplugged, 4)} aren't plugged in`);
  if (noAntenna.length) parts.push(noAntenna.length === 1 ? `Receiver ${noAntenna[0]} has no antenna chosen` : `Receivers ${andList(noAntenna, 4)} have no antenna chosen`);
  return parts.length ? `${parts.join("; ")}.` : null;
}

export type NoneKind = "nothing" | "unplugged";

/** Whether Radio has no receiver to show: none set up (`nothing`), or every one unplugged, as
 * its trouble says (`unplugged`); null while any can run. */
export function noneOf<R extends { id: string }>(receivers: readonly R[], trouble: (rx: R) => Trouble | null | undefined): NoneKind | null {
  if (!receivers.length) return "nothing";
  return receivers.every((rx) => trouble(rx) === "unplugged") ? "unplugged" : null;
}

/** "A", "A and B", "A, B and C"; past `max`, "A, B and 3 more". */
export function andList(xs: readonly string[], max = 3): string {
  const shown = xs.length > max ? [...xs.slice(0, max - 1), `${xs.length - max + 1} more`] : xs;
  return shown.length <= 1 ? shown.join("") : `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

export const NONE_TITLE = "The radio around you";
export const NONE_LEAD =
  "With a small USB radio receiver and its antenna, Wavescribe hears what's on the air near you, with no internet at all: FM radio stations, boats, aircraft and radio amateurs.";
export const WHAT_TO_GET =
  "A small USB radio receiver, sold as “RTL-SDR”, comes with a small antenna, for about €40 to €60. One is enough to start; each one more lets Wavescribe listen in one more place at the same time. An antenna outdoors hears much further than the small one in the box.";
export const MEANWHILE = "Meanwhile: stations from around the world";

/** The note under the lead: what is true now. `rx`: the receivers set up, by letter; `waiting`:
 * the kept stations that wait for one; `usb`, with none set up, what the server says of USB
 * (usb.ts): macOS sees none, or the radio tools can't reach one, with the tool's own line in
 * `detail` for a Details fold. */
export function noneNote(kind: NoneKind, rx: readonly string[] = [], waiting: readonly string[] = [], usb: UsbNote | null = null): { head: string; rest: string; detail?: string } {
  if (kind === "nothing") {
    if (usb && usb.kind !== "unseen") return { head: usb.text, rest: "", detail: usb.detail };
    const soon = "Plug one in and it shows up here within a few seconds";
    return { head: "No receiver is plugged in.", rest: usb ? `${soon}. ${usb.text}` : `${soon}, ready to use in one press.` };
  }
  const one = rx.length === 1;
  const head = one ? `Receiver ${rx[0]} isn't plugged in.` : `Receivers ${andList(rx, rx.length)} aren't plugged in.`;
  const wait = waiting.length ? `: ${andList(waiting)} ${waiting.length === 1 ? "waits" : "wait"} for it.` : ".";
  return { head, rest: `${one ? "Plug it back in" : "Plug one back in"} and it carries on by itself${wait}` };
}

/** The dial greyed beside it, named for what it is: a map of the bands, not a promise. */
export const IDLE_DIAL = "What's on the air where you are, by frequency";

/** The receiver a newcomer has just set up, however it was set up (here, Find or Settings): the
 * only one there is, with no antenna chosen yet, as the server says (null: none; a server that
 * says nothing of antennas gets no hint). Null otherwise. */
export function firstReceiver(receivers: readonly { id: string; antenna?: string | null }[]): string | null {
  return receivers.length === 1 && receivers[0].antenna === null ? receivers[0].id : null;
}

/** What a newcomer does next with a first receiver: tell it which antenna it has. */
export function nextStep(rx: string): { text: string; link: string; href: string } {
  return { text: `Receiver ${rx} is ready. Next, pick the antenna that looks like yours, so Wavescribe knows what it can hear.`, link: "Pick its antenna in My setup", href: SETUP_HASH };
}
