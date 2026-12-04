// Point at a place, hear it: the loan's words read from the server (loan.ts), what a click does by
// the rules (hearAsk.ts: plays, asks the one panel once, or says why in the bar), the pointer's
// label (pointWords.ts), and the lane's and scale's pointer and hit rules as written. No page, no
// sound.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  heldOf,
  leavesWords,
  leftWords,
  LOAN,
  loanAsk,
  loanLine,
  loanOf,
  lookingOf,
  lookingWords,
  takeChoiceOf,
  wouldStopOf,
} from "../src/radio/loan.ts";
import {
  clickSays,
  closeHearPanel,
  hearByRules,
  hearPanel,
  refusedWords,
} from "../src/radio/hearAsk.ts";
import { earRefusalOf, PAUSED_WORDS } from "../src/radio/ear.ts";
import { markState, pointTip, weakWords } from "../src/radio/pointWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const refused = (status, code, message, data = {}) =>
  Object.assign(new Error(message), {
    status,
    code,
    message,
    data: { error: message, code, ...data },
  });

test("the loan as the server says it: the view's loan, would_stop, looking, held, and the setting", () => {
  assert.deepEqual(
    loanOf({
      mhz: 145.5,
      loan: { receiver: "a", was_mhz: 98, center_mhz: 145.4, paused: ["Valley", "Hill"] },
    }),
    { receiver: "a", was_mhz: 98, center_mhz: 145.4, paused: ["Valley", "Hill"] },
  );
  assert.equal(loanOf({ mhz: 145.5, loan: null }), null);
  const ws = {
    receiver: "a",
    center_mhz: 145.4,
    stations: ["Valley", "Hill", "River"],
    watches: ["Marine"],
    alerts: true,
  };
  assert.deepEqual(
    wouldStopOf("would_stop", { error: "Receiver A leaves FM while you listen here.", ...ws }),
    {
      receiver: "a",
      words: "Receiver A leaves FM while you listen here.",
      center_mhz: 145.4,
      stations: ["Valley", "Hill", "River"],
      watches: ["Marine"],
      alerts: true,
    },
  );
  // carried by the kind's question, so the two are one panel
  assert.equal(wouldStopOf("acknowledge", { would_stop: ws }).receiver, "a");
  assert.equal(wouldStopOf("acknowledge", {}), null);
  assert.deepEqual(
    lookingOf("looking", { receiver: "c", left_s: 41 }, "Receiver C is looking around."),
    { receiver: "c", left_s: 41, words: "Receiver C is looking around." },
  );
  assert.equal(lookingOf("looking", { receiver: "c", left_s: null }, "x").left_s, null);
  assert.deepEqual(heldOf("held", { receiver: "b", holder: "live" }), {
    receiver: "b",
    holder: "live",
  });
  assert.equal(takeChoiceOf({ take: "always" }), "always");
  assert.equal(takeChoiceOf({}), "ask");
  assert.deepEqual(loanAsk({ take: true, stopLook: false }), { [LOAN.take]: true });
  assert.deepEqual(loanAsk({}), {});
});

test("a refusal read for the ear carries only the loan parts it has, by code, never by status", () => {
  const ws = earRefusalOf(
    145.5,
    refused(400, "would_stop", "Receiver A leaves FM while you listen here.", {
      receiver: "a",
      stations: ["Valley"],
      watches: [],
      alerts: false,
    }),
  );
  assert.equal(ws.wouldStop.receiver, "a");
  assert.equal("looking" in ws, false);
  const lk = earRefusalOf(
    145.5,
    refused(400, "looking", "Receiver C is looking around.", { receiver: "c", left_s: 12 }),
  );
  assert.equal(lk.looking.left_s, 12);
  const held = earRefusalOf(
    145.5,
    refused(409, "held", "Busy.", { receiver: "b", holder: "check" }),
  );
  assert.equal(
    refusedWords(held, "145.500"),
    "145.500 MHz: Receiver B is checking its setup just now.",
  );
  assert.equal(
    refusedWords(
      earRefusalOf(1, refused(409, "held", "Busy.", { receiver: "b", holder: "app" })),
      "1.000",
    ),
    "1.000 MHz: Receiver B is used by another program just now.",
  );
});

