// What the Radio screen says: Keep's rules for each kind of radio, what is kept and for how long,
// the counts on the band names, what a receiver is doing and where a kept station stands.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  atList,
  buttons,
  earWith,
  elements,
  heardAt,
  inside,
  POLICIES,
  selected,
  SW,
  text,
} from "./radioDrawn.mjs";
import {
  bandCounts,
  bottomNote,
  fmtMhz,
  fmtRange,
  foundWord,
  heardName,
  jobOf,
  keepRule,
  keepText,
  keepVia,
  keepWith,
  keptFor,
  keptState,
  policiesOf,
  rxColours,
  rxName,
  shownLive,
  stoppedWords,
  topNote,
} from "../src/radio/words.ts";

import { K, confirmationsWith } from "./kindTable.mjs";

const AIR = K.says.utility.listen,
  WALKIE = K.says.private.listen;
const DIGITAL = K.defaults.digital.fact;
// the policies as the radio view gives them, the server's table folded in: by default, and once
// listening to walkie-talkies is confirmed
const P = policiesOf(K.policies, confirmationsWith());
const P_LISTEN = policiesOf(K.policies, confirmationsWith(["private"]));
const KEEPS = { recording: true, audio_days: 7, text_days: 365 };

test("Add as a station is offered where the server's table says so now, else behind its tick, in the server's words, with the kind's warning", () => {
  assert.deepEqual(keepRule("broadcast", P), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
  });
  assert.deepEqual(keepRule("amateur", P), { offer: true, tick: null, warning: null, fact: null });
  assert.deepEqual(keepRule("utility", P), {
    offer: true,
    tick: AIR,
    warning: K.kind_names.utility.warning,
    fact: null,
  });
  // walkie-talkies too: behind their own tick, never pre-ticked, with the plain warning
  assert.deepEqual(keepRule("private", P), {
    offer: true,
    tick: WALKIE,
    warning: K.kind_names.private.warning,
    fact: null,
  });
});

test("digital radio has the server's fact in place of Add; what no band plan lists isn't offered", () => {
  assert.deepEqual(keepRule("digital", P), {
    offer: false,
    tick: null,
    warning: null,
    fact: DIGITAL,
  });
  for (const cls of [null, undefined, "", "unknown"])
    assert.deepEqual(
      keepRule(cls, P),
      { offer: false, tick: null, warning: null, fact: null },
      String(cls),
    );
});

test("the tick follows the confirmation for a kind: once confirmed, never asked again", () => {
  assert.deepEqual(keepRule("private", P_LISTEN), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
  });
  assert.deepEqual(keepRule("utility", policiesOf(K.policies, confirmationsWith(["utility"]))), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
  });
});

test("each kind's sentence from the radio view's confirmations, only while listening to it isn't confirmed", () => {
  const raw = {
    broadcast: { needs_ack: false, text_days: null, audio: true },
    utility: { needs_ack: true, text_days: 3, audio: false },
    private: { needs_ack: true, text_days: 0, audio: false },
    digital: { needs_ack: false, text_days: 0, audio: false },
  };
  const confirmations = {
    kinds: {
      utility: {
        name: "aircraft and ship radio",
        acts: { listen: null, keep_more: null, send_out: null },
        says: { listen: AIR, keep_more: "keep", send_out: "send" },
      },
      private: {
        name: "walkie-talkies",
        acts: { listen: { at: 1, by: "page" }, keep_more: null, send_out: null },
        says: { listen: "I may listen to walkie-talkies.", keep_more: "k", send_out: "s" },
      },
      digital: {
        name: "digital radio",
        acts: { keep_more: null, send_out: null },
        says: { keep_more: "k", send_out: "s" },
      },
    },
    waiting: [],
  };
  const p = policiesOf(raw, confirmations);
  assert.equal(p.utility.asks, AIR);
  assert.equal(p.private.asks, null, "confirmed: it asks nothing again");
  assert.equal(p.digital.asks, null, "tuning digital radio asks nothing");
  assert.equal(p.broadcast.asks, null);
  assert.equal(p.utility.text_days, 3, "what is kept stays as it was");
  // the table and the warnings ride along where the view carries them
  const q = policiesOf(K.policies, confirmationsWith(["private"]));
  assert.deepEqual(q.private.offers.hear, {
    now: true,
    after: "listen",
    fact: null,
    setting: null,
    note: null,
  });
  assert.equal(q.private.warning, K.kind_names.private.warning);
  assert.equal(q.digital.fact, DIGITAL);
  assert.equal(p.private.offers, undefined, "no table, no offers: the server asks");
  // without the confirmations (an answer it can't read), nothing is asked by the page: the server asks
  assert.equal(policiesOf(raw, undefined).utility.asks, null);
  assert.deepEqual(policiesOf(null, confirmations), {});
});

