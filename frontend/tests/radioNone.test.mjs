// Radio with no receiver to show: when it says so (none set up, every one unplugged), what it
// says (what a receiver is, what to get, what is true now), where it leads meanwhile, the one
// press it reuses from Find, the dial greyed beside it, and what it suggests once a receiver is
// set up from it. Made-up receivers and stations only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { andList, firstReceiver, IDLE_DIAL, INTERNET_HASH, MEANWHILE, NONE_LEAD, NONE_TITLE, nextStep, noneNote, noneOf, SETUP_HASH, WHAT_TO_GET } from "../src/radio/none.ts";

const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
const rx = (id, trouble = null) => ({ id, trouble });
const said = (rx) => rx.trouble;

test("no receiver to show: none set up, or every one unplugged; any that can run shows the map", () => {
  assert.equal(noneOf([], said), "nothing");
  assert.equal(noneOf([rx("a", "unplugged")], said), "unplugged");
  assert.equal(noneOf([rx("a", "unplugged"), rx("b", "unplugged"), rx("c", "unplugged")], said), "unplugged");
  // one plugged in, or one in another kind of trouble (busy, stalled): the map, with its lanes saying so
  assert.equal(noneOf([rx("a", "unplugged"), rx("b")], said), null);
  assert.equal(noneOf([rx("a", "unplugged"), rx("b", "busy")], said), null);
  assert.equal(noneOf([rx("a")], said), null);
});

test("what is true now, in plain words: nothing set up, or which receivers to plug back and what waits for them", () => {
  assert.deepEqual(noneNote("nothing"), { head: "No receiver is plugged in.", rest: "Plug one in and it shows up here within a few seconds, ready to use in one press." });
  assert.deepEqual(noneNote("unplugged", ["A"], ["Example FM"]), { head: "Receiver A isn't plugged in.", rest: "Plug it back in and it carries on by itself: Example FM waits for it." });
  assert.deepEqual(noneNote("unplugged", ["A", "B", "C"], ["Example FM", "Sample Talk"]),
    { head: "Receivers A, B and C aren't plugged in.", rest: "Plug one back in and it carries on by itself: Example FM and Sample Talk wait for it." });
  assert.equal(noneNote("unplugged", ["A", "B"], []).rest, "Plug one back in and it carries on by itself.");
  assert.equal(noneNote("unplugged", ["A"], ["One", "Two", "Three", "Four", "Five"]).rest, "Plug it back in and it carries on by itself: One, Two and 3 more wait for it.");
  assert.equal(andList([]), "");
  assert.equal(andList(["A"]), "A");
  assert.equal(andList(["A", "B"]), "A and B");
});

test("what a receiver is, for someone curious: no fault, no promise of a station, nothing private or digital offered", () => {
  assert.equal(NONE_TITLE, "The radio around you");
  assert.match(NONE_LEAD, /small USB radio receiver and its antenna/);
  assert.match(WHAT_TO_GET, /small USB radio receiver, sold as “RTL-SDR”/);
  assert.equal(MEANWHILE, "Meanwhile: stations from around the world");
  const all = [NONE_TITLE, NONE_LEAD, WHAT_TO_GET, MEANWHILE, ...Object.values(noneNote("nothing")), ...Object.values(noneNote("unplugged", ["A"], ["Example FM"]))].join(" ");
  assert.doesNotMatch(all, /error|broken|fail|problem|wrong|missing|dongle|encrypt/i);
  assert.doesNotMatch(all, /walkie|private|digital|people talking/i);
});

