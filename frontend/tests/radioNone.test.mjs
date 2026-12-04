// Radio with no receiver to show: when it says so (none set up, every one unplugged), what it
// says (what a receiver is, what to get, what is true now), where it leads meanwhile, the one
// press it reuses from Find, the dial greyed beside it, and what it suggests once a receiver is
// set up from it. Made-up receivers and stations only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { elements, inside, page, render, text } from "./render.mjs";
import {
  andList,
  IDLE_DIAL,
  INTERNET_HASH,
  MEANWHILE,
  NONE_LEAD,
  NONE_TITLE,
  noneNote,
  noneOf,
  SETUP_HASH,
  WHAT_TO_GET,
} from "../src/radio/none.ts";

const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
const rx = (id, trouble = null) => ({ id, trouble });
const said = (rx) => rx.trouble;
// the None state drawn once: nothing set up, with or without a receiver plugged in
const { NoneState } = await page("radio/NoReceiver.tsx");
const PLUGGED = [{ serial: "00000001", name: "Generic RTL2832U", index: 0 }];
const drawn = (more = {}) => render(NoneState, { kind: "nothing", look: async () => {}, ...more });
const linkTo = (markup, href) => elements(markup, "a").find((a) => a.href === href);

test("no receiver to show: none set up, or every one unplugged; any that can run shows the map", () => {
  assert.equal(noneOf([], said), "nothing");
  assert.equal(noneOf([rx("a", "unplugged")], said), "unplugged");
  assert.equal(
    noneOf([rx("a", "unplugged"), rx("b", "unplugged"), rx("c", "unplugged")], said),
    "unplugged",
  );
  // one plugged in, or one in another kind of trouble (busy, stalled): the map, with its lanes saying so
  assert.equal(noneOf([rx("a", "unplugged"), rx("b")], said), null);
  assert.equal(noneOf([rx("a", "unplugged"), rx("b", "busy")], said), null);
  assert.equal(noneOf([rx("a")], said), null);
});

test("what is true now, in plain words: nothing set up, or which receivers to plug back and what waits for them", () => {
  assert.deepEqual(noneNote("nothing"), {
    head: "No receiver is plugged in.",
    rest: "Plug one in and it shows up here within a few seconds, ready to use in one press.",
  });
  assert.deepEqual(noneNote("unplugged", ["A"], ["Example FM"]), {
    head: "Receiver A isn't plugged in.",
    rest: "Plug it back in and it carries on by itself: Example FM waits for it.",
  });
  assert.deepEqual(noneNote("unplugged", ["A", "B", "C"], ["Example FM", "Sample Talk"]), {
    head: "Receivers A, B and C aren't plugged in.",
    rest: "Plug one back in and it carries on by itself: Example FM and Sample Talk wait for it.",
  });
  assert.equal(
    noneNote("unplugged", ["A", "B"], []).rest,
    "Plug one back in and it carries on by itself.",
  );
  assert.equal(
    noneNote("unplugged", ["A"], ["One", "Two", "Three", "Four", "Five"]).rest,
    "Plug it back in and it carries on by itself: One, Two and 3 more wait for it.",
  );
  assert.equal(andList([]), "");
  assert.equal(andList(["A"]), "A");
  assert.equal(andList(["A", "B"]), "A and B");
});

test("what a receiver is, for someone curious: no fault, no promise of a station, nothing private or digital offered", () => {
  assert.equal(NONE_TITLE, "The radio around you");
  assert.match(NONE_LEAD, /small USB radio receiver and its antenna/);
  assert.match(WHAT_TO_GET, /small USB radio receiver, sold as “RTL-SDR”/);
  assert.equal(MEANWHILE, "Meanwhile: stations from around the world");
  const all = [
    NONE_TITLE,
    NONE_LEAD,
    WHAT_TO_GET,
    MEANWHILE,
    ...Object.values(noneNote("nothing")),
    ...Object.values(noneNote("unplugged", ["A"], ["Example FM"])),
  ].join(" ");
  assert.doesNotMatch(all, /error|broken|fail|problem|wrong|missing|dongle|encrypt/i);
  assert.doesNotMatch(all, /walkie|private|digital|people talking/i);
});