test("what taking back listening stopped, in words; what was found or heard stays", () => {
  const name = "aircraft and ship radio";
  assert.equal(
    stoppedWords(name, { stations: ["air1", "air2"], ear: true, tuned: ["b"] }),
    "Taken back: listening to aircraft and ship radio asks you again. Stopped: Hear it and listening by hand on B. Its 2 stations are switched off until you confirm again. What was found or heard stays.",
  );
  assert.equal(
    stoppedWords(name, { stations: ["air1"], ear: false, tuned: [] }),
    "Taken back: listening to aircraft and ship radio asks you again. Its station is switched off until you confirm again. What was found or heard stays.",
  );
  assert.equal(
    stoppedWords(name, {}),
    "Taken back: listening to aircraft and ship radio asks you again. What was found or heard stays.",
  );
  assert.match(
    stoppedWords(name, { ear: true, tuned: ["a", "c"] }),
    / Stopped: Hear it, listening by hand on A and listening by hand on C\./,
  );
});

test("what is kept comes from the kind's policy and the store's own retention", () => {
  assert.equal(keptFor("broadcast", P, KEEPS), "text kept 365 days · sound kept 7 days");
  assert.equal(keptFor("amateur", P, KEEPS), "text kept 7 days · sound not kept");
  assert.equal(keptFor("utility", P, KEEPS), "text kept 3 days · sound not kept");
  assert.equal(
    keptFor("broadcast", { ...P, broadcast: { ...P.broadcast, text_days: 1 } }, KEEPS),
    "text kept 1 day · sound kept 7 days",
  );
  // text kept for good, sound not recorded on this run
  assert.equal(
    keptFor("broadcast", P, { recording: false, audio_days: 7, text_days: 0 }),
    "text kept · sound not kept",
  );
  // the store's retention not known
  assert.equal(keptFor("broadcast", P, null), "text kept · sound kept");
});

test("the keeping line says what a band would keep, and that nothing is kept by hand", () => {
  assert.equal(
    keepText("broadcast", "band", P, KEEPS),
    "Once added: text kept 365 days · sound kept 7 days",
  );
  assert.equal(keepText("broadcast", "hand", P, KEEPS), "Nothing is kept until you add it");
  assert.equal(keepText("amateur", "kept", P, KEEPS), "Text kept 7 days · sound not kept");
});

test("what is kept of private radio and digital radio is the server's own line, by hand or not", () => {
  for (const kind of ["band", "hand", "kept"]) {
    assert.equal(keepText("private", kind, P, KEEPS), "Shown live · nothing kept");
    assert.equal(keepText("digital", kind, P, KEEPS), "Frequency and time of each find kept");
  }
  assert.equal(shownLive("private", P), true);
  assert.equal(shownLive("broadcast", P), false);
  assert.equal(
    shownLive("digital", P),
    false,
    "a digital find's frequency and time are kept, so it isn't only shown live",
  );
  // with the digital finds' keeping set to nothing, the server says so, and they are shown for the run only
  const none = structuredClone(P);
  none.digital.kept = { line: "Nothing kept", days: 0, sound: false, leaves: false };
  assert.equal(keepText("digital", "band", none, KEEPS), "Nothing kept");
  assert.equal(shownLive("digital", none), true);
});

test("the words never say what protects a signal, nor promise that anything is safe", () => {
  const all = [];
  for (const cls of Object.keys(P))
    for (const kind of ["band", "hand", "kept"]) all.push(keepText(cls, kind, P, KEEPS));
  for (const s of all) assert.doesNotMatch(s, /crypt|safe|secure|legal/i, s);
});

test("a find stays only seen while hearing its kind waits on a tick; every other find is found, digital ones too", () => {
  assert.equal(foundWord("private", P), "seen");
  assert.equal(foundWord("private", P_LISTEN), "found", "once listening is confirmed");
  assert.equal(foundWord("digital", P), "found");
  assert.equal(foundWord("broadcast", P), "found");
  assert.equal(
    foundWord("utility", P),
    "found",
    "hearing it waits on its tick, but a find of it is shown as found",
  );
});

