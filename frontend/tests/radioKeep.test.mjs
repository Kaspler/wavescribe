// Keep from Radio through the one Keep (shell/keep.ts): what it is given for a frequency on the
// air (radio/keepMark.ts), what its toast says once kept, and that the panel, its Caught tab, the
// narrow list and the bar all keep that way and no longer keep by themselves. Made-up names only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { elements, inside, page, render, text } from "./render.mjs";

const { keepMark, keepOffered, keptSaying, KEEP_PLAYING } =
  await import("../src/radio/keepMark.ts");
const { policiesOf } = await import("../src/radio/words.ts");
const { K, confirmationsWith } = await import("./kindTable.mjs");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
// the policies as the radio view gives them, the server's table folded in (aircraft and ship
// radio here kept 30 days, with its sound)
const raw = { ...K.policies, utility: { ...K.policies.utility, text_days: 30, audio: true } };
const policies = policiesOf(raw, confirmationsWith());
const retention = { text_days: 365, audio_days: 7, recording: true };
const at = (more = {}) => ({
  mhz: 156.8,
  mode: "nfm",
  cls: "utility",
  band: "Boats and ports",
  name: "Example Harbour",
  cover: "b",
  free: null,
  movable: null,
  policies,
  retention,
  ...more,
});

test("a frequency a receiver covers: written by whichever covers it, B as the fallback; the tick in the server's words", () => {
  assert.deepEqual(keepMark(at()), {
    mhz: 156.8,
    mode: "nfm",
    name: "Example Harbour",
    privacy: "utility",
    band: "Boats and ports",
    device: "any",
    cover: "b",
    asks: K.says.utility.listen,
    kept: "Once added: text kept 30 days · sound kept 7 days",
    note: "Written while B covers it.",
  });
});

test("on a band where voice is single sideband, Keep says the band's note above Add as a station, listening only first; text can still be chosen", () => {
  // the server's note for 20 m (bandplan.SSB_NOTE), as the band carries it
  const note =
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled hiss, not words.";
  assert.equal(keepMark(at({ voice: note })).voice, note);
  assert.equal("voice" in keepMark(at()), false);
  assert.equal("voice" in keepMark(at({ voice: null })), false);
  // the band's note on a detected language (auto_note, below 30 MHz) rides on the mark the same way
  const auto =
    "With the language left to be detected, noise can come out as words that weren't said.";
  assert.equal(keepMark(at({ auto })).auto, auto);
  assert.equal("auto" in keepMark(at({ auto: null })), false);
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  // both screens give Keep the band's own note
  for (const f of ["radio/Panel.tsx", "radio/List.tsx"])
    assert.match(
      src(f),
      /band: band \? bandLabel\(band\) : null,\s+voice: band\?\.note \?\? null,/,
      f,
    );
  const keep = src("shell/KeepDialog.tsx");
  // listening only is where it starts; the same choice of what it does stays open
  assert.match(keep, /useState<string>\(mark\?\.voice \? "listen" : startMode\(home\)\)/);
  // the note sits above what Keep will do and its button
  assert.ok(
    keep.indexOf('<p className="m-hint keep-voice">{mark.voice}</p>') <
      keep.indexOf('<p className="keep-says"'),
  );
  assert.ok(keep.indexOf('<p className="keep-says"') < keep.lastIndexOf("Add as a station\n"));
});

test("none covering it: a free receiver goes there, else one that may move; none at all, nothing to keep", () => {
  assert.equal(keepMark(at({ cover: null, free: "c" })).device, "c");
  assert.equal(keepMark(at({ cover: null, free: "c" })).note, "C goes there to write it.");
  // while it plays here, Keep says what it changes: the writing, not the sound
  assert.equal(
    KEEP_PLAYING,
    "Adding it as a station writes it down from now on; the sound goes on.",
  );
  assert.equal(keepMark(at({ playing: true })).note, KEEP_PLAYING);
  assert.match(keepMark(at({ playing: false })).note, /goes there to write it\.$|^Written while/);
  assert.equal(keepMark(at({ cover: null, movable: "a" })).device, "a");
  assert.equal(keepMark(at({ cover: null })), null);
  // offered all the same, so the page can say no receiver can take it now
  assert.equal(keepOffered(at({ cover: null })), true);
});

