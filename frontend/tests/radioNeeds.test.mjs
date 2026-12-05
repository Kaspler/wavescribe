// A control is never greyed out without the reason in sight; where an answer is missing it stays
// pressable, and pressing it goes to what is needed and says it (lib/needs.ts, radio/need.tsx).
// The person's own tick stays theirs: a button only points at it.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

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

const E = await import("../src/radio/ear.ts");
const W = await import("../src/radio/words.ts");
const B = await import("../src/components/playingBar.ts");
const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("every greyed-out control left under radio/ and in the bar, each with its reason in sight", () => {
  // what stays greyed out, and why it may: a request already running (its own button busy), or
  // the line right under it saying why
  const allowed = [
    /disabled=\{busy && act\.kind !== "leave"\}/, // Guard: while the chosen answer runs
    /disabled=\{busy \|\| !!confirming\}/, // a plan count line's tick: while its confirmation, or Start, is sent
    /disabled=\{ear\.paused \|\| !!busy\}/, // Hear whoever talks: paused, or its receiver busy, said under it
    /disabled=\{why === "said" \|\| \(why != null && !point\)\}/, // Hear it: paused or held, said under it
    /disabled=\{!!why\}/, // the antenna picker: a length out of range, said under it
    /disabled=\{busy\}/, // the bar's steps, the chooser's groups, the plan's rows: while a request runs
    /disabled=\{disabled\}/, // ListenTick passes its own on to NeedTick
    /disabled=\{!st\.can\}/, // Start with these: why not, beside it (plan.ts startOf)
  ];
  const files = ["radio", "radio/setup"].flatMap((d) =>
    readdirSync(new URL(`../src/${d}`, import.meta.url))
      .filter((f) => f.endsWith(".tsx"))
      .map((f) => `${d}/${f}`),
  );
  for (const f of [...files, "components/NowPlaying.tsx"]) {
    for (const m of src(f).matchAll(/disabled=\{[^\n]*?\}(?=[\s>/])/g)) {
      assert.ok(
        allowed.some((r) => r.test(m[0])),
        `${f}: ${m[0]}`,
      );
    }
  }
});