test("the counts on the band names count every find, whatever its kind", () => {
  const heard = [
    { band: "fm", privacy: "broadcast" },
    { band: "fm", privacy: "broadcast" },
    { band: "pmr446", privacy: "private" },
    { band: "dab", privacy: "digital" },
    { band: null, privacy: "broadcast" },
  ];
  assert.deepEqual(bandCounts(heard), { fm: 2, pmr446: 1, dab: 1 });
  assert.deepEqual(bandCounts([]), {});
});

test("a heard frequency is called by the name given to it, else the one it sends", () => {
  assert.equal(
    heardName({ user_name: "Example FM", name: "EXAMPLE", rds: { ps: "EX" } }),
    "Example FM",
  );
  assert.equal(heardName({ name: "EXAMPLE", rds: { ps: "EX" } }), "EXAMPLE");
  assert.equal(heardName({ rds: { ps: " SAMPLE  " } }), "SAMPLE");
  assert.equal(heardName({ rds: { ps: "   " } }), null);
  assert.equal(heardName({}), null);
});

test("a medium wave or shortwave place says its kHz beside its MHz; higher up, MHz alone", async () => {
  const { mhzWords } = await import("../src/radio/words.ts");
  assert.equal(mhzWords(1.44, "am"), "1.440 MHz (1440 kHz)");
  assert.equal(mhzWords(0.531, "am"), "0.531 MHz (531 kHz)");
  assert.equal(mhzWords(6.07, "am"), "6.070 MHz (6070 kHz)");
  assert.equal(mhzWords(27.555, "am"), "27.555 MHz (27555 kHz)");
  assert.equal(mhzWords(29.9999, "nfm"), "29.9999 MHz (29999.9 kHz)");
  assert.equal(mhzWords(30, "nfm"), "30.000 MHz");
  assert.equal(mhzWords(94.1, "wfm"), "94.1 MHz");
  // in a medium wave or shortwave broadcast band, kHz alone, as people say it there
  assert.equal(mhzWords(6.07, "am", "sw-49m"), "6070 kHz");
  assert.equal(mhzWords(1.44, "am", "mw"), "1440 kHz");
  assert.equal(mhzWords(0.53, "am", "mw-americas"), "530 kHz");
  // elsewhere below 30 MHz (amateurs, ships, aircraft, CB), as before; above, MHz alone
  assert.equal(mhzWords(14.2, "am", "20m"), "14.200 MHz (14200 kHz)");
  assert.equal(mhzWords(8.291, "am", "marine-hf-8"), "8.291 MHz (8291 kHz)");
  assert.equal(mhzWords(94.1, "wfm", "fm"), "94.1 MHz");
  // something found there with no name: below 30 MHz a signal, until listened to
  const { findNoun } = await import("../src/radio/words.ts");
  assert.equal(findNoun(1.44), "signal");
  assert.equal(findNoun(29.9999), "signal");
  assert.equal(findNoun(30), "station");
  assert.equal(findNoun(94.1), "station");
  // a find the server says to hear first: its sentence as it is, and never offered as a station
  const { listenFirst, sidebandsFirst } = await import("../src/radio/words.ts");
  const said = "A signal at 6123 kHz. Listen to find out whether it carries speech.";
  assert.deepEqual(listenFirst({ listen_first: true, note: said }), { note: said });
  assert.deepEqual(listenFirst({ listen_first: true, note: null }), { note: null });
  assert.equal(listenFirst({ listen_first: false, note: said }), null);
  assert.equal(listenFirst({}), null);
  assert.equal(listenFirst(null), null);
  // sidebands only order a list: those with them first, then by frequency
  const rows = [
    { mhz: 6.2, sidebands: false },
    { mhz: 6.123, sidebands: true },
    { mhz: 6.05 },
    { mhz: 6.3, sidebands: true },
  ];
  assert.deepEqual(
    [...rows].sort(sidebandsFirst).map((r) => r.mhz),
    [6.123, 6.3, 6.05, 6.2],
  );
  // where a place is named: Selected's heading (MHz for copying and its title), At X, the bar
  const head = selected({ t: "freq", mhz: 6.123 });
  const [where] = elements(head, "span").filter((s) => s.class === "num rd-mono");
  assert.equal(where["data-copy"], "6.123 MHz");
  assert.equal(where.title, "6.123 MHz");
  assert.ok(inside(head, "span", "rd-mono").includes("6123 kHz"));
  assert.equal(elements(atList(6.123), "section")[0]["aria-label"], "At 6123 kHz");
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  assert.match(src("components/NowPlaying.tsx"), /f = mhzWords\(x\.mhz, x\.mode, x\.band\);/);
});