test("walkie-talkies behind their own tick; never digital radio, never off every known band; no tick where the kind asks none", () => {
  // Add is offered for walkie-talkies too, the server's sentence as the tick (never ticked here)
  const walkie = keepMark(at({ cls: "private", band: "Walkie-talkies" }));
  assert.equal(walkie.asks, K.says.private.listen);
  assert.equal(walkie.kept, "Shown live · nothing kept");
  assert.equal(keepOffered(at({ cls: "private" })), true);
  // digital radio: a fact rules it out, so no Add at all
  assert.equal(keepMark(at({ cls: "digital" })), null);
  assert.equal(keepOffered(at({ cls: "digital" })), false);
  assert.equal(keepMark(at({ band: null })), null);
  assert.equal(keepMark(at({ cls: "amateur", band: "Amateurs 2 m" })).asks, null);
  // listening to it confirmed: Keep asks nothing again
  assert.equal(
    keepMark(at({ policies: policiesOf(raw, confirmationsWith(["utility"])) })).asks,
    null,
  );
  assert.equal(
    keepMark(at({ cls: "private", policies: policiesOf(raw, confirmationsWith(["private"])) }))
      .asks,
    null,
  );
  assert.equal(keepMark(at({ name: "" })).name, null);
});

test("once kept: Keep's one line, then where a receiver went and what it left waiting, in the screen's own words", () => {
  const kept = [
    { id: "valley", name: "Valley FM", waiting_on: "a" },
    { id: "talk", name: "Harbour Talk", waiting_on: null },
  ];
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: null }, [], kept),
    "Added. It's written whenever a receiver is there.",
  );
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: "b" }, [], kept),
    "Added. It's written whenever a receiver is there.",
  );
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: "any", written_by: "b" }, [], kept),
    "Added. Text starts now.",
  );
  assert.equal(
    keptSaying(
      { id: "x", name: "Example Harbour", receiver: { id: "c", center_mhz: 156.8, moved: false } },
      [],
      kept,
    ),
    "Added. Text starts now.",
  );
  assert.equal(
    keptSaying(
      {
        id: "x",
        name: "Example Harbour",
        receiver: { id: "c", center_mhz: 156.8, moved: true },
        waiting: ["valley", "talk"],
      },
      [{ id: "c", covering: { for: "a" } }],
      kept,
    ),
    "Added. Text starts now. Receiver C went there to write it. Valley FM and Harbour Talk wait for A.",
  );
});

test('the bar\'s Add sends the receiver lent where it plays (to Hear it, or to be looked at there), never "any"', () => {
  const np = src("components/NowPlaying.tsx");
  assert.match(np, /const lent = await lentHere\(e\);/);
  assert.match(np, /cover: e\.receiver,\s+lent,\s+free: null,\s+movable: null,/);
  // Hear it's own loan, else the radio view's word on that receiver now
  assert.match(np, /if \(e\.loan\?\.receiver === rx\) return rx;/);
  assert.match(np, /return v\.receivers\?\.some\(\(r\) => r\.id === rx && r\.loan\) \? rx : null;/);
  const lent = keepMark(at({ cover: "b", lent: "b" }));
  assert.deepEqual([lent.device, lent.cover], ["b", "b"]);
  assert.equal(keepMark(at({ cover: "b" })).device, "any");
});

