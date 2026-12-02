// Check my setup in words: the server's check (radio/check.py) gives each step a state, a finding
// code and the numbers behind it; the page writes the sentences from them. One question per step,
// a short answer beside it, and for a step that found something, what it means and what to try.
// Pure: no imports at run time, so the node tests read it directly.

export type StepState = "waiting" | "running" | "ok" | "problem" | "skipped";
export type Step = {
  id: string;
  state: StepState;
  finding: string | null;
  numbers: Record<string, unknown>;
};
export type CheckRun = {
  receiver: string;
  state: "running" | "done" | "cancelled" | "error";
  started: number;
  ended: number | null;
  error: string | null;
  steps: Step[];
  paused?: string[];
  restored?: boolean;
};
export type CheckView = {
  check: CheckRun | null;
  before: { pauses: string[]; seconds: number; refusal: { code: string; error: string } | null };
};

/** Where a receiver's check is asked, run and stopped (GET, POST and DELETE under /api/manage):
 * Check it and a folded receiver's last check both ask here. */
export const checkPath = (id: string) => `/radio/receivers/${encodeURIComponent(id)}/check`;

/** The seven steps, from the USB cable to the antenna, as questions. */
export const QUESTIONS: Record<string, string> = {
  usb: "Does the Mac see it?",
  open: "Can Wavescribe open it?",
  tuner: "Does it tune the radio bands?",
  hears: "Does it hear radio stations?",
  overload: "Is a strong signal too loud for it?",
  interference: "Is its own noise on a station?",
  shared: "Is it sharing its antenna?",
};

const nm = (id: string) => (id.length === 1 ? id.toUpperCase() : id);
const num = (n: Record<string, unknown>, k: string) =>
  typeof n[k] === "number" ? (n[k] as number) : null;
const ref = (n: Record<string, unknown>) =>
  n.reference && typeof n.reference === "object" ? (n.reference as Record<string, unknown>) : {};
const list = (n: Record<string, unknown>, k: string) =>
  Array.isArray(n[k]) ? (n[k] as string[]) : [];
const plural = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
export function and(xs: string[]): string {
  return xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}
const receivers = (ids: string[]) => and(ids.map((r) => `Receiver ${nm(r)}`));

/** The short answer beside a step's question. */
export function answer(s: Step): string {
  if (s.state === "waiting") return "";
  if (s.state === "running") return "checking…";
  if (s.state === "problem") return "Problem";
  const n = s.numbers || {};
  switch (s.finding) {
    case "seen":
    case "opened":
    case "unlisted":
      return "Yes";
    case "unknown":
    case "index":
      return "Opening it tells";
    case "known":
      return typeof n.tuner === "string" ? `Yes: ${n.tuner}` : "Yes";
    case "hears":
      return plural(num(n, "stations") ?? 0, "FM station");
    case "not_overloaded":
    case "clean":
      return "No";
    case "gain_already_low":
      return "Not tested";
    case "alone":
      return "No: the only receiver";
    case "own_each":
      return "No, its own";
    case "shared":
      return `With ${receivers(list(n, "sharing"))}`;
    case "unsaid":
      return "Not said";
    case "only_one":
      return "No, its own";
  }
  return s.state === "skipped" ? "not checked" : "Yes";
}

export type Finding = { title: string; tries: string[] };

/** What a step found that a person should know, and what to try, or null when there is nothing
 * to say. A problem always has something; a passed step only when it carries advice. */
