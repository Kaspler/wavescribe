// Radio, as the approved mock-up has it: windows and lanes glide (reduced motion: at once), Page Up
// and Page Down go band by band, a digit starts Go to, ⇧↑ ⇧↓ move what you hear, a pinned receiver
// says why it resists, Look around for me looks where it was told last ("Looking in: … · change"),
// and an achievement shows calmly the moment it is reached. Made-up bands, stations and times only.
import { page, render, text } from "./render.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mock, test } from "node:test";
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

test("the dial: Page Up and Page Down by band, ⇧ and ⌥ arrows left to what you hear", () => {
  const map = src("radio/Map.tsx"),
    keys = map.slice(
      map.indexOf("const keys = (rx: RadioReceiver)"),
      map.indexOf("// dragging a lane"),
    );
  assert.match(
    keys,
    /e\.key === "PageUp" \|\| e\.key === "PageDown"\s+\? bandTravel\(at, e\.key === "PageUp" \? 1 : -1, w, rx\.tunes_mhz, allBands\)\s+: keyTravel\(at, e\.key, w, rx\.tunes_mhz\)/,
  );
  // Shift or Option with ↑ ↓ comes before any move, and leaves the event to the playing bar
  const shift = keys.indexOf('if (windowArrow(e) === "bar")');
  assert.ok(shift > 0 && shift < keys.indexOf("p.onTravel("));
  assert.match(
    keys,
    /if \(!p\.ear\) \{\s*e\.preventDefault\(\);\s*toast\(NOTHING_HEARD\);\s*\}\s*return;/,
  );
});