test("every Keep on Radio is the one Keep; none keeps by itself any more", () => {
  for (const f of ["radio/Panel.tsx", "radio/List.tsx", "components/NowPlaying.tsx"]) {
    const s = src(f);
    assert.match(s, /openKeep\(\s*\{ mark \},\s+\{/, f);
    assert.match(s, /keepMark\(/, f);
    assert.doesNotMatch(s, /keepStation\(|"\/radio\/tune"|Keep anyway/, f);
  }
  // once kept, the focus goes where the kept thing now is, after the dialog gives it back
  assert.match(
    src("radio/Panel.tsx"),
    /focusAfterKeep\(\(\) => document\.querySelector<HTMLElement>\("\.rd-panel \.rd-bhead h2"\)\)/,
  );
  assert.match(
    src("radio/List.tsx"),
    /focusAfterKeep\(\(\) =>\s+document\.querySelector<HTMLElement>\("#rd-sv-at a, #rd-sv-at button"\),?\s*\)/,
  );
  assert.match(
    src("components/NowPlaying.tsx"),
    /focusAfterKeep\(\(\) => document\.querySelector<HTMLElement>\("\.np"\)\)/,
  );
  assert.match(
    src("radio/keepMark.ts"),
    /requestAnimationFrame\(\(\) => requestAnimationFrame\(\(\) => find\(\)\?\.focus\(\)\)\)/,
  );
  // the panel's own tick is Hear it's alone now: the dialog asks Keep's
  assert.match(src("radio/Panel.tsx"), /const asks = hearTick;/);
});

test("a name the person noted shows in Selected and the narrow list, of any kind (a person's own name is always shown), and goes into the mark", () => {
  const p = src("radio/Panel.tsx"),
    l = src("radio/List.tsx");
  assert.match(
    p,
    /const name = k\?\.name \|\| \(h && heardName\(h\)\) \|\| m\?\.name \|\| p\.noted\?\.\(p\.mhz\) \|\| null;/,
  );
  assert.match(
    l,
    /const name = k\?\.name \|\| \(h && heardName\(h\)\) \|\| m\?\.name \|\| at\.noted\(mhz\) \|\| null;/,
  );
  assert.match(p, /factsAt\(q, s\.mhz, s\.mode, s\.privacy, band \?\? null, s\.name \|\| null\)/);
  assert.match(l, /factsOf\(s\.mhz, s\.mode, s\.privacy, band \?\? null, s\.name \|\| null\)/);
});

test("the noted name of a frequency: within a channel's width, a blank one is none", () => {
  assert.match(
    src("radio/CaughtList.tsx"),
    /Math\.abs\(x\.freq_hz \/ 1e6 - mhz\) <= 0\.003 && x\.name\?\.trim\(\)/,
  );
});

test("Keep leads with the use; Priority, an enthusiast's setting, is folded under Details", async () => {
  const { KeepDetails } = await page("shell/KeepDetails.tsx");
  const value = (v) => [v, () => {}];
  const props = { prio: value("5"), mode: value(""), device: value(""), told: false, changed() {} };
  const html = render(KeepDetails, { ...props, does: "transcribe" });
  const fold = html.indexOf('class="fold keep-details"');
  assert.ok(
    fold >= 0 && html.indexOf('id="keep-prio"') > fold,
    "Transcribe first when busy is inside the Details fold",
  );
  assert.equal(render(KeepDetails, { ...props, does: "listen" }), "", "nothing to fold");
});

// A radio of your own, added in the one Keep (shell/OwnRadio.tsx): made-up inputs, as GET
// /api/v1/inputs lists them, and test answers as POST /api/v1/inputs/{id}/test gives them.
const W = await import("../src/lib/inputs.ts");
const SAYS = { room: "The server's room sentence.", cable: "The server's cable sentence." };
const { HERE } = await page("shell/OwnRadio.tsx");
Object.assign(HERE, { here: true, says: SAYS });
const INS = [
  {
    id: "line-in",
    key: "k1",
    name: "USB Audio Line In",
    via: "cable",
    cable: "line",
    transport: "usb",
    station: null,
  },
  {
    id: "usb-audio-device",
    key: "k2",
    name: "USB Audio Device",
    via: "microphone",
    cable: "yours",
    transport: "usb",
    station: null,
  },
  {
    id: "built-in-microphone",
    key: "k3",
    name: "Built-in Microphone",
    via: "microphone",
    cable: "admin",
    transport: "builtin",
    station: null,
  },
  {
    id: "desk",
    key: "k4",
    name: "Desk Input",
    via: "cable",
    cable: "line",
    transport: "usb",
    station: "attic",
  },
];
const answer = (level, more = {}) => ({
  id: "line-in",
  name: "USB Audio Line In",
  via: "cable",
  level,
  level_db: { silent: -80, low: -48, good: -21.5, loud: -2 }[level],
  says: `The server's ${level} sentence.`,
  heard_s: 10,
  ...more,
});
/** The form's own radio as the hook gives it, with `over`. */
const own = (over = {}) => {
  const picked = over.picked ?? null;
  const saysCable = over.saysCable ?? false;
  return {
    list: INS,
    error: null,
    look: async () => {},
    picked,
    pick() {},
    saysCable,
    setSaysCable() {},
    via: picked ? W.addedVia(picked, saysCable) : null,
    kind: "broadcast",
    setKind() {},
    kinds: [
      ["broadcast", "Broadcast radio"],
      ["private", "Private radio"],
    ],
    tick: null,
    untick: false,
    test: { at: "none" },
    runTest: async () => {},
    body: () => ({}),
    added: () => false,
    made: null,
    ...over,
  };
};

test("a radio of your own: each input by its name with how it is guessed to come in; one heard already is named by its station", async () => {
  const { OwnRadioPart } = await page("shell/OwnRadio.tsx");
  const html = render(OwnRadioPart, { own: own(), missing: [], told: false });
  assert.deepEqual(
    inside(html, "span", "own-in-name").map(text),
    INS.map((i) => i.name),
  );
  assert.deepEqual(inside(html, "span", "own-in-via").map(text), [
    "a cable",
    "the microphone",
    "the microphone",
    "heard by attic",
  ]);
  const radios = elements(html, "input").filter((e) => e.type === "radio");
  assert.equal(radios.filter((r) => "checked" in r).length, 0, "none chosen for the person");
  assert.deepEqual(
    radios.map((r) => "disabled" in r),
    [false, false, false, true],
    "one input is one station",
  );
  assert.ok(text(html).includes(W.SCANNER_HINT), "the kind's hint for a scanner");
});

test("an unsure input offers its cable unticked, with the room line until it is ticked; a line input says how a cable plugs in", async () => {
  const { OwnRadioPart } = await page("shell/OwnRadio.tsx");
  const draw = (o) => render(OwnRadioPart, { own: own(o), missing: [], told: false });
  const unsure = draw({ picked: INS[1] });
  const box = elements(unsure, "input").find((e) => e.type === "checkbox");
  assert.ok(box && !("checked" in box), "never ticked for them");
  assert.ok(text(unsure).includes("This is a cable from a radio"));
  assert.ok(text(unsure).includes(SAYS.room), "taken as the microphone until said");
  const said = draw({ picked: INS[1], saysCable: true });
  assert.ok(!text(said).includes(SAYS.room) && text(said).includes(W.CABLE_HOW));
  const line = draw({ picked: INS[0] });
  assert.ok(text(line).includes(W.CABLE_HOW) && !text(line).includes("This is a cable"));
});

test("a kind that asks first brings its own tick under the kind, unticked, in the server's words; Add then needs it", async () => {
  const { OwnRadioPart, kindsToAdd } = await page("shell/OwnRadio.tsx");
  const says = K.says.private.listen;
  const tick = { says, warning: "Check your local law.", ok: false, setOk() {} };
  const { keepMissing } = await import("../src/shell/keepWords.ts");
  const need = keepMissing({ name: false, lang: false, into: false, tick: true, receiver: false });
  const html = render(OwnRadioPart, {
    own: own({ kind: "private", tick, untick: true }),
    missing: need,
    told: true,
  });
  const box = elements(html, "input").find((e) => e.type === "checkbox");
  assert.ok(box && !("checked" in box), "never ticked for them");
  assert.ok(text(html).includes(says) && text(html).includes("Check your local law."));
  assert.equal(elements(html, "div").find((e) => e["data-need"])?.["data-need"], "keep-tick");
  const kinds = kindsToAdd(confirmationsWith().kind_rules);
  assert.ok(kinds.includes("broadcast") && kinds.includes("private"), "private, behind its tick");
  assert.ok(!kinds.includes("digital"), "no decoder: never a kind to add");
  assert.deepEqual(kindsToAdd(null), ["broadcast"]);
});

test("one that sounds like a microphone is added as one, the room said, and offers no cable before it is added", async () => {
  const { OwnRadioPart } = await page("shell/OwnRadio.tsx");
  const html = render(OwnRadioPart, { own: own({ picked: INS[2] }), missing: [], told: false });
  assert.ok(text(html).includes(W.SOUNDS_LIKE_MIC) && text(html).includes(SAYS.room));
  assert.equal(elements(html, "input").filter((e) => e.type === "checkbox").length, 0);
  assert.equal(W.addedVia(INS[2], true), "microphone", "whatever the form says");
  assert.equal(W.addedVia(INS[1], true), "cable");
  assert.equal(W.addedVia(INS[1], false), "microphone");
  assert.equal(W.addedVia(INS[0], false), "cable");
});

test("with no input chosen, Add says what it needs at the list, and Test the sound points there too", async () => {
  const { keepMissing } = await import("../src/shell/keepWords.ts");
  const need = keepMissing({
    input: true,
    name: false,
    lang: false,
    into: false,
    tick: false,
    receiver: false,
  });
  assert.deepEqual(need, [
    { id: "keep-input", say: "Choose the input its sound comes in through." },
  ]);
  const { OwnRadioPart } = await page("shell/OwnRadio.tsx");
  const html = render(OwnRadioPart, { own: own(), missing: need, told: true });
  const set = elements(html, "fieldset")[0];
  assert.equal(set["data-need"], "keep-input");
  assert.ok(text(html).includes(need[0].say));
});

test("Test the sound, never in Add's way: Not tested yet until a test, then Test again", async () => {
  const { TestButton } = await page("shell/OwnRadio.tsx");
  const before = render(TestButton, { own: own({ picked: INS[0] }), onNeed() {} });
  assert.deepEqual(inside(before, "button").map(text), ["Test the sound"]);
  assert.ok(text(before).includes(W.NOT_TESTED));
  const after = render(TestButton, {
    own: own({ picked: INS[0], test: { at: "done", answer: answer("good") } }),
    onNeed() {},
  });
  assert.deepEqual(inside(after, "button").map(text), ["Test again"]);
  assert.ok(!text(after).includes(W.NOT_TESTED));
});

test("the test's four levels, each in a word, the server's sentence and what to do; Good needs nothing", async () => {
  const { TestResult } = await page("shell/OwnRadio.tsx");
  const seen = {};
  for (const level of ["silent", "low", "good", "loud"]) {
    const html = render(TestResult, {
      own: own({ picked: INS[0], test: { at: "done", answer: answer(level) } }),
    });
    assert.equal(elements(html, "div")[0].class, `own-test is-${level}`);
    assert.equal(text(inside(html, "b")[0]), W.LEVEL_TITLE[level]);
    assert.ok(text(html).includes(`The server's ${level} sentence.`), level);
    assert.ok(text(html).includes("10 s"));
    seen[level] = W.levelFix(level, "cable");
    if (seen[level]) assert.ok(text(html).includes(seen[level]), level);
  }
  assert.deepEqual(Object.values(W.LEVEL_TITLE), ["Silent", "Too low", "Good", "Too loud"]);
  assert.equal(seen.good, null);
  assert.match(seen.silent, /headphone socket/);
  assert.match(W.levelFix("silent", "microphone"), /near the microphone/);
  assert.equal(W.onScale(-21.5).toFixed(3), "0.642");
  assert.equal(W.onScale(null), 0);
});

test("what the test heard: its words where the server gives them, else the server's sentence, else the level only", async () => {
  const { TestResult } = await page("shell/OwnRadio.tsx");
  const draw = (heard) =>
    render(TestResult, {
      own: own({
        picked: INS[0],
        test: { at: "done", answer: answer("good", heard ? { heard } : {}) },
      }),
    });
  const words = draw({ state: "words", language: "es", words: "…y ahora el tiempo…", says: null });
  assert.deepEqual(inside(words, "p", "own-words").map(text), ["…y ahora el tiempo…"]);
  assert.equal(elements(words, "p").find((p) => p.class === "own-words").lang, "es");
  assert.ok(text(words).includes(W.HEARD_CAPTION));
  const busy = draw({
    state: "busy",
    language: "es",
    words: null,
    says: "The server's busy sentence.",
  });
  assert.ok(
    text(busy).includes("The server's busy sentence.") && !text(busy).includes(W.HEARD_CAPTION),
  );
  assert.equal(inside(draw(null), "p", "own-words").length, 0);
});

test("the form's test sends its chosen language; a station's row sends none", () => {
  assert.deepEqual(W.testRequest("line-in", "es"), {
    params: { id: "line-in" },
    body: { language: "es" },
  });
  assert.equal(W.testRequest("line-in", "auto").body, undefined, "left to be told apart");
  assert.equal(W.testRequest("line-in", " ").body, undefined);
  assert.equal(W.testRequest("line-in").body, undefined, "a row: the station's own");
});

test("a language the server can't read: its sentence, and the way to the Language field", async () => {
  const { TestResult } = await page("shell/OwnRadio.tsx");
  const said = "The language isn't one it can read: choose it from the list.";
  const html = render(TestResult, {
    own: own({ picked: INS[0], test: { at: "refused", text: said, field: "language" } }),
  });
  assert.ok(text(html).includes(said));
  assert.deepEqual(inside(html, "button").map(text), ["Change the language"]);
  const other = render(TestResult, {
    own: own({ picked: INS[0], test: { at: "refused", text: said } }),
  });
  assert.equal(inside(other, "button").length, 0);
});

test("while it listens it says so; a refusal says the server's sentence", async () => {
  const { TestResult } = await page("shell/OwnRadio.tsx");
  const running = render(TestResult, { own: own({ picked: INS[2], test: { at: "running" } }) });
  assert.equal(text(running), W.TESTING);
  const said = "Answer the Mac's question about the microphone.";
  const refused = render(TestResult, {
    own: own({ picked: INS[2], test: { at: "refused", text: said } }),
  });
  assert.equal(text(refused), said);
  assert.equal(elements(refused, "div")[0].role, "alert");
});

test("added as a microphone though it may be a cable: the admin's own step after, unticked, saying what it means", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const was = S.canControl;
  t.after(() => {
    S.canControl = was;
    HERE.here = true;
  });
  const { CountAsCable } = await page("shell/OwnRadio.tsx");
  const made = { id: "microphone", name: "Microphone" };
  HERE.here = true;
  const html = render(CountAsCable, { st: made });
  assert.ok(text(html).includes("Microphone added, as a microphone."));
  const box = elements(html, "input").find((e) => e.type === "checkbox");
  assert.ok(box && !("checked" in box), "never ticked for them");
  assert.ok(text(html).includes(SAYS.cable), "in the server's words");
  assert.deepEqual(inside(html, "button").map(text), [
    "Count it as a cable",
    "Keep it a microphone",
  ]);
  // a control token, or the page from another machine: not an admin here
  S.canControl = true;
  HERE.here = false;
  const there = render(CountAsCable, { st: made });
  assert.match(text(there), /Only an admin, on the Mac Wavescribe runs on/);
  assert.deepEqual(inside(there, "button").map(text), ["Keep it a microphone"]);
});

test("a radio of your own is offered in Radio's Add, beside a USB receiver, and opens the one Keep", async () => {
  const { whereWords } = await import("../src/shell/keepWords.ts");
  assert.equal(whereWords({ input: {} }), "A radio of your own · through this Mac's sound input");
  const { OwnRadioOffer } = await page("radio/AddReceiver.tsx");
  const html = render(OwnRadioOffer, { close() {} });
  assert.deepEqual(inside(html, "button").map(text), [W.OWN_RADIO]);
  assert.ok(text(html).includes(W.OWN_RADIO_WHAT));
});

// Its chip on Radio, beside the receivers (radio/OwnChips.tsx), and the row it opens.
const kitchen = (over = {}) => ({
  id: "kitchen",
  name: "Kitchen radio",
  language: "es",
  translate_to: ["en"],
  priority: 5,
  available: true,
  reason: null,
  running: false,
  asr_model: null,
  transcribe: true,
  kind: "input",
  disabled: false,
  privacy: "broadcast",
  input: { via: "cable", keeps_sound: true },
  ...over,
});

test("its row says what it is now: untested, its last test, live, or why it hears nothing", () => {
  const st = kitchen();
  const untested = W.ownRow(st, null, null);
  assert.equal(untested.says, W.NOT_TESTED_ROW);
  assert.ok(untested.testable && untested.lamp === "off");
  const silent = W.ownRow(st, null, answer("silent"));
  assert.equal(silent.word, "Silent");
  assert.equal(silent.says, "The server's silent sentence.");
  assert.match(silent.fix, /headphone socket/, "the silent line keeps its fix");
  const on = { ...st, running: true };
  const live = W.ownRow(on, { input: { level: "good", level_db: -20, state: null } }, null);
  assert.deepEqual([live.lamp, live.word, live.db, live.testable], ["on", "Now", -20, false]);
  const low = W.ownRow(on, { input: { level: "low", level_db: -50, state: null } }, null);
  assert.equal(low.word, "Too low");
  assert.ok(low.fix && !low.testable, "a running one has no test: its level is live");
  const gone = "The USB sound card is unplugged. Plug it back in; it starts again by itself.";
  const out = W.ownRow(on, { input: { state: "unplugged" }, error: gone }, answer("good"));
  assert.deepEqual([out.lamp, out.says, out.testable], ["trouble", gone, false]);
  const asks = W.ownRow(on, { input: { state: "microphone_ask" }, warning: "Answer it." }, null);
  assert.deepEqual([asks.lamp, asks.says, asks.testable], ["wait", "Answer it.", false]);
  const no = W.ownRow(on, { input: { state: "microphone_refused" }, error: "Refused." }, null);
  assert.deepEqual([no.lamp, no.says, no.testable], ["trouble", "Refused.", false]);
});

test("a chip per radio of your own after the receivers, with its lamp and how it comes in", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const was = S.stations;
  t.after(() => (S.stations = was));
  S.stations = [kitchen(), { ...kitchen({ id: "fm", name: "City FM", kind: "sdr" }), input: null }];
  const { OwnChips } = await page("radio/OwnChips.tsx");
  const html = render(OwnChips, {});
  const chips = elements(html, "button");
  assert.equal(chips.length, 1, "a receiver's station has none");
  assert.equal(chips[0]["aria-expanded"], "false");
  assert.ok(text(html).includes("Kitchen radio") && text(html).includes("by cable"));
  assert.ok(html.includes("lamp-off"));
  const { AddReceiver } = await page("radio/AddReceiver.tsx");
  const bar = render(AddReceiver, { taken: [], plugged: 0, onAdded() {} });
  assert.ok(bar.indexOf("Kitchen radio") < bar.indexOf("Add a receiver"), "before Add");
});

test("its row: stopped, Test the sound, Settings and Start; running, the live level and words", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const was = { c: S.canControl, u: S.utts };
  t.after(() => {
    Object.assign(S, { canControl: was.c, utts: was.u });
    HERE.here = true;
  });
  S.canControl = true;
  const { OwnRowView, ownLine } = await page("radio/OwnChips.tsx");
  const st = kitchen();
  const stopped = render(OwnRowView, { st, row: W.ownRow(st, null, null) });
  assert.deepEqual(inside(stopped, "button").map(text), ["Test the sound", "Settings", "Start"]);
  assert.ok(text(stopped).includes(W.NOT_TESTED_ROW));
  assert.match(ownLine(st), /by cable · translated into English$/);
  assert.match(ownLine(st, "USB sound card"), / · USB sound card · /, "named where it may be");
  S.utts = { kitchen: [{ text: "…y ahora el tiempo…" }] };
  const on = { ...st, running: true };
  const row = W.ownRow(on, { input: { level: "good", level_db: -20, state: null } }, null);
  const running = render(OwnRowView, { st: on, row });
  assert.deepEqual(inside(running, "button").map(text), ["Settings", "Stop"]);
  assert.ok(running.includes("own-scale") && text(running).includes("Now"));
  assert.deepEqual(inside(running, "p", "own-words").map(text), ["…y ahora el tiempo…"]);
  // unplugged: the server's sentence says what to do, and a test would hear nothing
  const gone = "The USB sound card is unplugged. Plug it back in; it starts again by itself.";
  const out = W.ownRow(on, { input: { state: "unplugged" }, error: gone }, null);
  const unplugged = render(OwnRowView, { st: on, row: out });
  assert.deepEqual(inside(unplugged, "button").map(text), ["Settings", "Stop"]);
  assert.ok(text(unplugged).includes(gone));
  // a control token, or the page from another machine: not an admin here, so no test
  HERE.here = false;
  const control = render(OwnRowView, { st, row: W.ownRow(st, null, null) });
  assert.deepEqual(inside(control, "button").map(text), ["Settings", "Start"]);
  S.canControl = false;
  const reader = render(OwnRowView, { st, row: W.ownRow(st, null, null) });
  assert.deepEqual(inside(reader, "button").map(text), ["Settings"], "only a controller acts");
});

// In its station's settings (manage/InputPart.tsx): its kind, then how it comes in.
const viewed = (via, more = {}) => ({
  id: "kitchen",
  name: "Kitchen radio",
  kind: "input",
  privacy: "broadcast",
  input: { via, keeps_sound: via === "cable", leaves: via === "cable" ? null : false },
  ...more,
});

test("a microphone's let-out switch sits under its kind, off, and only an admin here has it", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  t.after(() => (HERE.here = true));
  HERE.here = true;
  const { InputSettings, LET_OUT, ADMIN_ONLY } = await page("manage/InputPart.tsx");
  const draw = (s, listed = null) => render(InputSettings, { s, reload: async () => {}, listed });
  const mic = draw(viewed("microphone"));
  assert.ok(mic.indexOf("Kind of radio") < mic.indexOf(LET_OUT), "under its kind");
  const sw = elements(mic, "input").find((e) => e.role === "switch");
  assert.ok(sw && !("checked" in sw), "never on for them");
  assert.ok(text(mic).includes(SAYS.room), "in the server's words");
  assert.ok(!text(mic).includes(ADMIN_ONLY));
  const on = draw(
    viewed("microphone", { input: { via: "microphone", keeps_sound: false, leaves: true } }),
  );
  assert.ok("checked" in elements(on, "input").find((e) => e.role === "switch"));
  assert.ok(!draw(viewed("cable")).includes(LET_OUT), "a cable follows its kind of radio");
  // a control token, or the page from another machine: not an admin here
  HERE.here = false;
  const there = draw(viewed("microphone"));
  assert.equal(elements(there, "input").filter((e) => e.role === "switch").length, 0);
  assert.ok(
    text(there).includes("What it writes down stays on this Mac.") &&
      text(there).includes(ADMIN_ONLY),
  );
});