test("Hear it: pointed at the tick, or why no receiver is free; greyed out only where the line under it says why", () => {
  const busy = (held) => (rx) => (rx === "b" && held ? "scanning" : null);
  const at = (o) =>
    E.hearBlocked({
      cover: "b",
      reachable: false,
      busy: busy(false),
      tick: null,
      paused: false,
      ...o,
    });
  assert.equal(at({}), null);
  assert.equal(at({ tick: false }), "tick");
  assert.equal(at({ tick: true }), null);
  assert.equal(at({ cover: null, reachable: true }), null);
  assert.equal(at({ cover: null, reachable: false }), "free");
  assert.equal(at({ busy: busy(true) }), "said"); // "B was scanning: Hear it once it's free"
  assert.equal(at({ busy: busy(true), reachable: true }), null);
  assert.equal(at({ paused: true, tick: false }), "said");
  assert.match(E.hearHint("b", false, "scanning"), /Hear it once it's/);
});

test("the words it says", async () => {
  // under a confirmation's tick, what it needs: never the confirmation's own words, the server's
  assert.equal(W.CONFIRM_SAY, "Tick this first if it's true for you: only you can confirm it.");
  assert.equal("TICK_SAY" in W, false);
  assert.equal(
    W.noFreeWords(["a", "b"], {
      a: { words: "writing Valley FM" },
      b: { words: "watching Walkie-talkies" },
    }),
    "No receiver is free: A is writing Valley FM and B is watching Walkie-talkies.",
  );
  assert.equal(
    W.noFreeWords(["c"], { c: { words: "unplugged" } }),
    "No receiver is free: C is unplugged.",
  );
  // one sentence for an end, the bar's and Radio's arrows alike: the band's, else the receiver's
  const { endWords } = await import("../src/radio/steps.ts");
  assert.equal(endWords(1, { band: "Aircraft" }), "The top of Aircraft: no step further up.");
  assert.equal(endWords(-1, { rx: "b" }), "The bottom of what B tunes: no step further down.");
  assert.equal(endWords(-1, {}), "The bottom of what it tunes: no step further down.");
  assert.equal(endWords(1, { rx: "left" }), "The top of what LEFT tunes: no step further up.");
  assert.equal(endWords(1, { jump: true }), "No signal further up in the receivers' windows.");
  assert.equal(endWords(-1, { jump: true }), "No signal further down in the receivers' windows.");
  const look = src("radio/LookAround.tsx");
  assert.match(
    look,
    /export const WHERE_SAY = "Choose where to look: tick one or more of these\.";/,
  );
});

test("pressed without the tick, a button points at it, never ticks it; with nothing chosen, at the choice", () => {
  const ui = src("components/ui.tsx"),
    need = src("radio/need.tsx"),
    panel = src("radio/Panel.tsx"),
    list = src("radio/List.tsx"),
    acts = src("radio/BandActs.tsx"),
    watch = src("radio/WatchPanel.tsx"),
    look = src("radio/LookAround.tsx");
  // goes there, says it there, read out once pressed (the need line's alert); calm before
  // the tick and its told state live with the controls, for every page (Settings too)
  assert.match(
    ui,
    /setTold\(\(t\) => \(\{ id, n: \(t\?\.n \?\? 0\) \+ 1 \}\)\);\s*goToNeed\(id\);/,
  );
  // each press a new line, read out again
  assert.match(ui, /key: \(id: string\) => \(told\?\.id === id \? `told-\$\{told\.n\}` : "calm"\)/);
  for (const s of [panel, list, acts, look])
    for (const m of s.matchAll(/<NeedLine\s[^>]*>/g))
      assert.match(m[0], /key=\{(p\.)?told\.key\(/, m[0]);
  // marked as needed only where a button waits for it, and not once given
  assert.match(ui, /const needed = !!told && !checked;/);
  assert.match(ui, /data-need=\{needed \? id : undefined\}/);
  // in the flow and pressable: its own class, not the ruler's ticks (drawn out of the flow, no clicks)
  assert.match(ui, /className=\{cx\("need-tick", needed && "is-needed"\)\}/);
  assert.match(src("components/ui.css"), /^\.need-tick \{\s+display: grid;/m);
  const css = src("radio/radio.css");
  assert.doesNotMatch(css, /rd-need-tick/);
  assert.match(
    css,
    /^\.rd-tick \{\s+position: absolute;[^}]*pointer-events: none;\s+\}/m,
    "the ruler's",
  );
  assert.match(
    ui,
    /\{needed && say && told\.is\(id\) && <NeedLine key=\{told\.key\(id\)\} need=\{\{ id, say \}\} told \/>\}/,
  );
  // Radio's confirmation tick: the server's sentence, what it needs said in the page's own words
  assert.match(
    need,
    /<NeedTick\s+id=\{id\}\s+checked=\{checked\}\s+onChange=\{onChange\}\s+told=\{told\}\s+say=\{CONFIRM_SAY\}\s+disabled=\{disabled\}\s*>\s*\{says\}\{" "\}/,
  );
  for (const s of [need, panel, list, acts, watch, look])
    assert.doesNotMatch(s, /setOk\(true\)|setAck\(true\)|onChange\(true\)/);
  // Keep: pressable; with no receiver free it says why, under the buttons from the start
  for (const [s, id] of [
    [panel, "rd-freq-free"],
    [list, "rd-at-free"],
  ]) {
    assert.match(
      s,
      new RegExp(
        `icon="plus"(?:\\s+data-act="keep"\\s+data-menu="Add as a station…")?(?:\\s+title=\\{[^}]+\\})?\\s*onClick=\\{\\(\\) => \\(mark[^?]*\\? [^:]+ : told\\.tell\\("${id}"\\)\\)\\}\\s*>\\s*Add as a station…`,
      ),
    );
    assert.match(
      s,
      new RegExp(
        `\\{noFree &&\\s+\\(?\\s*<NeedLine\\s+key=\\{told\\.key\\("${id}"\\)\\}\\s+need=\\{\\{\\s+id: "${id}",\\s+say: noFreeWords\\(`,
      ),
    );
  }
  // the watch panel's buttons: the tick outside (Selected's) or its own
  assert.equal((watch.match(/run=\{watch\(/g) || []).length, 4);
  assert.match(
    watch,
    /if \(!unconfirmed\) return start\(w\);\s*if \(outside\) onNeed\?\.\(\);\s*else told\.tell\("rd-watch-tick"\);/,
  );
  // its own tick only for another kind the server names, with the server's sentence
  assert.match(watch, /const unconfirmed = !!ackFor && !ticked && \(outside \|\| !!says\);/);
  assert.match(
    watch,
    /<ListenTick\s+id="rd-watch-tick"\s+says=\{says\}\s+warning=\{kindWarning\(S\.kindNames, ackFor\)\}\s+checked=\{ack\}\s+onChange=\{setAck\}\s+told=\{told\}\s+\/>/,
  );
  assert.match(acts, /onNeed=\{\(\) => p\.told\.tell\(TICK_ID\)\}/);
  assert.match(acts, /onClick=\{\(\) =>\s+\(?tick && !ok \? p\.told\.tell\(TICK_ID\) : ask\(/);
  // Look around for me: with nothing chosen, at the groups; nothing else is asked there
  assert.match(look, /const press = \(\) => \(none \? told\.tell\(WHERE_ID\) : start\(\)\);/);
  assert.match(
    look,
    /<ul\s+className="rd-la-groups"\s+aria-label="Where to look"\s+data-need=\{none \? WHERE_ID : undefined\}\s*>/,
  );
  assert.doesNotMatch(look, /ASK_ID|rd-la-ask/);
  // the antenna picker: the pictures, or which white stick
  const pick = src("radio/setup/Picker.tsx");
  assert.match(
    pick,
    /run=\{async \(\) => \(missing \? told\.tell\(missing\) : use\(\)\)\}\s*>\s*Use this one/,
  );
  // a kept row with nothing to show is a row, not a button that does nothing
  assert.match(
    panel,
    /\{sel \?\s+\(?\s*<button type="button" className="rd-kli-b" onClick=\{\(\) => p\.onSel\(sel\)\}>\s*\{body\}\s*<\/button>\s*\)?\s+:\s+\(?\s*<div className="rd-kli-b is-row">\{body\}<\/div>\s*\)?\s*\}/,
  );
  // where it arrives, the tick before Hear it
  assert.match(
    src("radio/Hear.tsx"),
    /if \(hear && !hear\.disabled && !tick\) return hear\.focus\(\);/,
  );
});