test("the loan's words: the bar's line, what a receiver leaves, how long a look has left", () => {
  assert.equal(
    loanLine({
      receiver: "a",
      was_mhz: 98,
      center_mhz: 145.4,
      paused: ["Valley", "Hill", "River"],
    }),
    "Receiver A is here for now · 3 stations paused",
  );
  assert.equal(
    loanLine({ receiver: "b", was_mhz: null, center_mhz: null, paused: [] }),
    "Receiver B is here for now",
  );
  assert.equal(
    leavesWords({
      receiver: "a",
      words: "",
      center_mhz: null,
      stations: ["V", "H", "R"],
      watches: [],
      alerts: true,
    }),
    "Receiver A leaves where it is while you listen here. Its 3 stations aren't heard or written down meanwhile, and alerts on them can't fire. It goes back when you stop.",
  );
  assert.equal(
    leavesWords({
      receiver: "a",
      words: "",
      center_mhz: null,
      stations: ["V"],
      watches: [],
      alerts: false,
    }),
    "Receiver A leaves where it is while you listen here. Its station isn't heard or written down meanwhile. It goes back when you stop.",
  );
  assert.equal(leftWords(41), "about 40 s");
  assert.equal(leftWords(200), "about 3 min");
  assert.equal(leftWords(null), null);
  assert.equal(
    lookingWords("c", "looking around", 41),
    "Receiver C is looking around, about 40 s left.",
  );
  assert.equal(lookingWords("c", "scanning", null), "Receiver C is scanning.");
});

/** The flow with stand-ins: what the ear is asked, what the bar says, what is remembered. */
function deps(answers) {
  const asked = [],
    said = [],
    kept = [];
  return {
    asked,
    said,
    kept,
    d: {
      hear: async (req) => {
        asked.push(req);
        const a = answers.shift();
        return a ? earRefusalOf(req.mhz, a) : null;
      },
      say: (t) => said.push(t),
      remember: (t) => kept.push(t),
    },
  };
}
const REQ = {
  mhz: 145.5,
  mode: "nfm",
  acknowledge: false,
  label: "145.500 MHz",
  f: "145.500",
  name: null,
  kind: "amateur",
};
const settle = () => new Promise((r) => setTimeout(r, 0));

test("a click plays at once where nothing is asked, and says nothing", async () => {
  const s = deps([null]);
  assert.equal(await hearByRules(s.d, REQ), true);
  assert.equal(s.asked.length, 1);
  assert.deepEqual(s.said, []);
  assert.equal(hearPanel(), null);
});

test("the kind asks first: one panel, never ticked; its yes hears with acknowledge", async () => {
  const s = deps([
    refused(400, "acknowledge", "x", { says: "I may listen to amateur radio where I am." }),
    null,
  ]);
  assert.equal(await hearByRules(s.d, REQ, { warning: "Check the law." }), false);
  const p = hearPanel();
  assert.equal(p.tick.says, "I may listen to amateur radio where I am.");
  assert.equal(p.wouldStop, null);
  p.go({ acknowledge: true, take: false, always: false, stopLook: false, whenDone: false });
  await settle();
  assert.equal(hearPanel(), null);
  assert.equal(s.asked[1].acknowledge, true);
  assert.equal(s.asked[1].take, false);
});

test("taking a receiver that stops something: asked once in the same panel; always is remembered", async () => {
  const s = deps([
    refused(400, "would_stop", "Receiver A leaves FM while you listen here.", {
      receiver: "a",
      stations: ["Valley"],
      watches: [],
      alerts: true,
    }),
    null,
  ]);
  await hearByRules(s.d, REQ);
  const p = hearPanel();
  assert.equal(p.wouldStop.receiver, "a");
  assert.equal(p.tick, null);
  p.go({ acknowledge: false, take: true, always: true, stopLook: false, whenDone: false });
  await settle();
  assert.deepEqual(s.kept, ["always"]);
  assert.equal(s.asked[1].take, true);
});

