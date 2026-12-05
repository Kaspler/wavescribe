// Now playing, the bar for sound on every page: what it says and offers in each state. Nothing,
// a frequency heard live (tuning in, playing, muted, stepped, refused, kept), a station live, an
// internet address heard before it is kept (opening, playing, stopped by itself, under a
// recording), a recording (alone, over the ear with Back to live, over a station), the ear
// stopped by itself (moved, unplugged, taken, nothing listening), and the ear playing in another
// window.
import { elements, hasClass, inside, page, render, text } from "./render.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  barRefusalWords,
  barView,
  earName,
  isTrial,
  stoppedWords,
  TRIAL_LINE,
  trialNow,
  trialStoppedWords,
} from "../src/components/playingBar.ts";
import { earOf } from "../src/radio/ear.ts";

/** A made-up ear: 94.1 MHz on receiver A, open broadcast radio, not kept. */
const EAR = earOf({
  mhz: 94.1,
  mode: "wfm",
  squelch_db: null,
  receiver: "a",
  kept: null,
  privacy: "broadcast",
  band: "fm",
  retention: "not kept until you keep it",
  signal_db: -42.5,
  squelch_open: null,
  rds: "EXAMPLE",
  started: 1000,
  stopped: null,
});
const ear = (over) => earOf({ ...EAR, ...over });
const QUIET = { playing: null, label: "", replay: false, muted: false, waiting: null };
const NAMES = { "example-fm": "Example FM", "sample-talk": "Sample Talk" };
const BANDS = { fm: "FM radio", airband: "Aircraft", pmr446: "Walkie-talkies" };
const fmt = (mhz, mode) => (mode === "wfm" ? String(+mhz.toFixed(1)) : mhz.toFixed(3));
const input = (over = {}) => ({
  sound: QUIET,
  earSource: "ear",
  ear: null,
  stationName: (id) => NAMES[id] ?? null,
  bandName: (id) => BANDS[id] ?? null,
  fmt,
  open: true,
  kept: null,
  refusal: null,
  here: true,
  steps: { down: 94.0, up: 94.2 },
  ...over,
});
const playingEar = { ...QUIET, playing: "ear", label: "EXAMPLE · 94.1 MHz" };

test("nothing plays and the ear has nothing to say: no bar", () => {
  const v = barView(input());
  assert.equal(v.kind, "none");
  assert.equal(v.say, "");
  // a server without the ear, or another machine: the same
  assert.equal(barView(input({ ear: null, here: false })).kind, "none");
});

