// Details under Hear it while a frequency plays: the kind of signal, the squelch, the step ← →
// take and how strongly it comes in; the ear asked again without the sound starting over. The
// player is a stand-in: nothing is ever played.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import {
  atList,
  buttons,
  earWith,
  elements,
  heardAt,
  inside,
  page,
  playing,
  render,
  selected,
  SW,
  text,
} from "./radioDrawn.mjs";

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

const R820T = [24, 1766];
test("← → step by the band's raster or channels, ten with Shift, and stop at its ends", () => {
  assert.equal(T.firstStep(FM, "wfm"), 100);
  assert.equal(T.arrowStep(92.4, 1, 100, FM, "wfm", R820T), 92.5);
  assert.equal(T.arrowStep(92.4, -10, 100, FM, "wfm", R820T), 91.4);
  assert.equal(T.arrowStep(108, 1, 100, FM, "wfm", R820T), null);
  assert.equal(T.firstStep(PMR, "nfm", R820T), "channels");
  assert.equal(T.arrowStep(446.00625, 1, "channels", PMR, "nfm", R820T), 446.01875);
  // heard another way than the band's, the mode's own raster
  assert.equal(T.firstStep(FM, "nfm"), 12.5);
  // the menu: the band's own first, marked; then the usual ones for its kind, from the finest
  const menu = (b, mode) => T.stepOptions(b, mode).map((o) => (o.own ? `${o.label} *` : o.label));
  assert.deepEqual(menu(PMR, "nfm"), [
    "Channel by channel *",
    "5 kHz steps",
    "6.25 kHz steps",
    "12.5 kHz steps",
    "25 kHz steps",
    "100 kHz steps",
  ]);
  assert.deepEqual(menu(FM, "wfm"), ["100 kHz steps *", "50 kHz steps", "200 kHz steps"]);
  // heard another way than the band's, or in no band: no band's own, the same choices
  assert.deepEqual(menu(FM, "nfm"), menu(null, "nfm"));
  assert.equal(menu(null, "nfm")[0], "5 kHz steps");
  assert.equal(T.stepOf("channels"), "channels");
  assert.equal(T.stepOf("12.5"), 12.5);
  // outside every band, the arrows go as far as the receiver it plays on reaches: down to 0.5 MHz
  // on one with an upconverter, 24 on one without; shortwave steps where it is, never jumping to 24
  const rxs = [
    { id: "a", tunes_mhz: [[24, 1766]] },
    { id: "b", tunes_mhz: [[0.5, 1766]] },
  ];
  const V4 = T.stepReach(rxs, "b");
  assert.deepEqual(V4, [0.5, 1766]);
  assert.deepEqual(T.stepReach(rxs, "a"), [24, 1766]);
  assert.equal(T.arrowStep(6.1, 1, 5, null, "am", V4), 6.105);
  assert.equal(T.arrowStep(6.1, -1, 5, null, "am", V4), 6.095);
  assert.equal(T.arrowStep(0.5, -1, 5, null, "am", V4), null);
  assert.equal(T.arrowStep(24, -1, 5, null, "am", T.stepReach(rxs, "a")), null);
  assert.equal(T.arrowStep(24.1, -1, 5, null, "am", T.stepReach(rxs, "a")), 24.095);
  // no receiver known for it: as low as any here reaches; none at all: the common reach
  assert.deepEqual(T.stepReach(rxs, null), [0.5, 1766]);
  assert.deepEqual(T.stepReach(rxs, "gone"), [0.5, 1766]);
  assert.deepEqual(T.stepReach([], null), [24, 1766]);
  // where it already is below the reach it is told, it stays there: never pushed up to 24
  assert.equal(T.arrowStep(6.1, 1, 5, null, "am", [24, 1766]), 6.105);
  // the bar and the Radio screen give each the reach of the receiver it plays on
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  assert.match(
    src("radio/Screen.tsx"),
    /reach: stepReach\(v\?\.receivers \?\? \[\], ear\.m\.ear\?\.receiver\)/,
  );
  assert.match(
    src("components/NowPlaying.tsx"),
    /stepReach\(info\?\.receivers \?\? \[\], e\.receiver\)/,
  );
});

