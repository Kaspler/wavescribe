// What a receiver can do, from its chip or its lane on the Radio screen: a short menu, each item
// an action the page already has, in a newcomer's words with one line saying what happens. The
// first is what it does now, shown as current. One that can't be done now stays pressable and
// says why (lib/needs.ts). Choosing an item does what it says and no more: Watch only shows the
// band where Watch this band waits, Test only opens My setup where the test is; the one that
// moves the receiver is Look around with it alone, chosen by name. Set aside… lets another
// program use it, and asks first, saying what stops; Use it again takes it back. Pure, so it can
// be tested.
import type { Need } from "../lib/needs";
import type { Job } from "./words";

/** What an item does when chosen. */
export type RxAct = "now" | "stopScan" | "watch" | "look" | "test" | "remove" | "aside" | "back";

export interface RxItem {
  key: RxAct;
  title: string;
  /** What happens, in one line. */
  line: string;
  /** What it does now. */
  current?: boolean;
  /** Why it can't be done now, said when pressed; null when it can. */
  need: Need | null;
}

/** What the menu needs to know beyond the receiver's job. */
export interface RxMenuCtx {
  /** The band a watch with it is offered on, by name, where it is now: its own where people talk
   * there now and then and the radio is open, else one its window holds whole (scan.ts
   * firstWatch); null where none is there. */
  band: { id: string; name: string } | null;
  /** The name of the band it is on now (its window's, manage/dial bandOfWindow); null outside every
   * band. Said where there is nothing to watch there. */
  here?: string | null;
  /** This Wavescribe watches bands: a watch is offered at all. */
  watches: boolean;
  /** The server looks around (it names the groups), with the names of the groups chosen. */
  look: { chosen: string[] } | null;
  /** Another receiver is scanning: one scan runs at a time. */
  otherScan: string | null;
  /** Listening is paused on this Wavescribe. */
  paused: boolean;
  /** Its own scan, where the server says it: the stretch as words ("87.5–108 MHz") and how much
   * of it is swept, when that is known. */
  scan?: { range: string; share: number | null } | null;
  /** The server can set a receiver aside for another program (its radio view says each one's
   * `state`); an older one can't, and Set aside… is left out. */
  aside?: boolean;
  /** A receiver is being set aside or taken back just now (the server answers in some seconds). */
  acting?: boolean;
}