test("tuning in: asked for, before the server says what plays", () => {
  const v = barView(input({ sound: playingEar }));
  assert.deepEqual(
    [v.kind, v.freq, v.sub, v.say],
    ["ear", "EXAMPLE · 94.1 MHz", "Tuning in…", "Tuning in to EXAMPLE · 94.1 MHz."],
  );
  assert.deepEqual(
    Object.entries(v.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    ["stop", "volume"],
  );
});

test("a frequency heard live: its name, frequency, band and receiver; step, Keep, Mute, Stop, volume", () => {
  const v = barView(input({ sound: playingEar, ear: EAR }));
  assert.deepEqual(
    [v.kind, v.name, v.freq, v.sub, v.warn, v.note],
    ["ear", "EXAMPLE", "94.1 MHz", "FM radio · on A", null, null],
  );
  assert.deepEqual(
    Object.entries(v.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    ["step", "down", "up", "keep", "mute", "stop", "volume"],
  );
  assert.equal(v.say, "Playing EXAMPLE, 94.1 MHz on receiver A.");
  // the sound off says so
  assert.equal(
    barView(input({ sound: { ...playingEar, muted: true }, ear: EAR })).sub,
    "FM radio · on A · sound off",
  );
  // a band the page doesn't know yet, and in no known band
  assert.equal(barView(input({ sound: playingEar, ear: EAR, bandName: () => null })).sub, "on A");
  assert.equal(
    barView(input({ sound: playingEar, ear: ear({ band: null, mode: "nfm" }) })).sub,
    "Not in a band · narrow FM · on A",
  );
  // a band that lists its channels: the channel heard
  const pmr = ear({ band: "pmr446", mhz: 446.03125, mode: "nfm" });
  assert.equal(
    barView(input({ sound: playingEar, ear: pmr, channel: 3 })).sub,
    "Walkie-talkies · channel 3 · on A",
  );
});

test("a kept station heard is called by its name; only open broadcast radio by the name it sends", () => {
  assert.equal(
    barView(input({ sound: playingEar, ear: ear({ kept: "example-fm", rds: "OTHER" }) })).name,
    "Example FM",
  );
  assert.equal(
    earName(ear({ privacy: "amateur", rds: "CALL" }), () => null),
    null,
  );
  assert.equal(
    earName(ear({ privacy: "private", rds: "X" }), () => null),
    null,
  );
  assert.equal(
    earName(ear({ privacy: "digital", rds: "X" }), () => null),
    null,
  ); // a digital service is never named
  const v = barView(
    input({
      sound: playingEar,
      ear: ear({
        mhz: 446.00625,
        mode: "nfm",
        privacy: "private",
        band: "pmr446",
        rds: null,
        receiver: "b",
      }),
    }),
  );
  assert.deepEqual([v.name, v.freq, v.sub], [null, "446.006 MHz", "Walkie-talkies · on B"]);
});

test("Keep is offered only for open radio, not kept, on this machine, once its kind is known", () => {
  const can = (over) => barView(input({ sound: playingEar, ear: EAR, ...over })).can.keep;
  assert.equal(can({}), true);
  assert.equal(can({ open: false }), false); // a kind that asks first
  assert.equal(can({ open: null }), false); // not known yet
  assert.equal(can({ ear: ear({ kept: "example-fm" }) }), false);
  assert.equal(can({ here: false }), false);
  // kept from the bar: it says so once, and Keep goes
  const v = barView(input({ sound: playingEar, ear: EAR, kept: 94.1 }));
  assert.deepEqual(
    [v.can.keep, v.note],
    [false, "Your station: written whenever a receiver covers it."],
  );
  assert.equal(
    barView(input({ sound: playingEar, ear: ear({ mhz: 94.3 }), kept: 94.1 })).can.keep,
    true,
  );
});

test("the steps: down and up where the band goes on, none at its ends, and only on this machine", () => {
  const at = (steps, here = true) =>
    barView(input({ sound: playingEar, ear: EAR, steps, here })).can;
  assert.deepEqual(
    [at({ down: 94.0, up: null }).down, at({ down: 94.0, up: null }).up],
    [true, false],
  );
  assert.deepEqual(
    [at({ down: null, up: 94.2 }).down, at({ down: null, up: 94.2 }).up],
    [false, true],
  );
  assert.deepEqual(
    [at({ down: 94.0, up: 94.2 }, false).step, at({ down: 94.0, up: 94.2 }, false).up],
    [false, false],
  );
});

test("a step refused: why, while what played goes on", () => {
  const r = (code, message = "x") =>
    barView(input({ sound: playingEar, ear: EAR, refusal: { mhz: 120.5, code, message } }));
  const fmtAm = { fmt: (mhz) => mhz.toFixed(3) };
  const ack = barView(
    input({
      ...fmtAm,
      sound: playingEar,
      ear: ear({ mode: "am" }),
      refusal: { mhz: 120.5, code: "acknowledge", message: "x" },
    }),
  );
  assert.equal(ack.warn, "120.500 MHz asks you first: tick its sentence on the Radio page.");
  assert.equal(ack.say, ack.warn);
  assert.equal(ack.kind, "ear");
  assert.equal(r("no_receiver").warn, "No receiver covers 120.5 MHz now: what played goes on.");
  assert.equal(r("paused").warn, "Listening is paused: nothing plays until you resume.");
  // adding never answers out_of_reach any more: a code the bar doesn't word is the server's sentence
  assert.equal(r("out_of_reach", "Something else").warn, "Something else.");
  assert.equal(
    r("bad_mode", "The mode is one of wfm, nfm, am").warn,
    "The mode is one of wfm, nfm, am.",
  );
  assert.equal(barRefusalWords({ mhz: 1, code: null, message: "" }, "1"), "That didn't work.");
});

test("a station live: its name, Mute, Stop and the volume; nothing to step or keep", () => {
  const v = barView(input({ sound: { ...QUIET, playing: "example-fm", label: "Example FM" } }));
  assert.deepEqual(
    [v.kind, v.name, v.freq, v.sub, v.say],
    ["station", "Example FM", null, "Live", "Playing Example FM, live."],
  );
  assert.deepEqual(
    Object.entries(v.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    ["mute", "stop", "volume"],
  );
  // the ear's state doesn't show over a station playing here
  assert.equal(
    barView(
      input({
        sound: { ...QUIET, playing: "example-fm", label: "Example FM" },
        ear: ear({ stopped: "unheard" }),
      }),
    ).kind,
    "station",
  );
});

test("a recording alone: Stop and the volume", () => {
  const v = barView(input({ sound: { ...QUIET, replay: true, label: "Example FM, 14:22" } }));
  assert.deepEqual(
    [v.kind, v.name, v.warn, v.can.back],
    ["recording", "Recording · Example FM, 14:22", null, false],
  );
  assert.equal(v.say, "Playing a recording: Example FM, 14:22.");
});

test("a recording over the ear: live 94.1 paused while it plays, Back to live; the ear is kept", () => {
  const sound = {
    ...QUIET,
    replay: true,
    label: "Example FM, 14:22",
    waiting: { id: "ear", label: "EXAMPLE · 94.1 MHz" },
  };
  const v = barView(input({ sound, ear: EAR }));
  assert.deepEqual(
    [v.kind, v.warn, v.can.back, v.can.stop],
    ["recording", "live 94.1 paused while this plays", true, true],
  );
  assert.equal(v.say, "Playing a recording: Example FM, 14:22; live 94.1 paused while this plays.");
  // the server ended the ear meanwhile (nothing read it): still Back to live, which asks for it again
  assert.equal(barView(input({ sound, ear: ear({ stopped: "unheard" }) })).can.back, true);
  // over a station: by its name
  const st = barView(
    input({ sound: { ...sound, waiting: { id: "example-fm", label: "Example FM" } } }),
  );
  assert.equal(st.warn, "live Example FM paused while this plays");
});

test("back to live: the ear plays again, as before the recording", () => {
  const v = barView(input({ sound: playingEar, ear: EAR }));
  assert.equal(v.kind, "ear");
  assert.equal(v.can.back, false);
});

test("the ear stopped by itself: why, Hear again and Close", () => {
  const why = (stopped, receiver = "a") => barView(input({ ear: ear({ stopped, receiver }) }));
  assert.equal(why("moved").warn, "No receiver on 94.1 now: receiver A moved away.");
  assert.equal(why("unplugged").warn, "No receiver on 94.1 now: receiver A was unplugged.");
  assert.equal(
    why("replaced", "c").warn,
    "No receiver on 94.1 now: a look around, tuning by hand or another program took receiver C.",
  );
  assert.equal(why("unheard").warn, "Stopped: nothing was listening.");
  assert.equal(
    stoppedWords({ stopped: "moved", receiver: null }, "94.1"),
    "No receiver on 94.1 now: its receiver moved away.",
  );
  const v = why("moved");
  assert.deepEqual(
    [v.kind, v.freq, v.sub, v.say],
    ["stopped", "94.1 MHz", "FM radio · on A", "No receiver on 94.1 now: receiver A moved away."],
  );
  assert.deepEqual(
    Object.entries(v.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    ["again", "close"],
  );
  // while its sound is still ending here, it already says why
  assert.equal(
    barView(input({ sound: playingEar, ear: ear({ stopped: "moved" }) })).kind,
    "stopped",
  );
  // Hear again refused: the refusal, not the old why
  assert.equal(
    barView(
      input({
        ear: ear({ stopped: "moved" }),
        refusal: { mhz: 94.1, code: "no_receiver", message: "x" },
      }),
    ).warn,
    "No receiver covers 94.1 MHz now: what played goes on.",
  );
  // another machine can't hear it again
  assert.equal(barView(input({ ear: ear({ stopped: "moved" }), here: false })).can.again, false);
});

test("the ear playing, but not in this window: Play here, or Stop", () => {
  const v = barView(input({ ear: EAR }));
  assert.deepEqual(
    [v.kind, v.sub, v.say],
    [
      "elsewhere",
      "FM radio · on A · not playing in this window",
      "94.1 MHz plays, not in this window.",
    ],
  );
  assert.deepEqual(
    Object.entries(v.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    ["play", "stop"],
  );
});

test("digital radio plays like any other, the kind's note said in the bar", async () => {
  // the server's table's note for digital radio
  const { K } = await import("./kindTable.mjs");
  const note = K.defaults.digital.offers.hear.note;
  const v = barView(
    input({ sound: playingEar, ear: ear({ privacy: "digital", band: null }), hearNote: note }),
  );
  assert.equal(v.kind, "ear");
  assert.equal(v.hearNote, note);
  assert.ok(v.say.endsWith(note));
  assert.equal(barView(input({ sound: playingEar, ear: EAR })).hearNote, null);
  // the note is the server's table's, for the kind that plays (as the bar reads it): none for a
  // kind without one, and off the band plan as the kind of what no plan lists
  const { hearNote } = await import("../src/radio/offers.ts");
  const { rulesWith } = await import("./kindTable.mjs");
  const rules = rulesWith();
  assert.equal(hearNote(rules, "digital"), note);
  assert.equal(hearNote(rules, "broadcast"), null);
  assert.equal(hearNote(rules, null), hearNote(rules, "private"));
  assert.equal(hearNote(null, "digital"), null);
});

test("it says each state once: a new level or squelch changes nothing it says", () => {
  const a = barView(input({ sound: playingEar, ear: ear({ signal_db: -40 }) }));
  const b = barView(
    input({ sound: playingEar, ear: ear({ signal_db: -55, squelch_open: false }) }),
  );
  assert.equal(a.say, b.say);
  assert.notEqual(a.say, barView(input({ sound: playingEar, ear: ear({ mhz: 94.2 }) })).say);
});

test("nothing it says reads as a promise or as encrypted", () => {
  const all = [];
  const add = (v) => all.push(v.name ?? "", v.freq ?? "", v.sub, v.warn ?? "", v.note ?? "", v.say);
  add(barView(input({ sound: playingEar, ear: EAR })));
  for (const s of ["moved", "unplugged", "replaced", "unheard"])
    add(barView(input({ ear: ear({ stopped: s }) })));
  for (const c of ["acknowledge", "no_receiver", "paused", "out_of_reach"])
    add(
      barView(
        input({ sound: playingEar, ear: EAR, refusal: { mhz: 94.1, code: c, message: "x" } }),
      ),
    );
  add(
    barView(
      input({
        sound: {
          ...QUIET,
          replay: true,
          label: "Example FM, 14:22",
          waiting: { id: "ear", label: "x" },
        },
        ear: EAR,
      }),
    ),
  );
  for (const s of all) assert.doesNotMatch(s, /encrypt|safe|secure|guarantee|always/i, s);
});

test("on a phone, what plays has the full width and the buttons a row of their own under it", () => {
  const css = readFileSync(new URL("../src/components/nowPlaying.css", import.meta.url), "utf8");
  const block = (q) => {
    const i = css.indexOf(`@media (${q})`);
    return css.slice(i, css.indexOf("\n}", i));
  };
  const phone = block("max-width: 640px");
  assert.match(
    phone,
    /\.np,\s+\.np:has\(\.np-near\) \{\s+grid-template-columns: minmax\(0, 1fr\);/,
  );
  // nothing placed beside the words any more; the buttons may wrap rather than squeeze them
  assert.doesNotMatch(phone, /grid-column|grid-row/);
  assert.match(phone, /\.np-ctl \{\s+flex-wrap: wrap;\s+\}/);
  // with a row of their own, Stop and Back to live keep their words but on the narrowest phones
  assert.doesNotMatch(phone, /np-long/);
  assert.match(block("max-width: 360px"), /\.np-long \{\s+display: none;\s+\}/);
});

// an internet address heard before it is kept: made up, as the status event lists it
const TRIAL = {
  id: "trial.0a1b2c3d",
  url: "https://radio.example.org/live.mp3",
  name: "Example Stream",
  from: "internet",
  written: false,
  audio_url: "/audio/trial.0a1b2c3d.pcm",
  state: "playing",
  stopped: null,
  error: null,
  started: 1000,
  listeners: 1,
};
const playingTrial = { ...QUIET, playing: TRIAL.id, label: "Example Stream" };
const on = (v) =>
  Object.entries(v.can)
    .filter(([, x]) => x)
    .map(([k]) => k);

test("an address is known by its id alone: no station's id has a dot", () => {
  assert.equal(isTrial("trial.0a1b2c3d"), true);
  for (const id of ["example-fm", "ear", "", null, undefined, "trial"])
    assert.equal(isTrial(id), false);
});

test("an address heard: its name, where it comes from and that nothing is kept; Keep (on this machine), Mute, Stop, volume", () => {
  const v = barView(
    input({ sound: playingTrial, trial: TRIAL, lastTrial: TRIAL.id, trialsKnown: true }),
  );
  assert.deepEqual(
    [v.kind, v.name, v.freq, v.sub, v.warn],
    ["trial", "Example Stream", null, TRIAL_LINE, null],
  );
  assert.equal(TRIAL_LINE, "From the internet, through Wavescribe · nothing kept");
  assert.deepEqual(on(v), ["keep", "mute", "stop", "volume"]);
  // on another machine, no Keep: keeping is this machine's
  assert.deepEqual(
    on(
      barView(
        input({
          sound: playingTrial,
          trial: TRIAL,
          lastTrial: TRIAL.id,
          trialsKnown: true,
          here: false,
        }),
      ),
    ),
    ["mute", "stop", "volume"],
  );
  // stopped by itself: Close only
  assert.deepEqual(
    on(
      barView(
        input({
          sound: { ...QUIET },
          trial: { ...TRIAL, state: "stopped", stopped: "ended" },
          lastTrial: TRIAL.id,
          trialsKnown: true,
        }),
      ),
    ),
    ["close"],
  );
  assert.equal(v.trial, TRIAL.id);
  assert.equal(
    v.say,
    "Playing Example Stream, from the internet, through Wavescribe. Nothing is kept.",
  );
  // muted: said so; the ear beside it on the server changes nothing here
  const m = barView(
    input({
      sound: { ...playingTrial, muted: true },
      ear: EAR,
      trial: TRIAL,
      lastTrial: TRIAL.id,
      trialsKnown: true,
    }),
  );
  assert.deepEqual([m.kind, m.sub], ["trial", `${TRIAL_LINE} · sound off`]);
});

test("an address just asked for: opening until the status says it plays, but only where the status lists addresses", () => {
  // not listed yet, or listed as starting
  for (const trial of [null, { ...TRIAL, state: "starting" }]) {
    const v = barView(
      input({ sound: playingTrial, trial, lastTrial: TRIAL.id, trialsKnown: true }),
    );
    assert.deepEqual(
      [v.kind, v.name, v.sub, v.say],
      [
        "trial",
        "Example Stream",
        `${TRIAL_LINE} · opening…`,
        "Opening Example Stream, from the internet.",
      ],
    );
  }
  // a server whose status lists no addresses: named, never said to be opening for ever
  const v = barView(
    input({ sound: playingTrial, trial: null, lastTrial: TRIAL.id, trialsKnown: false }),
  );
  assert.deepEqual([v.kind, v.sub], ["trial", TRIAL_LINE]);
  // never shown as a kept station
  assert.notEqual(v.sub, "Live");
});

test("an address that stops by itself says why, in plain words, until closed", () => {
  const cases = [
    [{ stopped: "unheard" }, "Stopped: nothing was listening."],
    [{ stopped: "ended" }, "The address stopped sending sound."],
    [
      { stopped: "ended", error: "The address closed the connection" },
      "The address closed the connection.",
    ],
    [
      { stopped: "failed", error: "That address answers with a web page, not sound." },
      "That address answers with a web page, not sound.",
    ],
    [{ stopped: "failed" }, "It didn't play."],
    [{ stopped: "replaced" }, "Stopped for another address: two play at once at most."],
    [{ stopped: "paused" }, "Listening is paused: resume it to hear anything."],
  ];
  for (const [over, words] of cases) {
    const t = { ...TRIAL, state: "stopped", error: null, ...over };
    assert.equal(trialStoppedWords(t), words);
    // while the player still holds it, and once its sound has ended
    for (const sound of [playingTrial, QUIET]) {
      const v = barView(input({ sound, trial: t, lastTrial: TRIAL.id, trialsKnown: true }));
      assert.deepEqual(
        [v.kind, v.name, v.sub, v.warn, v.trial],
        ["stopped", "Example Stream", TRIAL_LINE, words, TRIAL.id],
      );
      assert.deepEqual(on(v), ["close"]);
      assert.equal(v.say, `Example Stream: ${words}`);
    }
  }
  // closed (no address played last), or something else plays: nothing more of it
  const t = { ...TRIAL, state: "stopped", stopped: "unheard" };
  assert.equal(barView(input({ trial: t, lastTrial: null })).kind, "none");
  assert.equal(
    barView(
      input({
        sound: { ...QUIET, playing: "example-fm", label: "Example FM" },
        trial: t,
        lastTrial: null,
      }),
    ).kind,
    "station",
  );
});

test("an address the status lists no more was forgotten: ended, but one just asked for isn't", () => {
  assert.deepEqual(trialNow([], TRIAL.id, true), {
    id: TRIAL.id,
    name: "",
    state: "stopped",
    stopped: "ended",
    error: null,
  });
  assert.equal(trialNow([], TRIAL.id, false), null);
  assert.equal(trialNow(null, TRIAL.id, true), null);
  assert.equal(trialNow([TRIAL], null, true), null);
  assert.equal(trialNow([TRIAL], TRIAL.id, false), TRIAL);
  // forgotten while it played: named as the player names it
  const v = barView(
    input({
      sound: playingTrial,
      trial: trialNow([], TRIAL.id, true),
      lastTrial: TRIAL.id,
      trialsKnown: true,
    }),
  );
  assert.deepEqual(
    [v.kind, v.name, v.warn],
    ["stopped", "Example Stream", "The address stopped sending sound."],
  );
});

test("a recording over an address: Back to live while it waits; once it stopped, why and nothing to go back to", () => {
  const rec = {
    ...QUIET,
    replay: true,
    label: "Example FM, 10:02",
    waiting: { id: TRIAL.id, label: "Example Stream" },
  };
  const v = barView(input({ sound: rec, trial: TRIAL, lastTrial: TRIAL.id, trialsKnown: true }));
  assert.deepEqual([v.kind, v.warn], ["recording", "live Example Stream paused while this plays"]);
  assert.deepEqual(on(v), ["back", "stop", "volume"]);
  const gone = barView(
    input({
      sound: rec,
      trial: { ...TRIAL, state: "stopped", stopped: "unheard" },
      lastTrial: TRIAL.id,
      trialsKnown: true,
    }),
  );
  assert.deepEqual(
    [gone.kind, gone.warn],
    ["recording", "Example Stream: Stopped: nothing was listening."],
  );
  assert.deepEqual(on(gone), ["stop", "volume"]);
});

test("the bar ends an address at once on Stop, Close or Keep, and reads it from the status alone", () => {
  const src = readFileSync(new URL("../src/components/NowPlaying.tsx", import.meta.url), "utf8");
  assert.match(src, /v1\("DELETE", "\/api\/v1\/hear\/\{id\}", \{ params: \{ id \} \}\)/);
  assert.match(src, /if \(trial\) endTrial\(trial\);/);
  assert.match(src, /const close = \(\) => \(v\.trial \? endTrial\(v\.trial\)/);
  assert.match(src, /trialNow\(\s*S\.trials,\s+lastTrial\.current/);
  // no poll of its own: the status event says every change
  assert.doesNotMatch(src, /setInterval|"GET", `?\/hear/);
  // the one Keep, for an address and for what the ear hears; once an address is kept it ends at
  // once and the player goes on with the station it became, where that runs
  assert.deepEqual(
    [...src.matchAll(/openKeep\(\s*\{ (\w+) \}/g)].map((m) => m[1]),
    ["trial", "mark"],
  );
  // (on the sound already playing, before the address ends: radioAudioHeld.test.mjs)
  assert.match(
    src,
    /if \(A\.playing === trial\) switchSource\(st\.id, st\.name\);\s*else playSource\(st\.id, st\.name, async \(\) => true\);\s*\}\s*endTrial\(trial\);/,
  );
});

// the bar's tuner pairs, drawn as they are given: the step and Next signal
const { Pairs } = await page("components/StepPairs.tsx");
const { pairWords } = await import("../src/radio/steps.ts");
const pairs = ({
  step = 5,
  ends = { down: null, up: null },
  next = { down: "6020 kHz", up: "6040 kHz" },
  ...o
} = {}) =>
  render(Pairs, {
    words: pairWords(step, ends, next),
    value: String(step),
    options: [
      { value: "5", label: "5 kHz steps", own: true },
      { value: "25", label: "25 kHz steps" },
    ],
    busy: false,
    onStep() {},
    onJump() {},
    onPick() {},
    ...o,
  });
const arrows = (m) => elements(m, "button");
const tips = (m) => inside(m, "span", "np-tip").map(text);

test("two pairs: the step round its size, Next signal round its name", () => {
  const m = pairs();
  assert.deepEqual(
    elements(m, "span")
      .filter((s) => s.role === "group")
      .map((s) => s["aria-label"]),
    ["Step", "Next signal"],
  );
  assert.deepEqual(
    arrows(m).map((b) => b["aria-label"]),
    ["Down 5 kHz", "Up 5 kHz", "Next signal down", "Next signal up"],
  );
  assert.deepEqual(tips(m), [
    "Down 5 kHz (↓)",
    "Up 5 kHz (↑)",
    "Next signal down: 6020 kHz (⌥↓)",
    "Next signal up: 6040 kHz (⌥↑)",
  ]);
  // the step between its arrows is the menu that changes it; Next signal's middle is its name
  assert.deepEqual(
    elements(m, "select").map((s) => s["aria-label"]),
    ["How far a step goes"],
  );
  assert.deepEqual(inside(m, "span", "np-shown").map(text), ["5 kHz steps"]);
  assert.deepEqual(inside(m, "option").map(text), ["5 kHz steps (the band's own)", "25 kHz steps"]);
  assert.equal(text(inside(m, "span", "np-mid")[1]), "Next signal");
  // channel by channel, the arrows say so
  const ch = pairs({ step: "channels" });
  assert.deepEqual(
    arrows(ch)
      .slice(0, 2)
      .map((b) => b["aria-label"]),
    ["Down one channel", "Up one channel"],
  );
});

test("an end dims its arrow, still focusable, and says why", () => {
  const top = "The top of Shortwave 49 m: no step further up.";
  const m = pairs({ ends: { down: null, up: top }, next: { down: "6020 kHz", up: null } });
  const [down, up, jd, ju] = arrows(m);
  assert.equal(down["aria-disabled"], undefined);
  for (const b of [up, ju]) {
    assert.equal(b["aria-disabled"], "true");
    assert.ok(hasClass(b, "dim"));
    assert.equal(b.disabled, undefined);
  }
  assert.equal(jd["aria-disabled"], undefined);
  assert.deepEqual(tips(m), [
    "Down 5 kHz (↓)",
    top,
    "Next signal down: 6020 kHz (⌥↓)",
    "No signal further up in the receivers' windows.",
  ]);
  // each arrow is described by its tip
  const ids = elements(m, "span")
    .filter((s) => s.role === "tooltip")
    .map((s) => s.id);
  assert.deepEqual(
    arrows(m).map((b) => b["aria-describedby"]),
    ids,
  );
});

test("Next signal's arrows say where they go, with their keys", () => {
  const m = pairs({ next: { down: "6020 kHz", up: "6040 kHz" } });
  assert.ok(tips(m).includes("Next signal up: 6040 kHz (⌥↑)"));
});

test("the keys hint: shown beside the pairs until a key is used, then never again", async () => {
  const { P } = await page("lib/prefs.ts");
  const { KEYS_HINT } = await page("components/StepPairs.tsx");
  assert.equal(KEYS_HINT, "↓ ↑ step · ⇧ ten steps · ⌥ next signal");
  const hint = (m) => inside(m, "span", "np-hint").map(text);
  assert.equal(P.stepKeys, false);
  assert.deepEqual(hint(pairs()), [KEYS_HINT]);
  // once a key has been used, kept in this browser
  P.stepKeys = true;
  try {
    assert.deepEqual(hint(pairs()), []);
  } finally {
    P.stepKeys = false;
  }
});

test("the tuner's frequency in kHz where Radio writes kHz, its unit named", async () => {
  const { TuneField } = await page("components/TuneField.tsx");
  const m = render(TuneField, { shown: "6030", unit: "kHz", onEnter() {} });
  const [input] = elements(m, "input");
  assert.equal(input.value, "6030");
  assert.equal(input["aria-label"], "Frequency in kHz: type another and press Enter");
  assert.deepEqual(inside(m, "span", "np-unit").map(text), ["kHz"]);
});

test("the pairs are the bar's own row: beside what plays on a desk, under it on a phone", async () => {
  const { NowPlaying } = await page("components/NowPlaying.tsx");
  const { S } = await page("lib/live.ts");
  const { A } = await page("lib/audio.ts");
  const was = { manage: S.manage, status: S.status, playing: A.playing };
  S.manage = {};
  S.status = { ear: { ...EAR, mhz: 6.03, mode: "am", band: "sw-49m", kept: null } };
  A.playing = "ear";
  try {
    const m = render(NowPlaying);
    // the bar's own items, in order: what plays, the pairs, then Mute and Stop (the phone's first
    // row holds what plays and Stop, the pairs the second, the full width)
    const top = [...m.matchAll(/<\/(?:span|div)><div class="(np-[a-z]+)"/g)].map((x) => x[1]);
    assert.deepEqual(top, ["np-what", "np-pairs", "np-ctl"]);
    assert.deepEqual(inside(m, "span", "np-unit").map(text), ["kHz"]);
    assert.equal(inside(m, "span", "np-hint").length, 1);
  } finally {
    Object.assign(S, { manage: was.manage, status: was.status });
    A.playing = was.playing;
  }
});