test("in its settings: say it is a cable where the person may; the admin's own step where it sounds like a microphone", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  t.after(() => (HERE.here = true));
  HERE.here = true;
  const { InputSettings, COUNTED_CABLE, ADMIN_ONLY } = await page("manage/InputPart.tsx");
  const draw = (s, listed) => render(InputSettings, { s, reload: async () => {}, listed });
  const yours = draw(viewed("microphone"), INS[1]);
  const box = elements(yours, "input").find((e) => e.type === "checkbox" && e.role !== "switch");
  assert.ok(box && !("checked" in box) && text(yours).includes("This is a cable from a radio"));
  const admin = draw(viewed("microphone"), INS[2]);
  assert.ok(text(admin).includes(SAYS.cable) && !text(admin).includes("added, as a microphone"));
  assert.ok(inside(admin, "button").map(text).includes("Count it as a cable"));
  assert.ok(!inside(admin, "button").map(text).includes("Keep it a microphone"));
  const plain = draw(viewed("cable"), INS[0]);
  assert.ok(!text(plain).includes("This is a cable") && !text(plain).includes(SAYS.cable));
  assert.ok(!text(plain).includes(COUNTED_CABLE), "a line input is a cable of its own");
  // counted as a cable by an admin: their own call takes it back
  const counted = draw(viewed("cable"), INS[2]);
  assert.ok(text(counted).includes(COUNTED_CABLE));
  assert.ok(inside(counted, "button").map(text).includes("Count it as a microphone again"));
  HERE.here = false;
  const elsewhere = draw(viewed("cable"), INS[2]);
  assert.ok(!inside(elsewhere, "button").map(text).includes("Count it as a microphone again"));
  assert.ok(text(elsewhere).includes(ADMIN_ONLY));
  const step = draw(viewed("microphone"), INS[2]);
  assert.ok(!inside(step, "button").map(text).includes("Count it as a cable"));
});