const L = (id: string) => (id.length === 1 ? id.toUpperCase() : id);
const cap = (s: string) => s.replace(/^\w/, (c) => c.toUpperCase());
export const andWords = (xs: readonly string[]) =>
  xs.length <= 1 ? (xs[0] ?? "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** Its line for staying where it is: what keeps running there. */
function stayLine(job: Job): string {
  const keeps = [
    job.writing.length && `keeps writing ${andWords(job.writing)}`,
    job.showing.length && `keeps showing ${andWords(job.showing)} live`,
  ].filter(Boolean);
  const what = keeps.length
    ? `It ${keeps.join(" and ")} where it is`
    : "Nothing runs on it: it stays free, and its lane shows what it picks up while you look";
  return `${what}${job.hearing ? `; ${job.hearing}` : ""}.`;
}

/** Why there is no band to watch with receiver `A` where it is now, `here` being the band its
 * window is on (null: outside every band): a watch waits for people talking now and then, and none
 * is there. Never a band it isn't on. */
export function nothingToWatch(A: string, here: string | null): string {
  const why = here
    ? `no band in its window (${here}) has people talking now and then`
    : "its window is outside every band on the scale";
  return `Nothing to watch where ${A} is now: ${why}. Move ${A} to a band where people talk now and then; its card on the scale offers Watch this band.`;
}

/** The menu for receiver `id`, doing `job` now. */
export function rxMenuItems(id: string, job: Job, c: RxMenuCtx): RxItem[] {
  const A = L(id),
    t = job.trouble,
    need = (key: string, say: string): Need => ({ id: `rx-${id}-${key}`, say });
  const looking = job.words === "looking around",
    scanning = job.words === "scanning";
  // what holds it just now, where something other than its stations does
  const held = t ? t.sentence : !job.movable ? `${A} is ${job.words} just now.` : null;
  const items: RxItem[] = [];

  // not plugged in: nothing can be tuned, looked at or heard with it until it's back by itself;
  // its one action is Remove…, which opens My setup at it, where removing it is explained first
  if (t?.kind === "unplugged") {
    return [
      {
        key: "now",
        title: "Not plugged in",
        line: `${t.sentence} ${t.next}`.trim(),
        current: true,
        need: null,
      },
      {
        key: "remove",
        title: "Remove…",
        line: `Opens My setup at Receiver ${A}, where removing it says what happens to its stations before anything is done.`,
        need: null,
      },
    ];
  }
  // set aside for another program: said as it is, Use it again, and why the rest waits
  const wait = c.acting
    ? need("busy", "Wavescribe is still setting a receiver aside or taking one back: a moment.")
    : null;
  if (job.aside) {
    const why = need("aside", `${job.aside.sentence} Use it again first.`);
    return [
      {
        key: "now",
        title: "Set aside",
        line: `${job.aside.line} ${job.aside.next}`,
        current: true,
        need: null,
      },
      {
        key: "back",
        title: "Use it again",
        line: "Wavescribe opens it again: its stations come back to it, and a receiver that covered for it goes back where it was.",
        need: wait,
      },
      ...(c.watches
        ? [
            {
              key: "watch" as const,
              title: `Watch a band with ${A}`,
              line: "Opens a band; press Watch this band there to start it.",
              need: why,
            },
          ]
        : []),
      ...(c.look
        ? [
            {
              key: "look" as const,
              title: `Look around with ${A} alone`,
              line: `${A} sweeps the bands chosen to look in by itself, then comes back.`,
              need: why,
            },
          ]
        : []),
      {
        key: "test",
        title: "Test its antenna",
        line: `Opens My setup at ${A}'s details, where Test the antenna shows what it picks up.`,
        need: why,
      },
    ];
  }
  // what it does now, shown as current
  if (t)
    items.push({
      key: "now",
      title: cap(t.word),
      line: `${t.sentence} ${t.next}`.trim(),
      current: true,
      need: null,
    });
  else if (looking)
    items.push({
      key: "now",
      title: "Looking around",
      line: "It sweeps the bands chosen to look in; its stations and its picture come back when the look lets it go.",
      current: true,
      need: null,
    });
  else if (scanning)
    items.push({
      key: "now",
      title: "Scanning",
      line: [
        c.scan?.range,
        c.scan?.share != null && `${c.scan.share}% swept`,
        "its stations wait until it ends",
      ]
        .filter(Boolean)
        .join(" · "),
      current: true,
      need: null,
    });
  else if (!job.movable)
    items.push({
      key: "now",
      title: cap(job.words),
      line: `It stays as it is meanwhile; its stations wait.`,
      current: true,
      need: null,
    });
  else
    items.push({
      key: "now",
      title: "Stay where it is",
      line: stayLine(job),
      current: true,
      need: null,
    });
  // a scan on it stops here (a look around of all stops above the scale, where it started)
  if (scanning)
    items.push({
      key: "stopScan",
      title: "Stop the scan",
      line: "It stops sweeping and goes back to its stations; what it found stays on the scale.",
      need: null,
    });

  if (c.watches) {
    const b = c.band;
    const why = held
      ? `${held} A watch can start once it's back.`
      : !b
        ? nothingToWatch(A, c.here ?? null)
        : null;
    items.push({
      key: "watch",
      title: `Watch a band with ${A}`,
      line: b
        ? `Opens ${b.name}; press Watch this band there to start it.`
        : "Opens a band; press Watch this band there to start it.",
      need: why ? need("watch", why) : null,
    });
  }

  if (c.look) {
    const what = c.look.chosen.length ? andWords(c.look.chosen) : "the bands chosen to look in";
    const why = held
      ? looking
        ? `${A} is looking around already.`
        : held
      : job.writing.length || job.showing.length
        ? `${A} runs ${andWords([...job.writing, ...job.showing])}, and your stations come first. Look around for me uses only receivers that are free.`
        : job.hearing
          ? `You're listening on ${A}. Stop that first, or look around with another receiver.`
          : c.otherScan
            ? `Receiver ${L(c.otherScan)} is scanning: one scan runs at a time. Wait for it, or stop it from its chip.`
            : c.paused
              ? "Listening is paused: nothing is looked at until you resume."
              : !c.look.chosen.length
                ? "Nothing is chosen to look in yet: Look around for me, above the scale, asks where."
                : null;
    items.push({
      key: "look",
      title: `Look around with ${A} alone`,
      line: `${A} sweeps ${what} by itself, then comes back. What it finds shows on the scale.`,
      need: why ? need("look", why) : null,
    });
  }

  items.push({
    key: "test",
    title: "Test its antenna",
    line: `Opens My setup at ${A}'s details, where Test the antenna shows what it picks up.`,
    need: null,
  });
  // last: for using it with another program for a while; it asks first, saying what stops
  if (c.aside) {
    items.push({
      key: "aside",
      title: "Set aside…",
      line: `So another program can use it: Wavescribe lets go of ${A} and doesn't open it until you use it again.`,
      need: wait,
    });
  }
  return items;
}
