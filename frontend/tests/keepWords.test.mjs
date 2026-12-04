// The one Keep: where a station comes from, what it sends for its sound, and its sentences.
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import {
  isHls,
  keepMissing,
  keepSays,
  keptOnAir,
  kindOf,
  moveWords,
  retuneAsk,
  siteOf,
  streamFields,
  whereWords,
} from "../src/shell/keepWords.ts";
import { refused } from "../src/manage/refusals.ts";

const mark = {
  mhz: 156.8,
  mode: "nfm",
  privacy: "utility",
  band: "Ships",
  device: "any",
  cover: "b",
  asks: "I may listen to aircraft and ship radio where I am, and I take responsibility for doing so.",
};

test("each source is told apart by its key", () => {
  assert.equal(kindOf({ trial: "trial.0a1b2c3d" }), "trial");
  assert.equal(kindOf({ address: "https://radio.example/live.mp3" }), "address");
  assert.equal(
    kindOf({
      follow: { url: "http://other.local:8765", station: "talk", name: "Talk", node: "other" },
    }),
    "follow",
  );
  assert.equal(kindOf({ mark }), "mark");
});

test("an HLS address is told by its ending, and sent as one", () => {
  assert.equal(isHls("https://radio.example/live/index.m3u8"), true);
  assert.equal(isHls("https://radio.example/live.m3u8?token=1"), true);
  assert.equal(isHls("https://radio.example/live.mp3"), false);
  assert.deepEqual(streamFields(" https://radio.example/a.m3u8 "), {
    stream_hls: "https://radio.example/a.m3u8",
  });
  assert.deepEqual(streamFields("https://radio.example/a.mp3"), {
    stream: "https://radio.example/a.mp3",
  });
  // The probe's word wins over the ending.
  assert.deepEqual(streamFields("https://radio.example/a", true), {
    stream_hls: "https://radio.example/a",
  });
  assert.deepEqual(streamFields("https://radio.example/a.m3u8", false), {
    stream: "https://radio.example/a.m3u8",
  });
});

test("a stream's site, without www.", () => {
  assert.equal(siteOf("https://www.radio.example:8000/live.mp3"), "radio.example:8000");
  assert.equal(siteOf("not an address"), "not an address");
  assert.equal(siteOf(null), "");
});

test("where it comes from, in the dialog's line", () => {
  assert.equal(
    whereWords({ address: "https://www.radio.example/live.mp3" }),
    "On the internet · radio.example",
  );
  assert.equal(whereWords({ trial: "trial.0a1b2c3d" }), "On the internet");
  assert.equal(
    whereWords({ follow: { url: "x", station: "talk", name: "Talk", node: "kitchen" } }),
    "From another Wavescribe · kitchen",
  );
  assert.equal(whereWords({ mark }, "156.8"), "On the air · 156.8 MHz · Ships");
  assert.equal(whereWords({ mark: { ...mark, band: null } }, "156.8"), "On the air · 156.8 MHz");
});

test("the tick's sentence is the server's, as the mark carries it or the server names it when it asks", () => {
  const dialog = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  assert.match(
    dialog,
    /const \[says, setSays\] = useState<string \| null>\(mark\?\.asks \?\? null\),\s+tick = !!says;/,
  );
  assert.match(
    dialog,
    /if \(no\.code === "acknowledge"\) \{[\s\S]*?setAsksKind\([^;]*\);\s+setSays\(no\.says \?\? says\);\s+setOk\(false\);\s+setTrouble\(no\.text\);\s+\}/,
  );
  assert.match(
    dialog,
    /<ListenTick\s+id="keep-tick"\s+says=\{says \?\? ""\}\s+warning=\{kindWarning\(S\.kindNames, mark\.privacy\)\}\s+checked=\{ok\}\s+onChange=\{setOk\}\s+\/>/,
    "the one tick everywhere: Radio's listen tick on components/ui's NeedTick",
  );
  assert.doesNotMatch(dialog, /<Check checked=\{ok\}/, "no checkbox of its own");
  assert.doesNotMatch(dialog, /I may receive|tickWords/);
});

test("kept on the air: one line, whether its text starts now or it waits for a receiver", () => {
  // a receiver writes it now: the one the answer names, moved there or not, or the view's writer
  assert.equal(
    keptOnAir({
      id: "s1",
      name: "Channel 16",
      receiver: { id: "c", center_mhz: 156.5, moved: true },
    }),
    "Added. Text starts now.",
  );
  assert.equal(
    keptOnAir({
      id: "s1",
      name: "Channel 16",
      receiver: { id: "b", center_mhz: 156.5, moved: false },
    }),
    "Added. Text starts now.",
  );
  assert.equal(
    keptOnAir({ id: "s1", name: "Channel 16", receiver: "any", written_by: "a" }),
    "Added. Text starts now.",
  );
  // none writes it yet: it waits, and starts once a receiver is there
  assert.equal(
    keptOnAir({ id: "s1", name: "Channel 16", receiver: null }),
    "Added. It's written whenever a receiver is there.",
  );
  assert.equal(
    keptOnAir({ id: "s1", name: "Channel 16", receiver: "any", written_by: null }),
    "Added. It's written whenever a receiver is there.",
  );
  // the station view's own receiver (the one it was given) isn't who writes it
  assert.equal(
    keptOnAir({ id: "s1", name: "Channel 16", receiver: "b" }),
    "Added. It's written whenever a receiver is there.",
  );
  for (const st of [{ receiver: null }, { receiver: { id: "b", center_mhz: 1, moved: false } }]) {
    assert.doesNotMatch(
      keptOnAir({ id: "s1", name: "x", ...st }),
      /Terminal|wasn't added|out_of_reach/,
    );
  }
});

