// Radio, as the approved mock-up has it: windows and lanes glide (reduced motion: at once), Page Up
// and Page Down go band by band, a digit starts Go to, ⇧↑ ⇧↓ move what you hear, a pinned receiver
// says why it resists, Look around for me looks where it was told last ("Looking in: … · change"),
// and an achievement shows calmly the moment it is reached. Made-up bands, stations and times only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ACHIEVEMENTS_HOME, NOTE_MS, newlyReached } from "../src/radio/achieved.ts";
import { SETUP_HASH } from "../src/radio/none.ts";
import { startDigit } from "../src/radio/goto.ts";
import { groupNames, lookingIn } from "../src/radio/look.ts";
import { glideAt } from "../src/radio/scale.ts";
import { bandTravel } from "../src/radio/travel.ts";
import { pinsOf, pinWords } from "../src/radio/words.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const TUNES = [[24, 1766]];
const BANDS = [
  { start_mhz: 87.5, stop_mhz: 108, privacy: "broadcast" },
  { start_mhz: 118, stop_mhz: 137, privacy: "utility" },
  { start_mhz: 144, stop_mhz: 146, privacy: "amateur" },
  { start_mhz: 174, stop_mhz: 240, privacy: "digital" },
  { start_mhz: 446, stop_mhz: 446.2, privacy: "private" },
];

test("Page Up and Page Down: band by band, to the next band's middle, digital ones too (their finds are shown like any)", () => {
  assert.equal(bandTravel(97.75, 1, 2.4, TUNES, BANDS), 127.5);
  assert.equal(bandTravel(127.5, 1, 2.4, TUNES, BANDS), 145);
  assert.equal(bandTravel(145, 1, 2.4, TUNES, BANDS), 207);
  assert.equal(bandTravel(207, 1, 2.4, TUNES, BANDS), 446.1);
  assert.equal(bandTravel(446.1, 1, 2.4, TUNES, BANDS), null, "past the top band, nothing moves");
  assert.equal(bandTravel(127.5, -1, 2.4, TUNES, BANDS), 97.75);
  // anywhere in a band counts as the band: from its bottom, up goes to the next one, not its middle
  assert.equal(bandTravel(88.7, 1, 2.4, TUNES, BANDS), 127.5);
  assert.equal(bandTravel(100, -1, 2.4, TUNES, BANDS), null);
  // between bands, from where it is
  assert.equal(bandTravel(112, 1, 2.4, TUNES, BANDS), 127.5);
  assert.equal(bandTravel(112, -1, 2.4, TUNES, BANDS), 97.75);
  // as near as the receiver reaches; a band it can't come nearer to is passed over
  assert.equal(bandTravel(145, 1, 2.4, [[24, 300]], BANDS), 207);
  assert.equal(bandTravel(207, 1, 2.4, [[24, 300]], BANDS), null);
  assert.equal(bandTravel(97.75, 1, 2.4, [[24, 120]], BANDS), 118.8);
});

test("the dial: Page Up and Page Down by band, ⇧↑ ⇧↓ left to what you hear, no window moved for them", () => {
  const map = src("radio/Map.tsx"),
    keys = map.slice(
      map.indexOf("const keys = (rx: RadioReceiver)"),
      map.indexOf("// dragging a lane"),
    );
  assert.match(
    keys,
    /e\.key === "PageUp" \|\| e\.key === "PageDown"\s+\? bandTravel\(at, e\.key === "PageUp" \? 1 : -1, w, rx\.tunes_mhz, allBands\)\s+: keyTravel\(at, e\.key, w, rx\.tunes_mhz\)/,
  );
  // Shift with ↑ ↓ comes before any move, and leaves the event to the playing bar
  const shift = keys.indexOf('if (e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown"))');
  assert.ok(shift > 0 && shift < keys.indexOf("p.onTravel("));
  assert.match(
    keys,
    /if \(!p\.ear\) \{\s*e\.preventDefault\(\);\s*toast\(NOTHING_HEARD\);\s*\}\s*return;/,
  );
  // the bar steps what you hear from anywhere but a field: ↑ ↓ one step, Shift ten; a handle keeps
  // the plain ones for its window
  const np = src("components/NowPlaying.tsx");
  assert.match(
    np,
    /keys\.current\(\(k\.key === "ArrowUp" \? 1 : -1\) \* \(k\.shiftKey \? 10 : 1\)\);/,
  );
  assert.match(np, /if \(!k\.shiftKey && t\.closest\?\.\("\[role=slider\]"\)\) return;/);
});