test("the ear is asked only what was chosen: no squelch or width unless set", async () => {
  const asked = [];
  const c = earClient(async (m, p, { body: b }) => {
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
  // null is the automatic squelch, chosen: sent; left out, the band's own
  await c.hear({ mhz: 446.00625, mode: "nfm", acknowledge: false, squelch_db: null });
  assert.deepEqual(asked, [
    { mhz: 446.00625, mode: "nfm" },
    { mhz: 446.00625, mode: "nfm", squelch_db: -50, channel_khz: 12.5 },
    { mhz: 446.00625, mode: "nfm", squelch_db: null },
  ]);
  assert.equal(earOf({ mhz: 446.00625, squelch_db: -50 }).squelch_db, -50);
  assert.equal(earOf({ mhz: 446.00625 }).squelch_db, null);
});

test("the squelch is sent only once chosen, for that listen: a step takes it along", async () => {
  const { chooseSquelch, chosenSquelch, squelchAsk, squelchStep } =
    await import("../src/radio/ear.ts");
  chooseSquelch(null);
  // nothing chosen: Details sends nothing, the band's own (an open one plays at its lowest level)
  assert.deepEqual(squelchAsk(6.123, "am"), {});
  assert.deepEqual(squelchAsk(6.123, "am", { mode: "am" }), {});
  // Automatic, picked in Details (the slider's left end), is sent as null, never left out
  assert.deepEqual(squelchAsk(6.123, "am", { squelch_db: T.squelchAt(T.SQUELCH_DB.auto) }), {
    squelch_db: null,
  });
  const sent = [];
  const c = earClient(async (m, p, { body: b }) => (sent.push(b), { ear: { mhz: b.mhz } }));
  await c.hear({ mhz: 6.123, mode: "am", acknowledge: false, ...squelchAsk(6.123, "am") });
  assert.deepEqual(sent, [{ mhz: 6.123, mode: "am", squelch_db: null }]);
  // a level chosen goes with each later ask from Details there, as the kind it was chosen for
  assert.deepEqual(squelchAsk(6.123, "am", { squelch_db: -60 }), { squelch_db: -60 });
  assert.deepEqual(squelchAsk(6.123, "am", { channel_khz: 5 }), { squelch_db: -60 });
  assert.deepEqual(chosenSquelch(6.123, "nfm"), {});
  assert.deepEqual(chosenSquelch(6.2, "am"), {});
  // a step (Details' arrows, the bar's) goes on with it; another kind of signal doesn't
  assert.deepEqual(squelchStep(6.123, 6.155, "am"), { squelch_db: -60 });
  assert.deepEqual(chosenSquelch(6.123, "am"), {});
  assert.deepEqual(squelchStep(6.155, 6.2, "nfm"), {});
  // broadcast FM has none
  chooseSquelch({ mhz: 98.1, mode: "wfm", db: -60 });
  assert.deepEqual(squelchStep(98.1, 98.2, "wfm"), {});
  chooseSquelch(null);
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
  const client = earClient(async (m, p, { body: b }) => {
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

test("squelch closed: the server's sentence under Hear it and in the bar, one press opens it", async () => {
  const words = "Quiet: nothing here is strong enough to open the squelch.";
  const closed = playing(6.123, {
    squelch_db: -40,
    squelch_open: false,
    squelch_words: words,
    squelch_lowest_db: -99,
  });
  const heard = [heardAt(6.123)],
    on = earWith(closed);
  for (const m of [selected({ t: "freq", mhz: 6.123 }, heard, on), atList(6.123, heard, on)]) {
    assert.deepEqual(inside(m, "p", "rd-squelch").map(text), [words]);
    assert.ok(buttons(m).includes("Open the squelch"));
  }
  // open, or a server that doesn't say: nothing of it
  const open = earWith(playing(6.123, { squelch_open: true }));
  const m = selected({ t: "freq", mhz: 6.123 }, heard, open);
  assert.deepEqual(inside(m, "p", "rd-squelch"), []);
  assert.ok(!buttons(m).includes("Open the squelch"));
  // the press: the lowest fixed level, heard on as it plays, and chosen for this listen
  const { chooseSquelch, chosenSquelch, earOf, openSquelch } = await import("../src/radio/ear.ts");
  const asked = [];
  const e = earOf(closed);
  await openSquelch(async (r) => (asked.push(r), null), e, "6123 kHz");
  assert.deepEqual(asked, [
    { mhz: 6.123, mode: "am", acknowledge: null, squelch_db: -99, label: "6123 kHz" },
  ]);
  assert.deepEqual(chosenSquelch(6.123, "am"), { squelch_db: -99 });
  chooseSquelch(null);
  // the bar says the same, with the same press
  const { barView, opensAt } = await import("../src/components/playingBar.ts");
  const bi = {
    sound: { playing: "ear", label: "6123 kHz", replay: false, muted: false, waiting: null },
    earSource: "ear",
    ear: e,
    stationName: () => null,
    bandName: () => "Shortwave 49 m",
    fmt: (f) => f.toFixed(3),
    open: true,
    kept: null,
    refusal: null,
    here: true,
    steps: { down: null, up: null },
  };
  const bar = barView(bi);
  assert.equal(bar.squelch, words);
  assert.ok(bar.say.endsWith(words));
  assert.equal(barView({ ...bi, ear: earOf(playing(6.123)) }).squelch, null);
  assert.equal(opensAt(bar, e), -99);
});

test("squelch closed with no level named: its sentence, and no press", async () => {
  const words = "Quiet: nothing here is strong enough to open the squelch.";
  const closed = playing(6.123, { squelch_open: false, squelch_words: words });
  const heard = [heardAt(6.123)],
    on = earWith(closed);
  for (const m of [selected({ t: "freq", mhz: 6.123 }, heard, on), atList(6.123, heard, on)]) {
    assert.deepEqual(inside(m, "p", "rd-squelch").map(text), [words]);
    assert.ok(!buttons(m).includes("Open the squelch"));
  }
  const { earOf, openSquelch, chosenSquelch } = await import("../src/radio/ear.ts");
  const { barView, opensAt } = await import("../src/components/playingBar.ts");
  const e = earOf(closed);
  const bar = barView({
    sound: { playing: "ear", label: "6123 kHz", replay: false, muted: false, waiting: null },
    earSource: "ear",
    ear: e,
    stationName: () => null,
    bandName: () => "Shortwave 49 m",
    fmt: (f) => f.toFixed(3),
    open: true,
    kept: null,
    refusal: null,
    here: true,
    steps: { down: null, up: null },
  });
  assert.deepEqual([bar.squelch, opensAt(bar, e)], [words, null]);
  // asked anyway, it asks nothing and chooses nothing: no level made up here
  const asked = [];
  await openSquelch(async (r) => (asked.push(r), null), e, "6123 kHz");
  assert.deepEqual([asked, chosenSquelch(6.123, "am")], [[], {}]);
});

test("the page: the fold only while it plays here, its level followed only while open, never a sound of its own", async () => {
  const panel = src("Panel.tsx"),
    list = src("List.tsx"),
    fold = src("HearDetails.tsx"),
    screen = src("Screen.tsx");
  // the fold in Selected and At only while the frequency plays here
  const { KEEP_PLAYING } = await import("../src/radio/keepMark.ts");
  const heard = [heardAt(6.123)],
    on = earWith(playing(6.123));
  const drawn = [selected({ t: "freq", mhz: 6.123 }, heard, on), atList(6.123, heard, on)];
  for (const m of drawn) {
    assert.equal(elements(m, "details").filter((d) => d.class === "rd-tune").length, 1);
    assert.ok(m.indexOf('class="rd-hear"') < m.indexOf('<details class="rd-tune"'));
  }
  // Keep's line belongs to Keep: under what plays, above the fold, and says the sound goes on
  // (At's; Selected leaves it to Keep itself while it plays)
  const [, at] = drawn;
  const i = at.indexOf('class="rd-hear"'),
    j = at.indexOf(`<p class="rd-hint">${KEEP_PLAYING}</p>`),
    k = at.indexOf('<details class="rd-tune"');
  assert.ok(i > 0 && i < j && j < k, "Keep's line between what plays and the fold");
  assert.match(panel, /playing: hv\?\.state === "playing"/);
  for (const m of [selected({ t: "freq", mhz: 6.123 }, heard), atList(6.123, heard)])
    assert.deepEqual(
      elements(m, "details").filter((d) => d.class === "rd-tune"),
      [],
    );
  // Hear it wherever hearHere offers it, after a sweep too (beside Keep, as a secondary button)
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
  // a kept station plays as it is kept: no kind or squelch for it
  const { TuneFold } = await page("radio/HearDetails.tsx");
  const tuned = (e) => render(TuneFold, { ear: on, e, band: SW, ticked: null, label: "6123 kHz" });
  const kept = tuned(playing(6.123, { kept: "st-1" }));
  assert.deepEqual(inside(kept, "p", "rd-hint"), ["It plays as your station is set up."]);
  assert.deepEqual(inside(kept, "label"), []);
  assert.ok(text(tuned(playing(6.123))).includes("Kind of signal"));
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
  assert.match(fold, /void send\(\{\s+mhz: to,\s+mode: md,\s+acknowledge: null/);
  // Alt with an arrow never reaches the browser (Back, elsewhere), even with nothing that way
  assert.match(fold, /if \(k\.altKey\) k\.preventDefault\(\);/);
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

test("the bar's tuner writes kHz where Radio does: medium wave and shortwave", async () => {
  const { tunerFigure } = await import("../src/radio/words.ts");
  assert.deepEqual(tunerFigure(6.03, "am", "sw-49m"), { shown: "6030", unit: "kHz" });
  assert.deepEqual(tunerFigure(0.9, "am", "mw"), { shown: "900", unit: "kHz" });
  assert.deepEqual(tunerFigure(7.1, "nfm", null), { shown: "7.100", unit: "MHz" });
  assert.deepEqual(tunerFigure(100, "wfm", "fm"), { shown: "100.0", unit: "MHz" });
});

test("the bar's Next signal: the next mark each way a receiver's window holds", async () => {
  const { nextTargets } = await import("../src/radio/steps.ts");
  const { parseMarks } = await import("../src/radio/marks.ts");
  // the marks it answers: the next one each way that a receiver's window holds, never a gone one
  const mark = (id, khz, more = {}) => ({
    id,
    freq_hz: khz * 1000,
    kind: "am",
    state: "here",
    privacy: "broadcast",
    band: "sw-49m",
    held_by: ["a"],
    ...more,
  });
  const marks = parseMarks({
    marks: [
      mark(1, 6020),
      mark(2, 6040),
      mark(3, 6050, { state: "ghost" }),
      mark(4, 6070, { held_by: [] }),
    ],
  });
  const bands = [{ id: "sw-49m", start_mhz: 5.9, stop_mhz: 6.2, mode: "am", privacy: "broadcast" }];
  const next = nextTargets(marks, 6.03, bands);
  assert.deepEqual([next.down?.mhz, next.down?.mode, next.down?.f], [6.02, "am", "6020 kHz"]);
  assert.deepEqual([next.up?.mhz, next.up?.f], [6.04, "6040 kHz"]);
  assert.equal(nextTargets(marks, 6.04, bands).up, null);
  assert.deepEqual(nextTargets(null, 6.03, bands), { down: null, up: null });
});

test("the bar's Next signal asks each running receiver's window, the far ones too", async () => {
  const { askNextMarks, nextTargets, receiverWindows } = await import("../src/radio/steps.ts");
  const receivers = [
    { id: "a", running: true, span_mhz: [5.91, 8.31] },
    { id: "b", running: true, span_mhz: [144.3, 146.7] },
    { id: "c", running: false, span_mhz: [87.5, 89.9] },
  ];
  assert.deepEqual(receiverWindows(receivers), [
    { lo: 5.91, hi: 8.31 },
    { lo: 144.3, hi: 146.7 },
  ]);
  const asked = [];
  const marksIn = {
    5.91: [{ id: 1, freq_hz: 6020000, kind: "am", state: "here", held_by: ["a"] }],
    144.3: [{ id: 2, freq_hz: 145500000, kind: "narrow", state: "here", held_by: ["b"] }],
  };
  const get = async (path, query) => {
    asked.push(query ? `${path} ${query.lo}-${query.hi}` : path);
    return path === "/api/v1/receivers"
      ? { devices: receivers }
      : { marks: marksIn[query.lo] ?? [] };
  };
  const marks = await askNextMarks(get);
  assert.deepEqual(asked, [
    "/api/v1/receivers",
    "/api/v1/radio/marks 5.91-8.31",
    "/api/v1/radio/marks 144.3-146.7",
  ]);
  const next = nextTargets(marks, 6.03, []);
  assert.equal(next.down?.mhz, 6.02);
  assert.equal(next.up?.mhz, 145.5);
});