test("meanwhile leads to the internet's stations, named in one place", () => {
  assert.equal(INTERNET_HASH, "#/internet");
  for (const f of ["NoReceiver.tsx", "Screen.tsx", "List.tsx", "Map.tsx", "Panel.tsx"])
    assert.doesNotMatch(src(f), /#\/add\/internet/, f);
  // setting up a receiver leads, unless a plugged-in receiver's one press (Use one) is the main
  // button already: then it steps back, so the screen has one; the internet's stations come second
  const alone = drawn();
  assert.equal(linkTo(alone, SETUP_HASH).class, "btn btn-primary btn-md");
  assert.equal(linkTo(drawn({ dongles: PLUGGED }), SETUP_HASH).class, "btn btn-secondary btn-md");
  assert.equal(linkTo(alone, INTERNET_HASH).class, "btn btn-secondary btn-md");
  assert.deepEqual(inside(alone, "a", "btn").map(text), ["Set up my radio", MEANWHILE]);
});

test("a receiver plugged in is offered with Find's own one press, from the view the screen already asks for", () => {
  // Find's one press in the note, in place of the note's own words; none without one plugged in
  const plugged = drawn({ dongles: PLUGGED });
  assert.deepEqual(inside(plugged, "button").map(text), ["Use it and show it here"]);
  assert.deepEqual(inside(drawn(), "button"), []);
  // reused, not forked: no receiver is made here, and nothing is polled of its own
  const code = src("NoReceiver.tsx");
  assert.doesNotMatch(code, /makeReceiver|post\(|fetch\(|setInterval|usePoll/);
  // and says nothing to the header's lamp
  assert.doesNotMatch(code, /setNotice|Lamp|lib\/live/);
  // the wide screen asks every 2 s, the list every 4 s; the server lists USB without opening anything
  assert.match(src("Screen.tsx"), /const radio = usePoll\(async \(\) => \{[\s\S]*?\}, 2000\);/);
  assert.match(src("List.tsx"), /usePoll\(radioView, 4000\)/);
});

// the radio view's module imports its neighbours without an extension, as the page's build does
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

test("the radio view carries the receivers plugged in and not set up, and whether the tools are there", async () => {
  const { radioView } = await import("../src/radio/data.ts");
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [],
      dongles: [{ serial: "00000001", vendor: "Example" }, { vendor: "no serial" }],
      tools: { rtl_power: true, rtl_sdr: true, mac_app: false },
    });
  const v = await radioView();
  assert.deepEqual(v.dongles, [{ serial: "00000001", vendor: "Example" }]);
  // each receiver's antenna, where the server says: null for none chosen yet
  const base = { center_mhz: 98, span_mhz: [96.8, 99.2], tunes_mhz: [[24, 1766]], stations: [] };
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [
        { ...base, id: "a", antenna: null },
        { ...base, id: "b", antenna: "rabbit-ears" },
        { ...base, id: "c" },
      ],
    });
  assert.deepEqual(
    (await radioView()).receivers.map((r) => [r.id, r.antenna]),
    [
      ["a", null],
      ["b", "rabbit-ears"],
      ["c", undefined],
    ],
  );
  assert.deepEqual(v.tools, { rtl_sdr: true, mac_app: false });
  // a view that lists none (receivers set up): nothing said of them
  globalThis.fetch = async () =>
    Response.json({ bands: [], heard: [], policies: {}, receivers: [] });
  const w = await radioView();
  assert.equal(w.dongles, undefined);
  assert.equal(w.tools, undefined);
});

