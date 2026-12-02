// Details under Hear it while a frequency plays: the kind of signal, the squelch, the step ← →
// take and how strongly it comes in; the ear asked again without the sound starting over. The
// player is a stand-in: nothing is ever played.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve(spec, ctx, next) {
    if (/^\.\.?\//.test(spec) && !/\.[cm]?[jt]sx?$/.test(spec)) return next(`${spec}.ts`, ctx);
    return next(spec, ctx);
  },
});
const T = await import("../src/radio/tune.ts");
const { EAR0, earActions, earClient, earOf, earStep } = await import("../src/radio/ear.ts");

const FM = {
  id: "fm",
  start_mhz: 87.5,
  stop_mhz: 108,
  mode: "wfm",
  step_khz: 100,
  channels_mhz: null,
};
const PMR = {
  id: "pmr446",
  start_mhz: 446.0,
  stop_mhz: 446.2,
  mode: "nfm",
  step_khz: 12.5,
  channels_mhz: [446.00625, 446.01875, 446.03125, 446.04375],
};
const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");

test("kind of signal: the band's usual one first, by name; the usual one asks nothing", () => {
  assert.deepEqual(T.kindChoices(FM), [
    ["", "Usual for the band (FM broadcast)"],
    ["wfm", "FM broadcast"],
    ["nfm", "Two-way radio (narrow FM)"],
    ["am", "AM"],
  ]);
  assert.equal(T.kindChoices(null)[0][1], "Usual here (Two-way radio (narrow FM))");
  assert.equal(T.kindValue("wfm", FM), "");
  assert.equal(T.kindValue(null, FM), "");
  assert.equal(T.kindValue("nfm", FM), "nfm");
  assert.equal(T.modeOfKind("", FM), "wfm");
  assert.equal(T.modeOfKind("am", FM), "am");
  assert.equal(T.hasSquelch("wfm"), false);
  assert.equal(T.hasSquelch("nfm"), true);
  assert.equal(T.hasSquelch("am"), true);
});

test("the squelch: automatic at the slider's left end, else the level it opens at in words", () => {
  assert.equal(T.squelchPlace(null), -100);
  assert.equal(T.squelchAt(-100), null);
  assert.equal(T.squelchAt(-50), -50);
  assert.equal(T.squelchPlace(-150), -100);
  assert.equal(T.squelchAt(0), -20);
  assert.match(T.squelchWords(null), /^Automatic: /);
  assert.equal(T.squelchWords(-90), "Opens at −90 dB: weak signals come through.");
  assert.equal(T.squelchWords(-25), "Opens at −25 dB: only strong signals come through.");
  assert.equal(T.squelchState(true), "Something is coming through.");
  assert.equal(T.squelchState(false), "Quiet until a signal comes.");
  assert.equal(T.squelchState(null), null);
});

test("how strongly it comes in: the server's word and the dB; a meter's share up to 40 dB", () => {
  assert.equal(T.levelWords("clear", 24.4), "Clear: 24 dB over the noise");
  assert.equal(T.levelWords("weak", 9), "Weak: 9 dB over the noise");
  assert.equal(T.levelWords("noise", -1.2), "Only noise: 0 dB over the noise");
  assert.equal(T.levelWords(null, 12), "12 dB over the noise");
  assert.equal(T.levelWords("clear", null), null);
  assert.equal(T.meterShare(20), 0.5);
  assert.equal(T.meterShare(80), 1);
  assert.equal(T.meterShare(-3), 0);
  assert.equal(T.meterShare(null), 0);
});

test("← → step by the band's raster or channels, ten with Shift, and stop at its ends", () => {
  assert.equal(T.firstStep(FM, "wfm"), 100);
  assert.equal(T.arrowStep(92.4, 1, 100, FM, "wfm"), 92.5);
  assert.equal(T.arrowStep(92.4, -10, 100, FM, "wfm"), 91.4);
  assert.equal(T.arrowStep(108, 1, 100, FM, "wfm"), null);
  assert.equal(T.firstStep(PMR, "nfm"), "channels");
  assert.equal(T.arrowStep(446.00625, 1, "channels", PMR, "nfm"), 446.01875);
  // heard another way than the band's, the mode's own raster
  assert.equal(T.firstStep(FM, "nfm"), 12.5);
  assert.deepEqual(
    T.stepOptions(PMR, "nfm").map((o) => o.label),
    ["Channels", "5 kHz", "6.25 kHz", "12.5 kHz", "25 kHz", "100 kHz"],
  );
  assert.equal(T.stepOf("channels"), "channels");
  assert.equal(T.stepOf("12.5"), 12.5);
});