test("both due: the kind's question and what the receiver leaves are one panel", async () => {
  const s = deps([
    refused(400, "acknowledge", "x", {
      says: "I may listen.",
      would_stop: { receiver: "a", stations: ["V"], watches: [], alerts: false },
    }),
    null,
  ]);
  await hearByRules(s.d, REQ);
  const p = hearPanel();
  assert.ok(p.tick && p.wouldStop);
  closeHearPanel();
});

test("a look holding the one receiver: the choices, with the time left", async () => {
  const s = deps([
    refused(400, "looking", "Receiver C is looking around.", { receiver: "c", left_s: 30 }),
    null,
  ]);
  await hearByRules(s.d, REQ);
  const p = hearPanel();
  assert.equal(p.looking.receiver, "c");
  p.go({ acknowledge: false, take: false, always: false, stopLook: true, whenDone: false });
  await settle();
  assert.equal(s.asked[1].stopLook, true);
});

test("anything else is said in the bar: no click is silent", async () => {
  const s = deps([
    refused(400, "no_receiver", "No receiver can hear 145.5 MHz: none of them tunes there.", {
      nearest: null,
    }),
  ]);
  assert.equal(await hearByRules(s.d, REQ), false);
  assert.deepEqual(s.said, ["No receiver can hear 145.5 MHz: none of them tunes there."]);
  assert.equal(hearPanel(), null);
  assert.equal(clickSays({ missing: false, paused: true, fact: null, f: "1" }), PAUSED_WORDS);
  assert.equal(
    clickSays({
      missing: false,
      paused: false,
      fact: "Wavescribe doesn't decode digital radio.",
      f: "446.100",
    }),
    "446.100 MHz: Wavescribe doesn't decode digital radio.",
  );
  assert.equal(clickSays({ missing: false, paused: false, fact: null, f: "1" }), null);
});

const LOOK = {
  shape: "here",
  isNew: false,
  seenOnly: false,
  after: "",
  words: "On the air now",
  dot: "fill",
  fade: 1,
  dismiss: false,
  keep: true,
};

test("the pointer's label: the frequency on the picture; over a mark, what it is and what a click does", () => {
  assert.equal(pointTip({ f: "145.500", name: null }), "145.500 MHz");
  assert.equal(
    pointTip({ f: "98.3", name: "Valley FM", look: LOOK }),
    "Valley FM, 98.3 MHz · on the air now · click to hear",
  );
  assert.equal(
    pointTip({ f: "145.200", name: "145.200", look: { ...LOOK, shape: "ghost", dot: "faint" } }),
    "145.200 MHz · seen here before · click to hear",
  );
  assert.equal(
    pointTip({
      f: "145.200",
      name: "145.200",
      look: { ...LOOK, shape: "quiet", after: " · quiet now, last active 14:02" },
    }),
    "145.200 MHz · quiet now, last active 14:02 · click to hear",
  );
  // a kind heard as noise (its hear cell has a note) says so where the click would say "hear"
  assert.equal(
    pointTip({ f: "446.100", name: "446.100", look: LOOK, noise: "digital radio" }),
    "446.100 MHz · on the air now · digital radio: only noise",
  );
  assert.equal(
    pointTip({ f: "446.100", noise: "digital radio" }),
    "446.100 MHz · digital radio: only noise",
  );
  assert.equal(
    pointTip({ f: "98.3", name: "Valley FM", kept: true }),
    "Valley FM, 98.3 MHz · your station · click to hear",
  );
  assert.equal(
    pointTip({ f: "145.5", name: null, off: "Receiver B · not plugged in" }),
    "145.5 MHz · Receiver B · not plugged in",
  );
  assert.equal(
    pointTip({ f: "433.920", name: null, weak: weakWords("unlikely", "Rabbit ears, 52 cm each") }),
    "433.920 MHz · weak with rabbit ears, 52 cm each",
  );
  assert.equal(weakWords("possible", "Window whip"), "may be weak with window whip");
  assert.equal(weakWords("likely", "Window whip"), null);
  assert.equal(markState({ ...LOOK, isNew: true }), "new · on the air now");
});