test("Hear it is never withheld in silence: a kind the table doesn't carry is offered, no ear is said", async () => {
  const { NO_EAR } = await import("../src/radio/ear.ts");
  const plain = [heardAt(6.123)];
  // a kind the server's table doesn't carry: offered, and the server answers when pressed
  const unread = { policies: {} };
  const band = selected({ t: "band", id: "sw-49m" }, plain, undefined, unread);
  assert.ok(buttons(band).includes("Hear it"));
  assert.ok(
    buttons(selected({ t: "freq", mhz: 6.123 }, plain, undefined, unread)).includes("Hear it"),
  );
  // a server with no ear: the place says so in one line, in the words the map's click says
  const ear = earWith();
  const deaf = { ...ear, m: { ...ear.m, missing: true } };
  for (const m of [
    selected({ t: "band", id: "sw-49m" }, plain, deaf),
    selected({ t: "freq", mhz: 6.123 }, plain, deaf),
    atList(6.123, plain, deaf),
  ]) {
    assert.ok(!buttons(m).includes("Hear it"));
    assert.equal(text(m).split(NO_EAR).length, 2, "said once");
  }
});

test("digital radio plays: Hear it, with the server's note beside it, never in its place", () => {
  // the server's table: digital radio's hear cell open, with its note
  const policies = POLICIES,
    note = policies.digital.offers.hear.note;
  assert.match(note, /^Digital radio: /);
  const DIG = { ...SW, id: "dig", label: "Digital radio", name: "Digital", privacy: "digital" };
  const bands = [DIG],
    heard = [heardAt(6.123, { band: "dig", privacy: "digital" })];
  for (const m of [
    selected({ t: "freq", mhz: 6.123 }, heard, undefined, { bands, policies }),
    atList(6.123, heard, undefined, { bands, policies }),
  ]) {
    assert.ok(buttons(m).includes("Hear it"));
    assert.deepEqual(inside(m, "p", "rd-hear-note").map(text), [note]);
  }
  // a kind with no note says none
  const fm = selected({ t: "freq", mhz: 6.123 }, [heardAt(6.123)]);
  assert.deepEqual(inside(fm, "p", "rd-hear-note"), []);
});

test("a wide signal that isn't FM radio: the find's hear note said beside Hear it", async () => {
  const wide = "A wide signal that isn't FM radio: you'll hear what an FM or AM radio makes of it.";
  // as the server sends a wide find heard in narrow FM: wide, and its note worked out on read
  const heard = [heardAt(6.123, { mode: "nfm", wide: true, hear_note: wide })];
  for (const m of [selected({ t: "freq", mhz: 6.123 }, heard), atList(6.123, heard)]) {
    assert.ok(buttons(m).includes("Hear it"));
    assert.deepEqual(inside(m, "p", "rd-hear-note").map(text), [wide]);
  }
  // a mark carries it as the server sends it
  const { parseMarks } = await import("../src/radio/marks.ts");
  const raw = { id: 7, freq_hz: 6123000, privacy: "broadcast", band: "sw-49m", state: "here" };
  assert.equal(parseMarks({ marks: [{ ...raw, hear_note: wide }] }).marks[0].hear_note, wide);
  assert.equal(parseMarks({ marks: [raw] }).marks[0].hear_note, null);
});