test("the bar's keys: ↓ ↑ a step, ⇧ ten, ⌥ the next signal, Esc or ⌘. stop", async () => {
  const { barKey } = await import("../src/components/barKeys.ts");
  const at = (sel) => ({ closest: (s) => (s.split(", ").some((x) => x === sel) ? {} : null) });
  const k = (key, o = {}) => ({
    key,
    shiftKey: false,
    altKey: false,
    metaKey: false,
    ctrlKey: false,
    defaultPrevented: false,
    repeat: false,
    target: at(null),
    ...o,
  });
  const both = { step: true, stop: true };
  assert.deepEqual(barKey(k("ArrowUp"), both), { act: "step", n: 1 });
  assert.deepEqual(barKey(k("ArrowDown", { shiftKey: true }), both), { act: "step", n: -10 });
  assert.deepEqual(barKey(k("ArrowUp", { altKey: true }), both), { act: "jump", dir: 1 });
  assert.deepEqual(barKey(k("ArrowDown", { altKey: true }), both), { act: "jump", dir: -1 });
  assert.deepEqual(barKey(k("Escape"), both), { act: "stop" });
  assert.deepEqual(barKey(k(".", { metaKey: true }), both), { act: "stop" });
  // a field, a menu or a list keeps its keys; a receiver's handle its plain ones, not Shift's
  for (const sel of ["input", "select", "[role=listbox]", "[role=dialog]"])
    assert.equal(barKey(k("ArrowUp", { target: at(sel) }), both), null, sel);
  assert.equal(barKey(k("Escape", { target: at("input") }), both), null);
  assert.equal(barKey(k("ArrowUp", { target: at("[role=slider]") }), both), null);
  assert.deepEqual(barKey(k("ArrowUp", { shiftKey: true, target: at("[role=slider]") }), both), {
    act: "step",
    n: 10,
  });
  // nothing to step: ↑ ↓ left alone; Control, ⌘ with an arrow and a key already taken too
  assert.equal(barKey(k("ArrowUp"), { step: false, stop: true }), null);
  assert.equal(barKey(k("Escape"), { step: true, stop: false }), null);
  assert.equal(barKey(k("ArrowUp", { ctrlKey: true }), both), null);
  assert.equal(barKey(k("ArrowUp", { metaKey: true }), both), null);
  assert.equal(barKey(k("ArrowUp", { defaultPrevented: true }), both), null);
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

test("windows and lanes glide in under half a second, eased; at once with reduced motion; the dragged one follows the pointer", async () => {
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
  // each lane is drawn where it glides to
  const { closeLanes } = await import("../src/radio/closeup.ts");
  const win = { top: 0, height: 4, mid: 2 };
  assert.equal(
    closeLanes([{ id: "a", top: 5, h: 10, win }], { a: 7 }, null, (x) => x, 0, 99)[0].top,
    7,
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

test("holding a step: once, again after half a second, then a third of a second; let go, it stops", async () => {
  const { HOLD, holding, keyPacer } = await import("../src/components/barKeys.ts");
  assert.deepEqual(HOLD, { first: 500, every: 333 });
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    let n = 0;
    const stop = holding(() => n++);
    assert.equal(n, 1);
    mock.timers.tick(499);
    assert.equal(n, 1);
    mock.timers.tick(1);
    assert.equal(n, 2);
    mock.timers.tick(333);
    assert.equal(n, 3);
    stop();
    mock.timers.tick(2000);
    assert.equal(n, 3);
    // a held key goes at the same pace, however fast the keyboard repeats
    const keys = keyPacer();
    let k = 0;
    keys.down("ArrowUp", false, () => k++);
    for (let t = 0; t < 10; t++) {
      mock.timers.tick(30);
      keys.down("ArrowUp", true, () => k++);
    }
    assert.equal(k, 1);
    mock.timers.tick(200);
    assert.equal(k, 2);
    keys.up("ArrowUp");
    mock.timers.tick(2000);
    assert.equal(k, 2);
  } finally {
    mock.timers.reset();
  }
});

test("a held arrow steps from where the last step went, and stops when it goes", async () => {
  const { pressHold } = await import("../src/components/barKeys.ts");
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    // each render's press steps from the frequency that render had, as the bar's does
    let at = 100;
    const sent = [];
    const pressFrom = (mhz) => () => {
      sent.push(mhz + 1);
      at = mhz + 1;
      latest.current = pressFrom(at); // the next render
    };
    const latest = { current: pressFrom(at) };
    const hold = pressHold(latest);
    hold.start();
    mock.timers.tick(500);
    mock.timers.tick(333);
    assert.deepEqual(sent, [101, 102, 103]);
    // gone (the bar unmounted, or the window lost the focus): nothing more is sent
    hold.stop();
    mock.timers.tick(5000);
    assert.deepEqual(sent, [101, 102, 103]);
  } finally {
    mock.timers.reset();
  }
});

/** The first element in a tree a component returned that `is` picks, else null. */
function findIn(node, is) {
  if (Array.isArray(node)) {
    for (const n of node) {
      const got = findIn(n, is);
      if (got) return got;
    }
    return null;
  }
  if (!node || typeof node !== "object") return null;
  return is(node) ? node : findIn(node.props?.children, is);
}

test("⌥↑ or ⇧↑ on a window while nothing plays says every key the bar takes", async () => {
  const { mount } = await import("./mount.mjs");
  const { Dial } = await page("radio/Map.tsx");
  const { Toasts } = await page("components/ui.tsx");
  const noop = () => {};
  const moved = [];
  const rx = { id: "a", center_mhz: 88.5, span_mhz: [87.3, 89.7], tunes_mhz: TUNES };
  const props = {
    bands: [],
    receivers: [rx],
    colours: {},
    centres: {},
    phases: {},
    jobs: { a: { movable: true, words: "free" } },
    counts: {},
    kept: {},
    names: () => [],
    marks: [],
    looks: {},
    looking: {},
    onForget: noop,
    sel: null,
    onSel: noop,
    tip: () => "",
    onHear: noop,
    onTravel: (...a) => moved.push(a),
    onCancel: noop,
    onRows: noop,
    quiet: () => null,
    hearsNothing: new Set(),
    ear: null,
  };
  // the scale measured as a browser lays it out (useSize: its ResizeObserver on the scale's box)
  const was = globalThis.ResizeObserver;
  globalThis.ResizeObserver = class {
    constructor(saw) {
      this.saw = saw;
    }
    observe() {
      this.saw([{ contentRect: { width: 640, height: 480 } }]);
    }
    disconnect() {}
  };
  const seen = {};
  const Probe = () => {
    seen.dial = Dial(props);
    const box = findIn(seen.dial, (n) => /\brd-lz\b/.test(n.props?.className ?? ""));
    // the box the scale is drawn in, as React would give it; what it is listened to for, none
    box.props.ref.current ??= { addEventListener: noop, removeEventListener: noop };
    return null;
  };
  let dial;
  try {
    dial = await mount(Probe);
    const handle = findIn(seen.dial, (n) => n.props?.["data-rx"] === "a").props;
    for (const [shiftKey, altKey] of [
      [false, true],
      [true, false],
    ]) {
      const e = { key: "ArrowUp", shiftKey, altKey, metaKey: false, ctrlKey: false };
      handle.onKeyDown({ ...e, preventDefault: noop, stopPropagation: noop, currentTarget: {} });
    }
    const said = text(render(Toasts));
    assert.equal(said.split("Nothing is heard just now.").length - 1, 2);
    for (const keys of ["↑ ↓", "⇧↑ ⇧↓", "⌥↑ ⌥↓"]) assert.ok(said.includes(`${keys} `), keys);
    assert.match(said, /⌥↑ ⌥↓ go to the next signal/);
    assert.deepEqual(moved, []); // the window stays where it is
  } finally {
    await dial?.unmount();
    globalThis.ResizeObserver = was;
  }
});