export function finding(s: Step, name: string): Finding | null {
  const n = s.numbers || {};
  const r = ref(n);
  const heard = plural(num(n, "stations") ?? 0, "FM station");
  switch (s.finding) {
    case "not_seen": {
      const others = num(n, "usb_seen") ?? 0;
      return others
        ? {
            title: `The Mac doesn't see Receiver ${name} on USB, but sees ${plural(others, "other receiver")}.`,
            tries: [
              "A different receiver may be plugged in: My setup offers it above, under What you have.",
            ],
          }
        : {
            title: `The Mac doesn't see Receiver ${name} on USB.`,
            tries: [
              "Plug it in firmly, straight into the Mac or into a powered hub.",
              "Try another port or another cable.",
            ],
          };
    }
    case "tool_missing":
      return {
        title: "The radio tool Wavescribe uses is missing on this Mac.",
        tries: [
          n.mac_app
            ? "Reinstall Wavescribe: the app carries its own receiver tools. If it happens again, report it."
            : "Install the receiver tools: Not working?, under the receivers, says how. Then check again.",
        ],
      };
    case "held_elsewhere": {
      if (n.serve)
        return {
          title: "Wavescribe's own server has it open.",
          tries: ["Check it from this page, where the server pauses it for the check."],
        };
      if (n.other_wavescribe)
        return {
          title: "Another Wavescribe command has it open.",
          tries: ["Wait for it to end, or stop it, then check again."],
        };
      const who = typeof n.program === "string" ? n.program : "Another program";
      return { title: `${who} has it open.`, tries: [`Close ${who}, then check again.`] };
    }
    case "not_found":
    case "tool_failed":
      return {
        title:
          s.finding === "not_found"
            ? "The radio tool couldn't find it."
            : "The radio tool couldn't open it.",
        tries: [
          "Unplug it, wait a few seconds and plug it in again.",
          "If it keeps failing, restart the Mac.",
        ],
      };
    case "no_fm_band":
      return {
        title:
          "There is no FM band in the band plan for where you are, so it can't be tested by listening.",
        tries: ["Check Where you are, below."],
      };
    case "no_fm":
      return {
        title: "Its tuner doesn't reach FM broadcast, so it can't be tested by listening.",
        tries: [],
      };
    case "gain_too_low":
      return {
        title: `It hears ${heard} at its gain of ${num(n, "gain_db")} dB, but many at ${num(r, "gain_db")} dB.`,
        tries: [
          `Raise its gain to about ${num(r, "gain_db")} dB, under Details → Where it is tuned.`,
        ],
      };
    case "gain_too_high":
      return {
        title: `A strong signal nearby is too loud for it at its own gain: it hears ${heard}, but many at ${num(r, "gain_db")} dB.`,
        tries: [
          `Lower its gain to about ${num(r, "gain_db")} dB, under Details → Where it is tuned.`,
        ],
      };
    case "cable_or_splitter":
      return {
        title: `It hears ${heard}, though ${receivers(list(n, "same_antenna_heard"))} hears through the same antenna.`,
        tries: [
          "Check the cable from the splitter to this receiver, and its plugs.",
          "Swap the splitter's outputs to find a bad one.",
        ],
      };
    case "not_connected":
      return {
        title: "Only its own noise reaches it.",
        tries: [
          "Connect an antenna, or check it is screwed on firmly.",
          "Check the cable and any adapters aren't broken: try another if you have one.",
        ],
      };
    case "drowned_by_noise":
      return {
        title: `Noise ${num(r, "above_own_db")} dB over its own drowns the stations.`,
        tries: [
          "Move the antenna away from computers, chargers, screens and USB hubs.",
          "At a window or outdoors, if you can.",
        ],
      };
    case "wrong_antenna":
      return {
        title: "Its antenna isn't made for FM, the band this check listens to.",
        tries: [
          "Try an antenna made for FM: a telescopic rod pulled out to about 75 cm, or an FM dipole. Other bands may still be fine on this one.",
        ],
      };
    case "indoors":
      return {
        title: `It hears only ${heard}, with its antenna indoors.`,
        tries: ["Move the antenna to a window or outdoors; higher helps."],
      };
    case "weak_antenna":
      return {
        title: `It hears only ${heard}: an antenna seems connected, but it picks up little.`,
        tries: [
          "Put it higher, at a window or outdoors.",
          "Pull a telescopic one fully out.",
          "Check its cable.",
        ],
      };
    case "overloaded": {
      const g = num(n, "suggest_gain_db");
      return {
        title: "A very strong signal nearby is too loud for it.",
        tries: [
          g != null
            ? `Lower its gain to about ${g} dB, under Details → Where it is tuned.`
            : "Lower its gain, under Details → Where it is tuned.",
          "Move the antenna away from the nearby transmitter.",
          "If the strong signal is outside the bands you listen to, a filter that blocks its band helps.",
        ],
      };
    }
    case "spur_on_station":
      return {
        title: `Its own interference sits on ${and(list(n, "stations"))}.`,
        tries: [
          "Move those stations to another receiver.",
          "A short USB extension that keeps the receiver away from the Mac can help.",
        ],
      };
    case "others_deaf_on_shared":
      return {
        title: `The antenna works here, but ${receivers(list(n, "others_deaf"))} on the same antenna heard nothing in their checks.`,
        tries: ["Check the cables from the splitter to them, and the splitter's outputs."],
      };
    case "unsaid":
      return {
        title: "Wavescribe doesn't know which antenna feeds it.",
        tries: ["Choose its antenna above, so checks can compare receivers on one antenna."],
      };
    case "only_one":
      return {
        title: `Only Receiver ${name} has an antenna: ${receivers(list(n, "others_without_antenna"))} hear only very strong signals.`,
        tries: [
          `Connect an antenna to each, or share this one through a splitter (each share loses about ${num(n, "split_loss_db")} dB).`,
        ],
      };
  }
  return null;
}