test("a digit 1 to 9 starts Go to, anywhere but a field, a dialog or a menu; 0 stays the whole scale", () => {
  const on = (code, o = {}) =>
    startDigit({
      code,
      metaKey: false,
      ctrlKey: false,
      altKey: false,
      defaultPrevented: false,
      target: { closest: () => null },
      ...o,
    });
  assert.equal(on("Digit1"), "1");
  assert.equal(on("Numpad9"), "9");
  assert.equal(on("Digit0"), null);
  assert.equal(on("KeyA"), null);
  assert.equal(on("Digit5", { metaKey: true }), null);
  assert.equal(on("Digit5", { altKey: true }), null);
  assert.equal(on("Digit5", { defaultPrevented: true }), null);
  assert.equal(
    on("Digit5", { target: { closest: (q) => (q.includes("input") ? {} : null) } }),
    null,
    "typing in a field",
  );
  assert.match(
    src("radio/Screen.tsx"),
    /<GoTo\s+id="rd-goto"\s+reaches=\{[^}]*\}\s+bands=\{v\.bands\}\s+onGo=\{goTo\}\s+digits\s+\/>/,
  );
  assert.match(
    src("radio/GoToField.tsx"),
    /const d = startDigit\(e\);\s*if \(!d\) return;\s*e\.preventDefault\(\);\s*setText\(d\);/,
  );
});