test("meanwhile leads to the internet's stations, named in one place", () => {
  assert.equal(INTERNET_HASH, "#/internet");
  for (const f of ["NoReceiver.tsx", "Screen.tsx", "List.tsx", "Map.tsx", "Panel.tsx"]) assert.doesNotMatch(src(f), /#\/add\/internet/, f);
  // setting up a receiver leads, unless a plugged-in receiver's one press (Use one) is the main
  // button already: then it steps back, so the screen has one; the internet's stations come second
  assert.match(src("NoReceiver.tsx"), /<LinkButton href="#\/radio\/setup" variant=\{offer && tools && dongles\.length > 0 \? "secondary" : "primary"\} icon="antenna">Set up my radio<\/LinkButton>/);
  assert.match(src("NoReceiver.tsx"), /<LinkButton href=\{INTERNET_HASH\} variant="secondary" icon="globe">\{MEANWHILE\}<\/LinkButton>/);
});

test("a receiver plugged in is offered with Find's own one press, from the view the screen already asks for", () => {
  const none = src("NoReceiver.tsx");
  // reused, not forked: no receiver is made here, and nothing is polled of its own
  assert.match(none, /import \{ ToolSaid, UseDongle \} from "\.\.\/manage\/Receivers";/);
  assert.match(none, /<UseDongle dongles=\{dongles\} tools=\{tools\}/);
  assert.doesNotMatch(none, /makeReceiver|post\(|fetch\(|setInterval|usePoll/);
  // and says nothing to the header's lamp
  assert.doesNotMatch(none, /setNotice|Lamp|lib\/live/);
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
  globalThis.fetch = async () => Response.json({ bands: [], heard: [], policies: {}, receivers: [],
    dongles: [{ serial: "00000001", vendor: "Example" }, { vendor: "no serial" }], tools: { rtl_power: true, rtl_sdr: true, mac_app: false } });
  const v = await radioView();
  assert.deepEqual(v.dongles, [{ serial: "00000001", vendor: "Example" }]);
  // each receiver's antenna, where the server says: null for none chosen yet
  const base = { center_mhz: 98, span_mhz: [96.8, 99.2], tunes_mhz: [[24, 1766]], stations: [] };
  globalThis.fetch = async () => Response.json({ bands: [], heard: [], policies: {}, receivers: [{ ...base, id: "a", antenna: null }, { ...base, id: "b", antenna: "rabbit-ears" }, { ...base, id: "c" }] });
  assert.deepEqual((await radioView()).receivers.map((r) => [r.id, r.antenna]), [["a", null], ["b", "rabbit-ears"], ["c", undefined]]);
  assert.deepEqual(v.tools, { rtl_sdr: true, mac_app: false });
  // a view that lists none (receivers set up): nothing said of them
  globalThis.fetch = async () => Response.json({ bands: [], heard: [], policies: {}, receivers: [] });
  const w = await radioView();
  assert.equal(w.dongles, undefined);
  assert.equal(w.tools, undefined);
});

test("both screens show it in place of the map or the list, the wide one over the dial greyed", () => {
  const screen = src("Screen.tsx"), list = src("List.tsx"), map = src("Map.tsx");
  for (const s of [screen, list]) {
    assert.match(s, /noneOf\(v\.receivers, \(rx\) => trouble\.troubles\[rx\.id\] \?\? seenTrouble\(rx\)\)/);
    assert.match(s, /<NoneState kind=\{none\}/);
  }
  assert.match(screen, /<Dial bands=\{bands\} receivers=\{\[\]\}[\s\S]*?idle=\{<NoneState/);
  // greyed: the bands only, each one chosen to say what it is (BandGuide.tsx); nothing moves, no
  // times, no Go to, no receiver's ends
  assert.match(map, /onClick=\{pickRuler\} onPointerMove=\{\(e\) => \{ panMove\(e\); hoverRuler\(e\); \}\}/);
  assert.match(map, /\{ends && !idle && topEnd && <span className="rd-end top"/);
  // greyed, the scale never zooms
  assert.match(map, /const vw = idle \? null : clampView\(ENDS, view\)/);
  assert.match(map, /<div className="rd-tb-lab">\{idle \? <span className="rd-idle-cap" aria-hidden="true">\{IDLE_DIAL\}<\/span> : p\.head\}<\/div>/);
  assert.match(map, /if \(idle\) \{\s*const on = selBand === b\.id;\s*return \(\s*<div key=\{b\.id\} role="listitem" className="rd-blab-li" style=\{\{ top: labTops\[i\] \}\}>\s*<button type="button" className=\{`rd-blab\$\{on \? " sel" : ""\}/);
  // named for what it is: a map of the bands, not a promise of what a receiver will hear
  assert.equal(IDLE_DIAL, "What's on the air where you are, by frequency");
  assert.match(map, /aria-label=\{idle \? IDLE_DIAL : zoomed \? `Bands from \$\{Math\.round\(vlo\)\} to \$\{Math\.round\(vhi\)\} MHz` : "Bands"\}/);
});

test("the pictures: the receiver plugged into a laptop for the state, held in a hand in What to get", () => {
  const none = src("NoReceiver.tsx");
  // which goes where is one line, so swapping them is one edit
  assert.match(none, /export const PICTURES: \{ main: ReceiverScene; get: ReceiverScene \} = \{ main: "laptop", get: "hand" \};/);
  assert.match(none, /<Picture which=\{PICTURES\.main\} className="rd-none-main" \/>/);
  assert.match(none, /<Picture which=\{PICTURES\.get\} small className="rd-none-side" \/>/);
  // the set's manner: one colour, its three groups, the receiver the only accented part; nothing
  // that would clash or speak when inlined beside others (ids) or that the page names itself (text)
  for (const name of ["receiver-laptop", "receiver-laptop-small", "receiver-hand", "receiver-hand-small"]) {
    const svg = readFileSync(new URL(`../src/radio/antennas/${name}.svg`, import.meta.url), "utf8");
    assert.match(svg, /^<svg [^>]*stroke="currentColor"/, name);
    for (const g of ["figure", "context", "antenna"]) assert.match(svg, new RegExp(`<g class="${g}"`), `${name} ${g}`);
    assert.doesNotMatch(svg, /\sid="|<text|#[0-9a-f]{3,6}\b|rgb\(/i, name);
  }
  // each framed to what is drawn, for both sizes
  for (const which of ["laptop", "hand"]) assert.match(none, new RegExp(`${which}: \\{ label: "A small USB radio receiver [^"]+", big: "[\\d. ]+", small: "[\\d. ]+" \\}`));
  assert.match(none, /role="img" aria-label=\{pic\.label\}/);
});

test("a first receiver, however it was set up, gets what to do next with it, until its antenna is chosen or the hint closed", () => {
  assert.deepEqual(nextStep("A"), {
    text: "Receiver A is ready. Next, pick the antenna that looks like yours, so Wavescribe knows what it can hear.",
    link: "Pick its antenna in My setup", href: SETUP_HASH,
  });
  assert.equal(SETUP_HASH, "#/radio/setup");
  // the only receiver, with no antenna chosen as the server says: set up here, in Find or in Settings alike
  assert.equal(firstReceiver([{ id: "a", antenna: null }]), "a");
  assert.equal(firstReceiver([{ id: "a", antenna: "rabbit-ears" }]), null);
  assert.equal(firstReceiver([{ id: "a", antenna: null }, { id: "b", antenna: null }]), null);
  assert.equal(firstReceiver([]), null);
  // a server that says nothing of antennas: no hint
  assert.equal(firstReceiver([{ id: "a" }]), null);
  assert.match(src("Panel.tsx"), /<NextStep receivers=\{p\.receivers\} \/>/);
  assert.match(src("List.tsx"), /\{v && <NextStep receivers=\{v\.receivers\} \/>\}/);
  // not tied to the route taken: nothing set from the None state's press
  assert.match(src("NoReceiver.tsx"), /then=\{async \(\) => \{ await look\(\); \}\}/);
  assert.match(src("NoReceiver.tsx"), /const rx = firstReceiver\(receivers\);\s*if \(!rx \|\| closed\) return null;/);
});