test("both screens show it in place of the map or the list, the wide one over the dial greyed", () => {
  const screen = src("Screen.tsx"),
    list = src("List.tsx"),
    map = src("Map.tsx");
  for (const s of [screen, list]) {
    assert.match(
      s,
      /noneOf\(v\.receivers, \(rx\) => trouble\.troubles\[rx\.id\] \?\? seenTrouble\(rx\)\)/,
    );
    assert.match(s, /<NoneState\s+kind=\{none\}/);
  }
  assert.match(screen, /<Dial\s+bands=\{bands\}\s+receivers=\{\[\]\}[\s\S]*?idle=\{\s*<NoneState/);
  // greyed: the bands only, each one chosen to say what it is (BandGuide.tsx); nothing moves, no
  // times, no Go to, no receiver's ends
  assert.match(
    map,
    /onClick=\{pickRuler\}\s+onPointerMove=\{\(e\) => \{\s+panMove\(e\);\s+hoverRuler\(e\);\s+\}\}/,
  );
  assert.match(map, /\{ends && !idle && topEnd &&\s+\(?\s*<span className="rd-end top"/);
  // greyed, the scale never zooms
  assert.match(map, /const vw = idle \? null : clampView\(ENDS, view\)/);
  assert.match(
    map,
    /<div className="rd-tb-lab">\s*\{idle \?\s+\(?\s*<span className="rd-idle-cap" aria-hidden="true">\s*\{IDLE_DIAL\}\s*<\/span>\s*\)?\s+:\s+\(?\s*p\.head\s*\)?\s*\}\s*<\/div>/,
  );
  assert.match(
    map,
    /if \(idle\) \{\s*const on = selBand === b\.id;\s*return \(\s*<div key=\{b\.id\} role="listitem" className="rd-blab-li" style=\{\{ top: labTops\[i\] \}\}>\s*<button\s+type="button"\s+className=\{`rd-blab\$\{on \? " sel" : ""\}/,
  );
  // named for what it is: a map of the bands, not a promise of what a receiver will hear
  assert.equal(IDLE_DIAL, "On the air here, by frequency");
  assert.match(
    map,
    /aria-label=\{\s*idle\s+\? IDLE_DIAL\s+: zoomed\s+\? `Bands from \$\{Math\.round\(vlo\)\} to \$\{Math\.round\(vhi\)\} MHz`\s+: "Bands"\s*\}/,
  );
});

test("the pictures: the receiver plugged into a laptop for the state, held in a hand in What to get", () => {
  const none = src("NoReceiver.tsx");
  // which goes where is one line, so swapping them is one edit
  assert.match(
    none,
    /export const PICTURES: \{ main: ReceiverScene; get: ReceiverScene \} = \{\s+main: "laptop",\s+get: "hand",?\s+\};/,
  );
  assert.match(none, /<Picture which=\{PICTURES\.main\} className="rd-none-main" \/>/);
  assert.match(none, /<Picture which=\{PICTURES\.get\} small className="rd-none-side" \/>/);
  // the set's manner: one colour, its three groups, the receiver the only accented part; nothing
  // that would clash or speak when inlined beside others (ids) or that the page names itself (text)
  for (const name of [
    "receiver-laptop",
    "receiver-laptop-small",
    "receiver-hand",
    "receiver-hand-small",
  ]) {
    const svg = readFileSync(new URL(`../src/radio/antennas/${name}.svg`, import.meta.url), "utf8");
    assert.match(svg, /^<svg [^>]*stroke="currentColor"/, name);
    for (const g of ["figure", "context", "antenna"])
      assert.match(svg, new RegExp(`<g class="${g}"`), `${name} ${g}`);
    assert.doesNotMatch(svg, /\sid="|<text|#[0-9a-f]{3,6}\b|rgb\(/i, name);
  }
  // each framed to what is drawn, for both sizes
  for (const which of ["laptop", "hand"])
    assert.match(
      none,
      new RegExp(
        `${which}: \\{\\s+label:\\s+"A small USB radio receiver [^"]+",\\s+big: "[\\d. ]+",\\s+small: "[\\d. ]+",?\\s+\\}`,
      ),
    );
  assert.match(none, /role="img" aria-label=\{pic\.label\}/);
});

test("no third ask for the antenna: the antenna line and My setup ask it; the None state's press sets nothing of its own", () => {
  assert.equal(SETUP_HASH, "#/radio/setup");
  assert.doesNotMatch(src("Panel.tsx"), /NextStep/);
  assert.doesNotMatch(src("List.tsx"), /NextStep/);
  assert.doesNotMatch(src("NoReceiver.tsx"), /export function NextStep/);
  assert.match(src("NoReceiver.tsx"), /then=\{async \(\) => \{\s+await look\(\);\s+\}\}/);
});