test("a signal to hear first: its note said, Hear it its one act, never Add, in Selected, a band's list and At", () => {
  const said = "A signal at 6123 kHz. Listen to find out whether it carries speech.";
  const first = [heardAt(6.123, { listen_first: true, note: said })];
  const plain = [heardAt(6.123)];
  // a band's list: the note is the row's line; the same row not to hear first offers Add
  const band = selected({ t: "band", id: "sw-49m" }, first);
  assert.ok(text(band).includes(said));
  assert.ok(buttons(band).includes("Hear it"));
  assert.ok(!buttons(band).some((b) => b.startsWith("Add as a station")));
  assert.ok(buttons(selected({ t: "band", id: "sw-49m" }, plain)).includes("Add as a station…"));
  // Selected at its frequency: Unnamed signal, the note in its own line, Hear it and no Add
  const freq = selected({ t: "freq", mhz: 6.123 }, first);
  assert.deepEqual(inside(freq, "h2"), ["Unnamed signal"]);
  assert.deepEqual(inside(freq, "p", "rd-first"), [said]);
  assert.ok(buttons(freq).includes("Hear it"));
  assert.ok(!buttons(freq).includes("Add as a station…"));
  assert.ok(buttons(selected({ t: "freq", mhz: 6.123 }, plain)).includes("Add as a station…"));
  // At, in the narrow list: the note as the row's line, Hear it and no Add
  const at = atList(6.123, first);
  assert.ok(text(at).includes(said));
  assert.ok(buttons(at).includes("Hear it"));
  assert.ok(!buttons(at).includes("Add as a station…"));
  assert.ok(buttons(atList(6.123, plain)).includes("Add as a station…"));
});

test("frequencies to the 10 Hz they need, trailing zeros dropped: broadcast FM from one decimal, the rest from the kHz; windows to the 10 kHz", () => {
  assert.equal(fmtMhz(94.1, "wfm"), "94.1");
  assert.equal(fmtMhz(92.25, "wfm"), "92.25");
  assert.equal(fmtMhz(100, "wfm"), "100.0");
  assert.equal(fmtMhz(101.4875, "wfm"), "101.4875");
  // a radio person reads 446.006 for PMR channel 1 as wrong
  assert.equal(fmtMhz(446.00625, "nfm"), "446.00625");
  assert.equal(fmtMhz(446.0063, "nfm"), "446.0063");
  assert.equal(fmtMhz(145.5, "nfm"), "145.500");
  assert.equal(fmtMhz(120.5), "120.500");
  assert.equal(fmtMhz(162.025), "162.025");
  assert.equal(fmtRange(90.8, 93.2), "90.80–93.20");
  assert.equal(rxName("b"), "B");
});

const st = (name, running, mhz = 92) => ({
  id: name.toLowerCase(),
  name,
  mhz,
  running,
  out_of_reach: null,
  reach_center_mhz: null,
});
const rx = (over = {}) => ({
  id: "a",
  busy_code: null,
  held_elsewhere: null,
  scanning: false,
  stations: [],
  ...over,
});
const none = () => false;

test("a receiver with nothing on it is free, and may be moved", () => {
  const j = jobOf(rx(), none);
  assert.equal(j.words, "free");
  assert.equal(j.free, true);
  assert.equal(j.movable, true);
});

test("a receiver says what it writes, and what it only shows live", () => {
  assert.equal(jobOf(rx({ stations: [st("Example FM", true)] }), none).words, "writing Example FM");
  assert.equal(
    jobOf(
      rx({ stations: [st("Example FM", true), st("Sample Radio", true), st("Idle", false)] }),
      none,
    ).words,
    "writing 2 stations",
  );
  const live = (s) => s.name.startsWith("Channel");
  const j = jobOf(
    rx({ stations: [st("Example FM", true), st("Channel 1", true), st("Channel 2", true)] }),
    live,
  );
  assert.equal(j.words, "writing Example FM · showing 2 channels live");
  assert.deepEqual(j.writing, ["Example FM"]);
  assert.deepEqual(j.showing, ["Channel 1", "Channel 2"]);
  assert.equal(j.free, false);
  assert.equal(j.movable, true);
});

test("a receiver scanning, tuned by hand or testing can't be moved", () => {
  assert.equal(jobOf(rx({ scanning: true }), none).words, "scanning");
  assert.equal(jobOf(rx({ busy_code: "live" }), none).words, "tuned by hand");
  assert.equal(jobOf(rx({ busy_code: "monitor" }), none).words, "testing its antenna");
  for (const over of [{ scanning: true }, { busy_code: "live" }, { busy_code: "monitor" }])
    assert.equal(jobOf(rx(over), none).movable, false);
});

const kept = (over = {}) => ({
  id: "x",
  name: "Example FM",
  kind: "sdr",
  device: "a",
  privacy: "broadcast",
  running: true,
  available: true,
  reason: null,
  out_of_reach: null,
  ...over,
});

test("a kept station is written now by its receiver, or shown live", () => {
  assert.deepEqual(keptState(kept(), false), { lamp: "on", words: "Written now by A" });
  assert.deepEqual(keptState(kept({ written_by: "c" }), false), {
    lamp: "on",
    words: "Written now by C",
  });
  assert.deepEqual(keptState(kept({ privacy: "private" }), true), {
    lamp: "on",
    words: "Shown live now by A",
  });
});