test("the lane as written: the arrow by default, the hand on a mark, the drag cursor only while dragging; every click hears", () => {
  const css = src("radio/radio.css"),
    lane = src("radio/Lane.tsx"),
    map = src("radio/Map.tsx");
  assert.doesNotMatch(css, /ns-resize/);
  assert.match(css, /\.rd-lane\.on-mark \.rd-wf[^{]*\{\s+cursor: pointer;\s+\}/);
  assert.match(css, /\.rd-lane\.dragging \.rd-wf[^{]*\{\s+cursor: grabbing;\s+\}/);
  // the notes let a click through to the picture
  assert.match(css, /\.rd-notes \{[^}]*pointer-events: none;/);
  // a click always goes to hearing; there is no silent fallback to selecting
  assert.doesNotMatch(lane, /onPickLane|onPickName|canHear/);
  assert.match(lane, /p\.onHear\(p\.id, mhz, n\);/);
  // what you hear is marked even over a lane's quiet card
  assert.doesNotMatch(lane, /!q && p\.ear/);
  // the wheel over a lane scrolls the scale, never moves a receiver
  assert.doesNotMatch(lane, /addEventListener\("wheel"/);
  assert.doesNotMatch(map, /onLaneWheel|onLaneDrag/);
  // a dot on the scale hears its mark, and is hit from 24 px around it
  assert.match(map, /onClick=\{\(\) => \(p\.onHearMark \? p\.onHearMark\(m\.id\)/);
  assert.match(css, /\.rd-mk \{[^}]*width: 10px;\s+height: 10px;/);
  assert.match(css, /\.rd-mk::after \{\s+content: "";\s+position: absolute;\s+inset: -7px;\s+\}/);
});

test("the step is chosen in one place: the band's own until picked, then the one picked there", async () => {
  const { chooseStep, stepNow, stepped } = await import("../src/radio/steps.ts");
  const fm = {
    id: "fm",
    start_mhz: 87.5,
    stop_mhz: 108,
    mode: "wfm",
    step_khz: 100,
    channel_khz: null,
    channels_mhz: null,
  };
  assert.equal(stepNow(fm, "wfm"), 100);
  assert.equal(stepped(98.3, 1, fm, "wfm", [24, 1766]), 98.4);
  chooseStep(fm, "wfm", 50);
  assert.equal(stepNow(fm, "wfm"), 50);
  assert.equal(stepped(98.3, 10, fm, "wfm", [24, 1766]), 98.8);
  // another band keeps its own
  assert.equal(stepNow({ ...fm, id: "other" }, "wfm"), 100);
});

test("the bar is the tuner: the frequency typed over, the step chosen there, ↑ ↓ and Shift for ten, Escape or ⌘. stop; the fold has no step", () => {
  const np = src("components/NowPlaying.tsx"),
    fold = src("radio/HearDetails.tsx");
  assert.match(np, /<input\s+className="np-fin"\s+value=\{draft \?\? fmtMhz\(e\.mhz, e\.mode\)\}/);
  assert.match(
    np,
    /if \(x\.key === "Enter"\) \{\s+x\.preventDefault\(\);\s+hearTyped\(x\.currentTarget\.value\);/,
  );
  assert.match(np, /<Select\s+className="np-step"\s+aria-label="Step"/);
  assert.match(np, /\(k\.metaKey && k\.key === "\."\)/);
  assert.doesNotMatch(fold, /<label htmlFor=\{`\$\{id\}-step`\}>Step<\/label>/);
  // the one panel is in the bar, on every page
  assert.match(np, /<HearAskDialog \/>/);
});

test("marks take the keys in order: a lane's names and the scale's dots, top to bottom; Enter hears", () => {
  const lane = src("radio/Lane.tsx"),
    map = src("radio/Map.tsx");
  assert.match(lane, /\[\.\.\.shown\]\s*\.sort\(\(a, b\) => a\.y - b\.y\)\s*\.map/);
  assert.match(lane, /role="button"\s+tabIndex=\{0\}\s+aria-label=\{tip\}/);
  assert.match(
    lane,
    /if \(e\.key === "Enter" \|\| e\.key === " "\) \{\s+e\.preventDefault\(\);\s+p\.onHear\(p\.id, n\.mhz, n\);\s+\}/,
  );
  // the names are no longer inside the layer hidden from screen readers
  assert.match(lane, /<div\s+className="rd-ov rd-nm"\s+role="group"/);
  assert.match(map, /\[\.\.\.dots\]\s*\.sort\(\(a, b\) => a\.y - b\.y\)\s*\.map/);
  assert.match(map, /role="button"\s+tabIndex=\{0\}\s+aria-label=\{tip\}/);
});

test("Settings' line for borrowing a receiver reads and sets the one remembered answer; a kind's tick is not it", () => {
  const set = src("radio/EarTakeSetting.tsx");
  assert.match(set, /void loanCalls\.take\(\)\.then/);
  assert.match(set, /loanCalls\.remember\(t\)\.catch/);
  assert.match(
    set,
    /\{ value: "ask", label: "Ask each time" \},\s*\{ value: "always", label: "Always" \}/,
  );
  assert.doesNotMatch(set, /acknowledge/);
});

test("Escape stops what plays before it goes back; a lent receiver is drawn where it is for now", () => {
  const app = src("App.tsx"),
    np = src("components/NowPlaying.tsx"),
    screen = src("radio/Screen.tsx");
  // the page's back waits until every listener had the key, and leaves one the bar took
  assert.match(
    app,
    /setTimeout\(\(\) => \{\s*if \(e\.defaultPrevented\) return;\s*if \(railShown\(\) && !V\.wide\) return toggleRail\(false\);/,
  );
  assert.match(np, /const stepping = can\.current\.step,\s+stoppable = can\.current\.stop;/);
  assert.match(
    screen,
    /const lc = rx\.loan\?\.center_mhz \?\? \(lent\?\.receiver === rx\.id \? lent\.center_mhz : null\);\s*centres\[rx\.id\] = moves\[rx\.id\]\?\.c \?\? walks\[rx\.id\]\?\.center_mhz \?\? lc \?\? nowCentre\(rx\);/,
  );
});

test("inside a window where it isn't heard, the label says so as a state; the scale says where no receiver reaches", async () => {
  const { marginAt, pointTip } = await import("../src/radio/pointWords.ts");
  assert.equal(marginAt([445.0, 447.4], 446.2, false), "centre");
  assert.equal(marginAt([445.0, 447.4], 445.02, false), "edge");
  assert.equal(marginAt([445.0, 447.4], 446.5, true), null);
  assert.equal(
    pointTip({ f: "446.200", name: null, margin: "centre" }),
    "446.200 MHz · at the window's centre",
  );
  assert.equal(
    pointTip({ f: "445.025", name: "445.025", found: true, margin: "edge" }),
    "445.025 MHz · found by a look · at the window's edge · click to hear",
  );
  const screen = src("radio/Screen.tsx"),
    map = src("radio/Map.tsx");
  assert.match(
    screen,
    /const margin = span \? marginAt\(span, at, hears\(span, at, mode, b\?\.channel_khz\)\) : null;/,
  );
  assert.match(
    map,
    /!p\.receivers\.some\(\(rx\) => rx\.tunes_mhz\.some\(\(\[a, z\]\) => f >= a && f <= z\)\)\s+\? " · no receiver reaches it"\s+: ""/,
  );
});

test("looking is a loan: a move by the handle is a look, refused once with what it would stop, sent back or kept from its lane", async () => {
  const L = await import("../src/radio/loan.ts");
  // the view's receivers[].loan, for a look or for what you hear; anything else is none
  assert.deepEqual(
    L.rxLoanOf({
      for: "look",
      was_mhz: 92,
      center_mhz: 101.5,
      paused: ["Valley FM", "Harbour Talk", 3],
    }),
    { for: "look", was_mhz: 92, center_mhz: 101.5, paused: ["Valley FM", "Harbour Talk"] },
  );
  assert.equal(L.rxLoanOf({ for: "walk" }), null);
  assert.equal(L.rxLoanOf(null), null);
  // a move's own fields: always a look, taken only when told
  assert.deepEqual(L.lookAsk(false), { look: true });
  assert.deepEqual(L.lookAsk(true), { look: true, take: true });
  // the panel's words for a look, and the lane's line
  const ws = {
    receiver: "a",
    words: "",
    center_mhz: 101.5,
    stations: ["Valley FM", "Harbour Talk", "Hill Country"],
    watches: [],
    alerts: true,
  };
  assert.equal(
    L.leavesWords(ws, "look"),
    "Receiver A leaves where it is while you look here. Its 3 stations aren't heard or written down meanwhile, and alerts on them can't fire. It goes back when you send it back.",
  );
  assert.equal(
    L.lookLine({ paused: ["Valley FM", "Harbour Talk", "Hill Country"] }),
    "Looking here for now · 3 stations paused",
  );
  assert.equal(L.lookLine({ paused: [] }), "Looking here for now");
  // Send it back and Keep it here, by the receiver's own loan
  const calls = [];
  const call = async (m, path, body) => {
    calls.push([m, path, body]);
    return m === "POST"
      ? { moved: true, stopped: [], words: "Receiver A stays here." }
      : { receiver: "a", loan: null };
  };
  assert.equal(await L.endLook(call, "a", true), "");
  assert.equal(await L.endLook(call, "a", false), "Receiver A stays here.");
  // a look around holding the receiver: the same panel, ending it only when told
  assert.deepEqual(L.lookAsk(false, true), { look: true, stop_look: true });
  assert.deepEqual(calls, [
    ["DELETE", "/receivers/a/loan", undefined],
    ["POST", "/receivers/a/loan/keep", {}],
  ]);
  // the page: every move by the handle asks for a look; would_stop opens the one panel, no tick
  const data = src("radio/data.ts"),
    screen = src("radio/Screen.tsx"),
    dlg = src("radio/HearAskDialog.tsx");
  assert.match(
    data,
    /\{\s+center_mhz: mhz,\s+force,\s+\.\.\.\(look \? lookAsk\(look\.take, look\.stopLook\) : \{\}\),?\s+\}/,
  );
  assert.match(
    screen,
    /return go\(id, c, \(\) => moveReceiver\(id, c, force, \{ take: false \}\)\);/,
  );
  assert.match(
    screen,
    /f: fmtMhz\(c, bandAt\(bands, c\)\?\.mode\),\s+name: null,\s+tick: null,\s+wouldStop: ws,\s+looking: lk \? \{ \.\.\.lk, what: "looking around" \} : null,\s+verb: "look",/,
  );
  assert.match(
    screen,
    /const again = \(\) =>\s+go\(id, c, \(\) =>\s+moveReceiver\(id, c, false, \{ take: !!ws \|\| o\.take, stopLook: o\.stopLook \}\),?\s*\);/,
  );
  assert.match(dlg, /\{p\.verb === "look" \? "Look here" : "Listen here"\}/);
  // a look's lane says it, so no moved line beside the receivers does
  assert.match(screen, /if \(!r\.look \|\| r\.failed\.length\)\s+showBar\(movedBar\(r, opts\)/);
  const { moveResultOf } = await import("../src/radio/moved.ts");
  assert.equal(
    moveResultOf(
      { receiver: { id: "a", center_mhz: 101.5, moved: true, loan: { for: "look" } } },
      "a",
    ).look,
    true,
  );
  assert.equal(
    moveResultOf({ receiver: { id: "a", center_mhz: 101.5, moved: true } }, "a").look,
    false,
  );
  const lane = src("radio/Lane.tsx");
  assert.match(
    lane,
    /data-act="look-keep"\s+onClick=\{p\.lent\.onKeep\}\s*>\s*Keep it here\s*<\/button>/,
  );
  assert.match(
    lane,
    /data-act="look-back"\s+onClick=\{p\.lent\.onBack\}\s*>\s*Send it back\s*<\/button>/,
  );
  // with a receiver chosen, a click on the scale sends it there to look
  assert.match(
    src("radio/Map.tsx"),
    /if \(rx\)\s+return p\.onTravel\(\s*rx\.id,\s+travelTo\(p\.centres\[rx\.id\] \?\? rx\.center_mhz, f, widthOf\(rx\.span_mhz\), rx\.tunes_mhz\),\s+"now",?\s*\);/,
  );
  // a receiver held because it is lent is said so
  assert.equal(
    refusedWords(
      { code: "held", message: "", status: 409, data: { receiver: "a", holder: "look" } },
      "101.500",
    ),
    "101.500 MHz: Receiver A is lent for a look just now.",
  );
});
