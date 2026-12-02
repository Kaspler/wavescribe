// Setting a receiver aside for another program, and using it again, in words: what will stop
// before the person confirms (from what the page sees running on it), the line beside the
// receivers while the server lets go of it (some seconds) and after, with what it stopped, and a
// refusal because of it in the page's own words. Pure, so it can be tested without a page.
import type { AsideStopped, KeptStation, RadioReceiver } from "./data";
import { asideRefusal } from "./ear";
import type { Bar } from "./moved";
import { andWords } from "./rxitems";
import { type Job, rxName } from "./words";

/** What setting `rx` aside would stop there, from what the page sees: a phrase each, in the order
 * the server names them. `hearing`: the ear plays on it; `kept`: the kept stations (one pinned
 * to it waits for it). Empty: nothing runs on it. */
export function asideWillStop(
  rx: Pick<RadioReceiver, "id" | "looking" | "scanning" | "busy_code" | "stations">,
  job: Job,
  kept: readonly Pick<KeptStation, "id" | "name" | "pinned">[],
  hearing: boolean,
): string[] {
  const out: string[] = [];
  if (rx.looking) out.push("its part of the look around, which another receiver takes on");
  if (hearing || job.hearing) out.push("what you hear on it");
  if (rx.busy_code === "watch") out.push("the band watch on it");
  const on = rx.stations.filter((s) => s.running && rx.busy_code !== "watch");
  if (on.length) {
    // one pinned to it waits for it; any other is taken on by a receiver that hears it, or waits
    const isPinned = (s: { id: string }) => kept.find((k) => k.id === s.id)?.pinned === rx.id;
    const pinned = on.filter(isPinned).map((s) => s.name),
      free = on.filter((s) => !isPinned(s)).map((s) => s.name);
    const them = (n: number) => (n === 1 ? ["it", "it waits"] : ["them", "they wait"]);
    const parts = [
      free.length
        ? `another receiver that hears ${free.length === on.length ? them(free.length)[0] : andWords(free)} takes ${them(free.length)[0]} on, or ${them(free.length)[1]}`
        : "",
      pinned.length
        ? `${pinned.length === on.length ? (pinned.length === 1 ? "pinned to it, it waits" : "pinned to it, they wait") : `${andWords(pinned)}, pinned to it, ${pinned.length === 1 ? "waits" : "wait"}`} for it`
        : "",
    ].filter(Boolean);
    out.push(`writing ${andWords(on.map((s) => s.name))} there: ${parts.join("; ")}`);
  }
  if (rx.busy_code === "live") out.push("tuning it by hand");
  if (rx.busy_code === "monitor") out.push("the test of its antenna");
  if (!rx.looking && (rx.scanning || rx.busy_code === "scan")) out.push("the scan");
  if (rx.busy_code === "check") out.push("the check of its setup");
  return out;
}

/** What the person is asked before a receiver is set aside: what that means, and what stops. */
export function asideAsk(id: string, willStop: readonly string[]): { lead: string; text: string } {
  const A = rxName(id);
  return {
    lead: `Set Receiver ${A} aside so another program can use it?`,
    text: `Wavescribe lets go of it and doesn't open it until you use it again, a restart included. ${willStop.length ? `This stops ${andWords(willStop)}.` : "Nothing runs on it now."}`,
  };
}

const STOPPED: Record<AsideStopped, string> = {
  look: "its part of the look around (another receiver took it on)",
  hear: "what you heard on it",
  watch: "the band watch on it",
  station: "writing its stations (each is written by another receiver that hears it, or waits)",
  live: "tuning it by hand",
  monitor: "the test of its antenna",
  scan: "the scan",
  check: "the check of its setup",
};

/** The line beside the receivers while the server lets go of it, or opens it again: working. */
export function asideWorkingBar(id: string, on: boolean): Bar {
  const A = rxName(id);
  return on
    ? {
        tone: "none",
        label: `Setting Receiver ${A} aside`,
        lead: `Setting Receiver ${A} aside…`,
        rest: ["Wavescribe is letting go of it; this can take a few seconds."],
        acts: [],
      }
    : {
        tone: "none",
        label: `Using Receiver ${A} again`,
        lead: `Using Receiver ${A} again…`,
        rest: ["Wavescribe is opening it."],
        acts: [],
      };
}

/** The line after: set aside, with what it stopped there and Use it again; or in use again. */
export function asideBar(id: string, on: boolean, stopped: readonly AsideStopped[]): Bar {
  const A = rxName(id);
  if (!on)
    return {
      tone: "on",
      label: `What using Receiver ${A} again did`,
      lead: `Receiver ${A} is in use again.`,
      rest: [
        "Its stations come back to it, and a receiver that covered for it goes back where it was.",
      ],
      acts: [],
    };
  const said = stopped.map((s) => STOPPED[s]).filter(Boolean);
  return {
    tone: "none",
    label: `What setting Receiver ${A} aside did`,
    lead: `Receiver ${A} is set aside: Wavescribe isn't using it.`,
    rest: [
      said.length ? `It stopped ${andWords(said)}.` : "Nothing was running on it.",
      "Another program can use it now.",
    ],
    acts: [
      {
        act: { kind: "back", rx: id },
        label: "Use it again",
        title: `Wavescribe opens Receiver ${A} again, and its stations come back to it`,
      },
    ],
  };
}

/** A refusal because a receiver is set aside, in the page's words (kept in ear.ts, which loads
 * nothing). */
export { asideRefusal };