test("kept for its sound only: nothing written down", () => {
  assert.equal(
    keptOnAir({ id: "s1", name: "Valley FM", receiver: "any" }, true),
    "Added Valley FM, sound only. Nothing is written down.",
  );
  assert.equal(
    keptOnAir(
      { id: "s1", name: "Valley FM", receiver: { id: "a", center_mhz: 94, moved: true } },
      true,
    ),
    "Added Valley FM, sound only: receiver A went there. Nothing is written down.",
  );
});

test("the answer to a receiver's move names what it stops", () => {
  assert.equal(moveWords([]), "Move it and add it");
  assert.equal(moveWords(["Valley FM"]), "Stop Valley FM and add it");
  assert.equal(
    moveWords(["Valley FM", "Harbour Talk", "Ridge Radio"]),
    "Stop Valley FM, Harbour Talk and Ridge Radio and add it",
  );
});

// Keep is never greyed out for want of an answer: what it still needs is said where it is asked.
const none = { name: false, lang: false, into: false, tick: false, receiver: false };

test("with every question answered, Keep needs nothing", () => {
  assert.deepEqual(keepMissing(none), []);
});

test("the home's languages, never chosen: Keep says to choose one, or None, at that question", () => {
  assert.deepEqual(keepMissing({ ...none, into: true }), [
    { id: "keep-into", say: "Choose a language to translate into, or None." },
  ]);
});

test("several unanswered: in the order the dialog asks them, the first is where Keep goes", () => {
  const all = keepMissing({ name: true, lang: true, into: true, tick: true, receiver: true });
  assert.deepEqual(
    all.map((n) => n.id),
    ["keep-name", "keep-lang", "keep-into", "keep-tick", "keep-rx"],
  );
  for (const n of all) assert.match(n.say, /^[A-Z].*\.$/, "each says in words what it needs");
});

test("Add as a station: its own button is never disabled: what it waits for is said instead", () => {
  const src = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  const button = src.slice(
    src.search(/<ActButton\s+type="submit"/),
    src.lastIndexOf("Add as a station"),
  );
  assert.ok(button.length > 0);
  assert.doesNotMatch(button, /disabled=/);
});

// Keep says its answer back before its button, so what looks chosen and what is chosen can't differ.
const says = (o) =>
  keepSays({
    does: "translate",
    follow: false,
    spoken: "European Spanish",
    detect: false,
    into: [],
    none: false,
    ...o,
  });

test("nothing chosen to translate into yet: it says so, rather than seeming translated", () => {
  assert.equal(
    says({}),
    "Once added: written down in European Spanish. Nothing is chosen to translate into yet.",
  );
});

test("chosen: written down and translated into what was chosen, by name", () => {
  assert.equal(
    says({ into: ["English"] }),
    "Once added: written down in European Spanish, and translated into English.",
  );
  assert.equal(
    says({ into: ["English", "Ukrainian", "French"] }),
    "Once added: written down in European Spanish, and translated into English, Ukrainian and French.",
  );
});

test("None, sound only, a language not given, or detected: each said as it is", () => {
  assert.equal(
    says({ does: "transcribe", none: true }),
    "Once added: written down in European Spanish, not translated.",
  );
  assert.equal(says({ does: "listen" }), "Once added: sound only, nothing is written down.");
  assert.equal(
    says({ spoken: "", into: ["English"] }),
    "Once added: written down once you give the language spoken, and translated into English.",
  );
  assert.equal(
    says({ detect: true, spoken: "", does: "transcribe" }),
    "Once added: written down in whichever language is spoken, not translated.",
  );
  assert.equal(says({ follow: true }), "Once added: its text comes from the other Wavescribe.");
});

test("a suggested language is never drawn as a chosen one", () => {
  const ui = readFileSync(new URL("../src/components/ui.tsx", import.meta.url), "utf8");
  const chips = ui.slice(
    ui.indexOf("export function LangChips"),
    ui.indexOf("/** A titled region"),
  );
  assert.match(chips, /chip chip-chosen/);
  assert.match(chips, /chip-offers/);
  assert.match(chips, /Suggested/);
  assert.ok(
    chips.indexOf("chip-offers") > chips.indexOf("chips-edit"),
    "suggestions sit outside the box of chosen ones",
  );
});

test("Keep leads with the use; Priority, an enthusiast's setting, is folded under Details", () => {
  const src = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  const fold = src.indexOf('<Fold id="keep-details"');
  assert.ok(
    fold > 0 && src.indexOf('id="keep-prio"') > fold,
    "Transcribe first when busy is inside the Details fold",
  );
});