test("a kept station out of every window waits, one switched off is off", () => {
  assert.deepEqual(keptState(kept({ running: false, out_of_reach: "outside the window" }), false), {
    lamp: "wait",
    words: "Waiting: no receiver covers it",
  });
  assert.deepEqual(keptState(kept({ running: false }), false), {
    lamp: "off",
    words: "Switched off",
  });
  assert.deepEqual(
    keptState(
      kept({ running: false, available: false, reason: "its receiver is unplugged" }),
      false,
    ),
    { lamp: "off", words: "Off: its receiver is unplugged" },
  );
  // not kept on, whatever else it says
  assert.deepEqual(
    keptState(kept({ kept: false, running: false, out_of_reach: "outside the window" }), false),
    { lamp: "off", words: "Switched off" },
  );
});

test("why a kept station isn't written right now, in plain words, for each reason the server gives", () => {
  const why = (over) => keptState(kept({ running: false, written_by: null, ...over }), false);
  assert.deepEqual(why({ waiting: "off", kept: false }), { lamp: "off", words: "Switched off" });
  assert.deepEqual(why({ waiting: "confirm" }), {
    lamp: "wait",
    words: "Waiting: needs your confirmation that you may receive it",
  });
  assert.deepEqual(why({ waiting: "no_receiver" }), {
    lamp: "wait",
    words: "Waiting: no receiver covers it",
  });
  assert.deepEqual(why({ waiting: "turn" }), {
    lamp: "wait",
    words: "Waiting its turn: Wavescribe writes no more at once",
  });
  // a receiver's trouble in the server's sentence; from an older server without one, the same
  // words for the receiver it is pinned to, else the one it was given, else whichever covers it
  // (radioTrouble.test.mjs has the rest)
  assert.equal(
    why({ waiting: "unplugged", waiting_why: "Receiver B isn't plugged in.", pinned: "b" }).words,
    "Waiting: Receiver B isn't plugged in.",
  );
  assert.equal(
    why({ waiting: "unplugged", pinned: "b", receiver: "a" }).words,
    "Waiting: Receiver B isn't plugged in.",
  );
  assert.equal(
    why({ waiting: "unplugged", pinned: null, receiver: "a" }).words,
    "Waiting: Receiver A isn't plugged in.",
  );
  assert.equal(
    why({ waiting: "unplugged", pinned: "any", receiver: "any" }).words,
    "Waiting: The receiver that covers it isn't plugged in.",
  );
  assert.equal(
    why({ waiting: "held", pinned: "c" }).words,
    "Waiting: Receiver C is in use by another program.",
  );
  assert.equal(
    why({ waiting: "held", receiver: "any", pinned: null }).words,
    "Waiting: The receiver that covers it is in use by another program.",
  );
  // every waiting reason lights the waiting lamp but off; and the server's reason wins over the old fields
  for (const w of ["confirm", "no_receiver", "unplugged", "held", "turn"])
    assert.equal(why({ waiting: w, out_of_reach: "x", available: false }).lamp, "wait", w);
  // nothing reads as heard or a promise
  for (const w of ["off", "confirm", "no_receiver", "unplugged", "held", "turn"])
    assert.doesNotMatch(why({ waiting: w }).words, /heard|encrypt|safe|secure|guarantee/i, w);
});

test("written now names the receiver writing it, on any receiver too", () => {
  assert.equal(
    keptState(kept({ receiver: "any", pinned: null, written_by: "b", device: "a" }), false).words,
    "Written now by B",
  );
});

test('Keep sends "any" where a receiver covers the frequency; else a free receiver goes there, by its id', () => {
  assert.deepEqual(keepWith("a", "b", "a"), {
    device: "any",
    cover: "a",
    hint: "Written while A covers it.",
  });
  assert.deepEqual(keepWith(null, "b", "a"), {
    device: "b",
    cover: null,
    hint: "B goes there to write it.",
  });
  // no free one: one that may move goes
  assert.deepEqual(keepWith(null, null, "c"), {
    device: "c",
    cover: null,
    hint: "C goes there to write it.",
  });
  assert.equal(keepWith(null, null, null), null);
});