test("windows and lanes glide in under half a second, eased; at once with reduced motion; the dragged one follows the pointer", () => {
  assert.equal(glideAt(0, 10, 0), 0);
  assert.equal(glideAt(0, 10, 0.5), 5);
  assert.equal(glideAt(0, 10, 1), 10);
  assert.equal(glideAt(0, 10, 2), 10);
  assert.equal(glideAt(0, 10, -1), 0);
  assert.equal(glideAt(0, 10, 0.5, "out"), 8.75, "sent on again, it eases out without stalling");
  const map = src("radio/Map.tsx");
  assert.match(map, /const GLIDE_MS = 420;/);
  assert.match(map, /if \(!cur \|\| reduced \|\| still\.has\(id\)\) \{/);
  assert.match(map, /const jump = reducedMotion\(\) \|\| was\.current !== view;/);
  // only a handle drags a receiver now: a lane's drag scrolls the scale
  assert.match(
    map,
    /const held = new Set\(drag\.current\?\.moved \? \[drag\.current\.id\] : \[\]\);/,
  );
  assert.match(
    map,
    /const lanes = laid\.map\(\(l\) => \(\{ \.\.\.l, top: tops\[l\.id\] \?\? l\.top \}\)\);/,
  );
});

test("a receiver a kept station is pinned to: a pin by its window, and why it resists", () => {
  assert.equal(pinWords([]), null);
  assert.equal(
    pinWords(["Valley FM"]),
    "It is pinned to Valley FM: a move that would stop it asks first.",
  );
  assert.equal(
    pinWords(["Valley FM", "Harbour Talk", "Hill Relay"]),
    "It is pinned to Valley FM, Harbour Talk and Hill Relay: a move that would stop them asks first.",
  );
  assert.deepEqual(
    pinsOf([
      { name: "Valley FM", pinned: "a" },
      { name: "Harbour Talk", pinned: "any" },
      { name: "Hill Relay", pinned: "a" },
      { name: "Quiet One", pinned: null },
    ]),
    { a: ["Valley FM", "Hill Relay"] },
  );
  const map = src("radio/Map.tsx");
  assert.match(
    map,
    /const pin = job\?\.movable && !sw && !gone \? pinWords\(p\.pins\?\.\[rx\.id\] \?\? \[\]\) : null;/,
  );
  assert.match(map, /const why = job\?\.movable\s+\? pin\s+:/);
  assert.match(map, /className="rd-pin"[^>]*aria-hidden="true"\s*>\s*<Icon name="pin"/);
  assert.match(src("radio/Screen.tsx"), /pins=\{pinsOf\(kept\)\}/);
});

test("Look around for me: once chosen, it looks there at once, saying where, with the way to change it", () => {
  const groups = [
    { id: "radio", name: "Radio stations", classes: ["broadcast"], open: true, asks_first: false },
    { id: "air", name: "Aircraft", classes: ["utility"], open: true, asks_first: false },
    { id: "ham", name: "Amateur radio", classes: ["amateur"], open: true, asks_first: false },
  ];
  assert.equal(lookingIn(null, groups), null);
  assert.equal(lookingIn({ groups: null, refused: null }, groups), null, "the first time it asks");
  // in the order they were chosen, the order the server sweeps them in
  assert.deepEqual(lookingIn({ groups: ["ham", "radio"], refused: null }, groups), {
    ids: ["ham", "radio"],
    words: "Amateur radio, Radio stations",
  });
  // every group chosen is looked in: choosing one asks nothing; one no longer offered is left out
  assert.deepEqual(lookingIn({ groups: ["radio", "gone", "air"], refused: null }, groups), {
    ids: ["radio", "air"],
    words: "Radio stations, Aircraft",
  });
  assert.equal(lookingIn({ groups: ["gone"], refused: null }, groups), null);
  assert.equal(
    lookingIn(
      { groups: ["radio"], refused: { error: "The region changed.", code: "region" } },
      groups,
    ),
    null,
  );
  assert.equal(groupNames(["ham", "radio"], groups), "Amateur radio, Radio stations");
  assert.equal(groupNames(["air", "gone", "radio"], groups), "Aircraft, Radio stations");
  const la = src("radio/LookAround.tsx");
  // Where shall I look? sends the groups in the order they were ticked; a tick put back goes last
  assert.match(
    la,
    /await startLook\(ticked\.filter\(\(id\) => groups\.some\(\(g\) => g\.id === id\)\)\);/,
  );
  assert.match(
    la,
    /setTicked\(\(t\) => \(on \? \[\.\.\.t\.filter\(\(x\) => x !== g\.id\), g\.id\] : t\.filter\(\(x\) => x !== g\.id\)\)\);/,
  );
  assert.match(la, /const again = onStarted \? lookingIn\(la, groups\) : null;/);
  assert.match(la, /onClick=\{\(\) => run\(again\.ids\)\}\s*>\s*Look around for me/);
  assert.match(
    la,
    /Looking in: \{again\.words\}\s*<span aria-hidden="true"> · <\/span>\s*<a className="rd-lh-a" href=\{LOOK_HASH\} aria-label="Change where to look">\s*change\s*<\/a>/,
  );
  assert.match(
    la,
    /<a className="btn btn-secondary btn-sm rd-lh-go" href=\{LOOK_HASH\}>\s*Look around for me\s*<\/a>/,
    "the first time, its own page",
  );
  for (const f of ["radio/Screen.tsx", "radio/List.tsx"])
    assert.match(
      src(f),
      /<LookHead\s+look=\{look\}\s+la=\{v\.look_around \?\? null\}\s+onStarted=/,
      f,
    );
});

test("an achievement the moment it is reached: once, calm, no sound", () => {
  const since = 1_800_000_000;
  const list = (o) => [
    { id: "first_words", title: "First words written", takes: "…", reached_at: since - 3600 },
    { id: "two_receivers", title: "Two receivers at once", takes: "…", reached_at: o.two ?? null },
    { id: "amateurs_talking", title: "Amateurs talking", takes: "…", reached_at: o.ham ?? null },
  ];
  // the first answer only learns what is reached already
  let r = newlyReached(null, list({}), since);
  assert.deepEqual(r.fresh, []);
  // one reached since
  r = newlyReached(r.seen, list({ two: since + 60 }), since);
  assert.deepEqual(
    r.fresh.map((a) => a.id),
    ["two_receivers"],
  );
  // never twice
  r = newlyReached(r.seen, list({ two: since + 60 }), since);
  assert.deepEqual(r.fresh, []);
  // reached after the page opened but before its first answer: news too
  assert.deepEqual(
    newlyReached(null, list({ ham: since + 5 }), since).fresh.map((a) => a.id),
    ["amateurs_talking"],
  );
  assert.equal(NOTE_MS, 7000);
  const note = src("radio/AchievementNote.tsx");
  assert.doesNotMatch(note, /playSource|playReplay|new Audio|\.play\(/);
  assert.match(note, /const t = setTimeout\(onDone, NOTE_MS\);/);
  assert.match(
    note,
    /onPointerEnter=\{\(\) => setHeld\(true\)\}\s+onPointerLeave=\{\(\) => setHeld\(false\)\}\s+onFocus=\{\(\) => setHeld\(true\)\}\s+onBlur=\{\(\) => setHeld\(false\)\}/,
  );
  // it leads where the list lives, named in one place
  assert.deepEqual(ACHIEVEMENTS_HOME, { hash: "#/earlier", heading: "su-ach-h", where: "Earlier" });
  assert.match(src("radio/setup/AlongTheWay.tsx"), /id="su-ach-h"/);
  assert.match(src("shell/Earlier.tsx"), /<Achievements \/>/);
  assert.match(note, /go\(ACHIEVEMENTS_HOME\.hash\);/);
  assert.match(note, /document\.getElementById\(ACHIEVEMENTS_HOME\.heading\)/);
  assert.doesNotMatch(note, /SETUP_HASH|su-ach-h|"#\/radio/);
  // in a lasting live region, in the row above the map
  assert.match(
    src("radio/Map.tsx"),
    /<div className="rd-ach-at" role="status">\s*\{p\.note\}\s*<\/div>/,
  );
});