test("the ear is asked only what was chosen: no squelch or width unless set", async () => {
  const asked = [];
  const c = earClient(async (m, p, b) => {
    asked.push(b);
    return { ear: { mhz: b.mhz, mode: b.mode } };
  });
  await c.hear({ mhz: 446.00625, mode: "nfm", acknowledge: false });
  await c.hear({
    mhz: 446.00625,
    mode: "nfm",
    acknowledge: false,
    squelch_db: -50,
    channel_khz: 12.5,
  });
  await c.hear({ mhz: 446.00625, mode: "nfm", acknowledge: false, squelch_db: null });
  assert.deepEqual(asked, [
    { mhz: 446.00625, mode: "nfm", acknowledge: false },
    { mhz: 446.00625, mode: "nfm", acknowledge: false, squelch_db: -50, channel_khz: 12.5 },
    { mhz: 446.00625, mode: "nfm", acknowledge: false },
  ]);
  assert.equal(earOf({ mhz: 446.00625, squelch_db: -50 }).squelch_db, -50);
  assert.equal(earOf({ mhz: 446.00625 }).squelch_db, null);
});

test("retune: while the ear's sound plays here it is only asked again, the sound going on; else it is Hear it", async () => {
  const calls = [];
  let on = false;
  const player = {
    start: async (label, ask) => {
      calls.push(["start", label]);
      if (!(await ask())) return false;
      on = true;
      return true;
    },
    stop: () => {
      calls.push(["stop"]);
      on = false;
    },
    playing: () => on,
  };
  const asked = [];
  const client = earClient(async (m, p, b) => {
    asked.push(b);
    return { ear: { mhz: b.mhz, mode: b.mode, squelch_db: b.squelch_db ?? null } };
  });
  let m = { ...EAR0, missing: false };
  const events = [];
  const a = earActions(client, player, (e) => {
    events.push(e.t);
    m = earStep(m, e);
  });
  await a.retune({ mhz: 446.00625, mode: "nfm", acknowledge: false, label: "446.00625 MHz" });
  assert.deepEqual(calls, [["start", "446.00625 MHz"]]);
  events.length = 0;
  // the same frequency another way: it goes on playing as it was until the answer
  await a.retune({
    mhz: 446.00625,
    mode: "nfm",
    acknowledge: false,
    squelch_db: -50,
    label: "446.00625 MHz",
  });
  assert.deepEqual(events, ["answer"]);
  assert.equal(m.ear.squelch_db, -50);
  // another frequency is asked for as Hear it asks
  await a.retune({ mhz: 446.01875, mode: "am", acknowledge: false, label: "446.01875 MHz" });
  assert.deepEqual(events, ["answer", "ask", "answer"]);
  assert.deepEqual(calls, [["start", "446.00625 MHz"]]);
  assert.equal(asked.length, 3);
  assert.deepEqual([m.ear.mhz, m.ear.mode, m.asking], [446.01875, "am", null]);
});