// Keep on what the hand tuner has tuned: a station made wider may be of another kind than the tuned
// one, and the server refuses it with `acknowledge` while that kind isn't confirmed. The dialog
// then shows the server's sentence to tick, and the next try carries the tick, as Keep on a
// frequency does.
test("from the hand tuner, refused for another kind: the sentence shows unticked, and ticked, that kind is confirmed by its own call before the next try", () => {
  const says = "I may receive this kind of radio here.";
  const no = refused("Confirm that kind first.", { code: "acknowledge", privacy: "utility", says });
  assert.equal(no.code, "acknowledge");
  assert.equal(no.says, says);
  const src = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  assert.match(
    src,
    /if \(no\.code === "acknowledge"\) \{[\s\S]*?const kind = d\?\.kind \?\? d\?\.privacy;\s*setAsksKind\(typeof kind === "string" \? kind : null\);\s*setSays\(no\.says \?\? says\);\s*setOk\(false\);/,
  );
  assert.match(src, /tick = !!says;/);
  assert.match(
    src,
    /\{mark && tick && \([\s\S]*?<ListenTick[\s\S]*?checked=\{ok\}\s*onChange=\{setOk\}/,
  );
  // ticked: the kind the server named, else the mark's, is confirmed first; making the station
  // never confirms it (no `acknowledge` in what is sent)
  assert.match(src, /await confirmKind\(asksKind \?\? mark\.privacy, "listen"\);/);
  assert.match(src, /if \(!mark \|\| !tick \|\| !ok\) return;/);
  assert.match(src, /await confirmTicked\(\);\s*if \(mark\?\.live\) \{/);
  const live = src.match(
    /v1\("POST", "\/api\/v1\/radio\/hand\/\{id\}\/station", \{([\s\S]*?)\}\)\)/,
  );
  assert.ok(live, "the hand tuner's branch makes its station");
  const tune = src.match(/v1\("POST", "\/api\/v1\/radio\/tune", \{([\s\S]*?)\}\)\)/);
  assert.ok(tune, "Keep on a frequency tunes through /api/v1/radio/tune");
  assert.doesNotMatch(src, /acknowledge:/);
});

test("from the hand tuner, a gain the other stations would take: asked in the server's sentence, the yes adds with retune, and the answer's gain_words follow the added line", async () => {
  const { keptToast, gainWords } = await import("../src/manage/added.ts");
  const said =
    "This was heard at 20.7 dB, and Receiver A runs at 29.7 dB. Adding it sets Receiver A to 20.7 dB, and Valley FM and Harbour Talk run at that gain too.";
  const no = refused(said, {
    code: "retune",
    holders: ["Valley FM"],
    center_mhz: 92,
    unfit: [],
    gain_db: 20.7,
    gain_stations: [
      { id: "valley", name: "Valley FM", running: true },
      { id: "harbour", name: "Harbour Talk", running: false },
      { id: 3, name: "bad row" },
    ],
  });
  assert.equal(no.gainDb, 20.7);
  assert.deepEqual(no.gainStations, [
    { id: "valley", name: "Valley FM", running: true },
    { id: "harbour", name: "Harbour Talk", running: false },
  ]);
  // The 409: the server's sentence as it is, and the yes adds it, stopping nothing.
  const ask = retuneAsk(no, false);
  assert.deepEqual(ask, { question: said, stops: ["Valley FM"], yes: "Add as a station" });
  // The yes sends retune: asked no more, whatever the answer.
  assert.equal(retuneAsk(no, true), null);
  // A move's question keeps its own yes, even when the gain rides along in its sentence.
  const move = refused("Receiver A moves. Receiver A also takes 20.7 dB.", {
    code: "retune",
    holders: ["Valley FM"],
    gain_db: 20.7,
  });
  assert.equal(move.gainStations, null);
  assert.equal(retuneAsk(move, false).yes, moveWords(["Valley FM"]));
  // gain_stations given but empty (the caller isn't given their kinds) is still the gain question
  const hidden = refused(said, { code: "retune", holders: [], gain_db: 20.7, gain_stations: [] });
  assert.deepEqual(hidden.gainStations, []);
  assert.equal(retuneAsk(hidden, false).yes, "Add as a station");
  assert.equal(retuneAsk(refused("No.", { code: "busy", holders: ["X"] }), false), null);
  // The answer after the yes: the gain taken, in the server's words, after "added".
  const words =
    "Receiver A now runs at 20.7 dB, the gain this was heard at, and Valley FM and Harbour Talk run at it too.";
  const made = {
    name: "Coast 1",
    note: null,
    receiver: { id: "a", gain_db: 20.7, gain_words: words },
  };
  assert.equal(gainWords(made), words);
  assert.equal(
    keptToast(made, { text: "Coast 1 added", bad: false }).text,
    `Coast 1 added. ${words}`,
  );
  assert.equal(gainWords({ receiver: { id: "a" } }), null);
  assert.equal(keptToast({ name: "X" }, { text: "X added", bad: false }).text, "X added");
});