test('Keep sends a receiver lent where it plays by its own id, so it stays there to write it; never "any"', () => {
  assert.deepEqual(keepWith("a", null, null, "a"), {
    device: "a",
    cover: "a",
    hint: "A stays here to write it, rather than going back where it was.",
  });
  assert.equal(keepWith("b", "c", "c", "b").device, "b");
  assert.equal(keepWith("a", null, null, null).device, "any");
});

test('a server that doesn\'t take "any" yet is asked again on the receiver that covers it; nothing else is retried', async () => {
  const asked = [];
  const refused = (code) => Object.assign(new Error("refused"), { code });
  const ask = (no) => async (device) => {
    asked.push(device);
    if (device === "any" && no) throw refused(no);
    return { device };
  };
  assert.deepEqual(await keepVia(ask(null), "any", "a"), { device: "any" });
  assert.deepEqual(asked.splice(0), ["any"]);
  assert.deepEqual(await keepVia(ask("no_receiver"), "any", "a"), { device: "a" });
  assert.deepEqual(asked.splice(0), ["any", "a"]);
  // "any" that no receiver covers by now is refused, and said plainly: never moved, never retried
  await assert.rejects(keepVia(ask("out_of_reach"), "any", "a"), /refused/);
  assert.deepEqual(asked.splice(0), ["any"]);
  // a receiver's own id is asked once
  assert.deepEqual(await keepVia(ask("no_receiver"), "b", null), { device: "b" });
  assert.deepEqual(asked.splice(0), ["b"]);
});

test("adding never answers that no receiver covers it: Keep words no such refusal of its own", () => {
  const words = readFileSync(new URL("../src/radio/words.ts", import.meta.url), "utf8");
  const dialog = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  const bar = readFileSync(new URL("../src/components/playingBar.ts", import.meta.url), "utf8");
  for (const s of [words, dialog, bar])
    assert.doesNotMatch(s, /keepRefusal|"out_of_reach"|wasn't added/);
  assert.match(dialog, /else setTrouble\(no\.text\);/);
});

test("each receiver reads its own colour token by its letter, with a neutral until the theme has it", () => {
  assert.deepEqual(rxColours(["a", "b", "c"]), {
    a: "var(--rx-a, var(--band-ink))",
    b: "var(--rx-b, var(--band-ink-2))",
    c: "var(--rx-c, var(--band-lamp-off))",
  });
  // listed in another order, or with one missing, a receiver keeps its own colour
  assert.equal(rxColours(["c", "a"]).c, "var(--rx-c, var(--band-lamp-off))");
  assert.equal(rxColours(["B"]).B, "var(--rx-b, var(--band-ink-2))");
  // other ids take the tokens no receiver has, in order, and never share one while one is free
  assert.deepEqual(rxColours(["a", "left", "right"]), {
    a: "var(--rx-a, var(--band-ink))",
    left: "var(--rx-b, var(--band-ink-2))",
    right: "var(--rx-c, var(--band-lamp-off))",
  });
  assert.equal(rxColours(["x", "a"]).x, "var(--rx-b, var(--band-ink-2))");
  assert.equal(Object.keys(rxColours(["a", "b", "c", "d"])).length, 4);
});

test("the ruler's end notes name the frequencies at its ends", () => {
  assert.equal(topNote(1766), "1766 MHz");
  assert.equal(bottomNote(24), "24 MHz");
  assert.equal(topNote(1000.0004), "1000 MHz");
});

test("a frequency in no band the page knows is said to be in no known band, in the same words everywhere", async () => {
  // Selected and At, at a frequency outside every band
  assert.ok(text(selected({ t: "freq", mhz: 3.3 })).includes("Not in a known band"));
  assert.ok(text(atList(3.3)).includes("Not in a known band"));
  const bar = readFileSync(new URL("../src/components/playingBar.ts", import.meta.url), "utf8");
  assert.match(bar, /"Not in a known band"/);
  for (const f of [
    "../src/radio/List.tsx",
    "../src/radio/Panel.tsx",
    "../src/components/playingBar.ts",
  ]) {
    const src = readFileSync(new URL(f, import.meta.url), "utf8");
    // the page's words, not the trade's: no band plan, dongle or demodulation in what it shows (its
    // strings; the code's own names may say what they hold)
    for (const line of src.split("\n").filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l)))
      for (const s of line.match(/"[^"]*"|`[^`]*`/g) ?? [])
        assert.doesNotMatch(s, /band plan|dongle|demodulation|\bspurs?\b/i, `${f}: ${line.trim()}`);
  }
});