test("the page: the fold only while it plays here, its level followed only while open, never a sound of its own", () => {
  const panel = src("Panel.tsx"),
    list = src("List.tsx"),
    fold = src("HearDetails.tsx"),
    screen = src("Screen.tsx");
  // Hear it wherever hearHere offers it, after a sweep too (beside Keep, as a secondary button)
  assert.match(panel, /\{hv\?\.state === "playing" && p\.ear\.m\.ear && \(\s*<TuneFold\s+/);
  assert.match(list, /\{hv\?\.state === "playing" && at\.ear\.m\.ear &&\s+\(?\s*<TuneFold\s+/);
  for (const s of [panel, list]) assert.doesNotMatch(s, /stay \? null : hv/);
  // the narrow list has no keys: no step there
  assert.doesNotMatch(list.match(/<TuneFold\s[^>]*>/)[0], /onStep/);
  assert.match(fold, /\{open && <Level e=\{e\} \/>\}/);
  // left open, it stays open from one frequency to the next
  assert.match(fold, /useState\(leftOpen\)/);
  assert.doesNotMatch(fold, /\.hear\(|playSource|new AudioContext/);
  assert.match(fold, /role="meter"/);
  // the level a sentence of its own; what the squelch does on its own line, kept while empty
  assert.match(fold, /<span>\{words \?\? "Not measured yet"\}\.<\/span>/);
  assert.match(fold, /\{hasSquelch\(now\.mode\) && <p className="rd-tune-sq">\{sq\}<\/p>\}/);
  // Keep's line belongs to Keep: under what plays, above the fold
  for (const s of [panel, list]) {
    const i = s.indexOf("<HearLines"),
      j = s.indexOf('<p className="rd-hint">{mark.note}', i),
      k = s.indexOf("<TuneFold", i);
    assert.ok(i > 0 && i < j && j < k, "Keep's line between what plays and the fold");
  }
  assert.match(panel, /playing: hv\?\.state === "playing"/);
  // a kept station plays as it is kept: no kind or squelch for it
  assert.match(
    fold,
    /\{kept \? \(\s*<p className="rd-hint">It plays as your station is set up\.<\/p>/,
  );
  // ← → are the page's only outside a control that uses them, and only on a frequency selected
  assert.match(fold, /if \(!ownsArrows\(k\.target as Element\)\) return;/);
  assert.match(fold, /addEventListener\("keydown", h\)/);
  assert.match(
    screen,
    /mhz: sel && \(sel\.t === "freq" \|\| sel\.t === "mark"\) \? sel\.mhz : null/,
  );
});

test("⌥← ⌥→ jump to the next signal by the same rules as ← →; the keys are named in the shortcuts list, the step chosen in the bar", () => {
  const fold = src("HearDetails.tsx"),
    screen = src("Screen.tsx");
  // the fold has no step of its own any more, nor its hint
  assert.doesNotMatch(fold, /⌥← and ⌥→ jump to the next signal/);
  // the same way as a step: the selection, the heading's focus, the ear only where it played it, one request at a time
  assert.match(fold, /const hit = k\.altKey \? jump!\(mhz, dir\) : null;/);
  assert.match(
    fold,
    /const to = k\.altKey\s+\?\s+\(?\s*hit\?\.mhz \?\? null\s*\)?\s+: arrowStep\(/,
  );
  assert.match(fold, /void send\(\{\s+mhz: to,\s+mode: md,\s+acknowledge: false/);
  // Alt with an arrow never reaches the browser (Back, elsewhere), even with nothing that way
  assert.match(fold, /if \(k\.altKey\) k\.preventDefault\(\);/);
  assert.match(
    fold,
    /No signal further \$\{dir > 0 \? "up" : "down"\} in the receivers' windows\./,
  );
  assert.match(
    screen,
    /nextSignal\(\s*marks,\s+from,\s+dir,\s+\(v\?\.receivers \?\? \[\]\)\.map\(\(rx\) => rx\.span_mhz\),?\s*\)/,
  );
});

test("Channel width by hand: narrow FM and AM only, the usual first, sent only once set", () => {
  const PMR = { mode: "nfm", channel_khz: 12.5, step_khz: 12.5 },
    AIR = { mode: "am", channel_khz: null, step_khz: 8.3333333 };
  const FM = { mode: "wfm", channel_khz: null, step_khz: 100 },
    WIDE = { mode: "nfm", channel_khz: null, step_khz: 100 };
  assert.deepEqual(
    [T.hasWidth("nfm"), T.hasWidth("am"), T.hasWidth("wfm"), T.hasWidth(null)],
    [true, true, false, false],
  );
  assert.equal(T.usualWidth(PMR, "nfm"), 12.5);
  assert.equal(T.usualWidth(AIR, "am"), 8.33);
  // a raster wider than a channel can be says nothing of it: the kind's own
  assert.equal(T.usualWidth(WIDE, "nfm"), 12.5);
  assert.equal(T.usualWidth(FM, "am"), 8.33);
  assert.equal(T.usualWidth(null, "nfm"), 12.5);
  assert.equal(T.usualWidth(FM, "wfm"), null);
  assert.deepEqual(T.widthChoices(PMR, "nfm"), [
    ["", "Usual for the band (12.5 kHz)"],
    ["5", "5 kHz"],
    ["6.25", "6.25 kHz"],
    ["25", "25 kHz"],
  ]);
  assert.deepEqual(T.widthChoices(AIR, "am"), [
    ["", "Usual for the band (8.33 kHz)"],
    ["5", "5 kHz"],
    ["25", "25 kHz"],
  ]);
  assert.deepEqual(T.widthChoices(null, "nfm")[0], ["", "Usual here (12.5 kHz)"]);
  assert.deepEqual(T.widthChoices(FM, "wfm"), []);
  const fold = src("HearDetails.tsx");
  // behind Advanced, after the step, never for a kept station or broadcast FM
  assert.match(
    fold,
    /\{!kept && hasWidth\(mode\) && \(\s*<details className="rd-tune-adv">\s*<summary>Advanced<\/summary>/,
  );
  assert.ok(fold.indexOf("id={`${id}-step`}") < fold.indexOf("id={`${id}-width`}"));
  assert.match(fold, /<label htmlFor=\{`\$\{id\}-width`\}>Channel width<\/label>/);
  // sent only when set; another kind of signal asks for its usual one
  assert.match(fold, /\.\.\.\(ch != null \? \{ channel_khz: ch \} : \{\}\)/);
  assert.match(fold, /const ch =\s+md !== mode \|\| !hasWidth\(md\) \? null :/);
});