/** The numbers behind the check, said once under Details: for anyone who wants them. */
export function details(run: CheckRun): string {
  const out: string[] = [];
  for (const s of run.steps) {
    const n = s.numbers || {};
    const r = ref(n);
    if (s.id === "tuner" && typeof n.tuner === "string") out.push(`Tuner ${n.tuner}.`);
    if (s.id === "hears" && num(n, "stations") != null) {
      out.push(
        `FM stations heard at its gain of ${num(n, "gain_db")} dB: ${num(n, "stations")}${num(n, "strongest_snr_db") != null ? `, the strongest ${num(n, "strongest_snr_db")} dB over the noise` : ""}.`,
      );
      const above = num(r, "above_own_db");
      const vs =
        above == null
          ? ""
          : above > 0.5
            ? `, ${above} dB over the floor this kind of receiver shows with nothing connected (${num(r, "own_db")} dB)`
            : `, about the floor this kind of receiver shows with nothing connected (${num(r, "own_db")} dB)`;
      if (num(r, "floor_db") != null)
        out.push(`Its noise floor at ${num(r, "gain_db")} dB gain: ${num(r, "floor_db")} dB${vs}.`);
    }
    if (s.id === "overload" && s.finding === "not_overloaded")
      out.push(
        `With ${(num(n, "gain_db") ?? 0) - (num(n, "lower_gain_db") ?? 0)} dB less gain: no sign of overload.`,
      );
    if (s.id === "overload" && s.finding === "overloaded")
      out.push(
        `At ${num(n, "gain_db")} dB gain: ${num(n, "stations_at_gain") ?? "?"} stations; at ${num(n, "lower_gain_db")} dB: ${num(n, "stations_at_lower") ?? "?"}${num(n, "snr_gain_db") != null ? `, ${num(n, "snr_gain_db")} dB clearer` : ""}. Less gain never makes stations clearer in a receiver that isn't overloaded.`,
      );
    if (s.id === "interference" && s.finding === "clean" && n.spurs_learnt == null)
      out.push(
        "Its own signals were never learnt: learning them with the antenna off keeps them from being taken for stations (Details → Its own signals).",
      );
    if (s.id === "shared" && s.finding === "shared")
      out.push(
        `Through the splitter each receiver gets about ${num(n, "split_loss_db")} dB less signal: fine for strong stations; weak ones need an antenna of their own.`,
      );
  }
  const skipped = run.steps.filter((s) => s.state === "skipped" && !s.finding).length;
  if (skipped && run.steps.some((s) => s.state === "problem"))
    out.push(
      skipped === 1
        ? "The last step wasn't checked."
        : `The ${skipped} steps after it weren't checked.`,
    );
  return out.join(" ");
}

/** "Checked just now", "Checked at 14:05", "Checked on 3 December". */
export function when(ended: number | null, now = Date.now() / 1000): string {
  if (ended == null) return "";
  if (now - ended < 90) return "Checked just now.";
  const d = new Date(ended * 1000),
    today = new Date(now * 1000);
  const same = d.toDateString() === today.toDateString();
  return same
    ? `Checked at ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.`
    : `Checked on ${d.toLocaleDateString([], { day: "numeric", month: "long" })}.`;
}

/** The line before a check: how long, and what stops meanwhile. */
export function beforeWords(
  b: CheckView["before"],
  stationName: (id: string) => string = (x) => x,
): string {
  const long = `about ${b.seconds} seconds`;
  return b.pauses.length
    ? `A short check that it hears, from its USB cable to its antenna: ${long}. ${and(b.pauses.map(stationName))} ${b.pauses.length === 1 ? "stops" : "stop"} meanwhile and start${b.pauses.length === 1 ? "s" : ""} again after.`
    : `A short check that it hears, from its USB cable to its antenna: ${long}. Nothing is playing on it, so nothing stops.`;
}

/** The outcome in one line when nothing is wrong. */
export function cleanWords(run: CheckRun, name: string): string | null {
  if (run.state !== "done" || run.steps.some((s) => s.state === "problem")) return null;
  const h = run.steps.find((s) => s.id === "hears");
  const k = h && typeof h.numbers?.stations === "number" ? (h.numbers.stations as number) : null;
  return k != null
    ? `Receiver ${name} hears ${plural(k, "FM station")}, and nothing is wrong.`
    : `Nothing is wrong with Receiver ${name}.`;
}

export const checking = (v: CheckView | null) => v?.check?.state === "running";
