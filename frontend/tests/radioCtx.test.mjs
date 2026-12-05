// Radio's context menus: on a mark on the scale and its heading in Selected, on a band's name, on
// a row of a band's list, on an entry in Caught. Each item is a button already in sight, pressed:
// the same words and handler; Copy the frequency after the actions; Forget it last, after a line;
// what is greyed out or hidden is left out; opened by a secondary click or Shift+F10; nothing on
// empty space. Made-up frequencies only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
const C = await import("../src/radio/ctxItems.ts");
const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");

// a made-up button and a made-up part of the page holding some
const pressed = [];
const btn = (act, text, o = {}) => ({
  dataset: { act, ...(o.menu ? { menu: o.menu } : {}) },
  textContent: text,
  disabled: !!o.disabled,
  getAttribute: (n) => (n === "aria-disabled" && o.aria ? "true" : null),
  closest: () => (o.hidden ? {} : null),
  getClientRects: () => ({ length: o.gone ? 0 : 1 }),
  click: () => pressed.push(text),
});
const part = (btns, copy) => ({
  querySelectorAll: (s) => (s === "[data-act]" ? btns : []),
  querySelector: (s) => (s === "[data-copy]" && copy ? { dataset: { copy } } : null),
});
const say = (r) => [
  ...r.found.map((f) => (f.last ? `— ${f.title}` : f.title)),
  ...(r.copy ? [`copy ${r.copy}`] : []),
];

test("a mark: Hear it or Stop as Selected shows it, Add as a station…, Move there while shown, Copy, Forget it last", () => {
  const idle = part(
    [
      btn("hear", "Hear it"),
      btn("keep", "Add as a station…", { menu: "Add as a station…" }),
      btn("note", "Add a name, tags or a note"),
    ],
    "145.5125 MHz",
  );
  const r = C.ctxFind([idle], C.MARK_ACTS, true);
  assert.deepEqual(say(r), ["Hear it", "Add as a station…", "copy 145.5125 MHz"]); // the note isn't this menu's
  const playing = part(
    [btn("stop", "Stop"), btn("keep", "Add as a station…", { menu: "Add as a station…" })],
    "92.4 MHz",
  );
  assert.deepEqual(say(C.ctxFind([playing], C.MARK_ACTS, true)), [
    "Stop",
    "Add as a station…",
    "copy 92.4 MHz",
  ]);
  // Hear refused for want of a receiver there: Move A there, as its line shows it
  const move = part([btn("hear", "Hear it"), btn("move", "Move A there")], "433.5 MHz");
  assert.deepEqual(say(C.ctxFind([move], C.MARK_ACTS, true)), [
    "Hear it",
    "Move A there",
    "copy 433.5 MHz",
  ]);
  // a ghost: Forget it last (the menu draws a line before it)
  const ghost = part([btn("forget", "Forget it")], "121.375 MHz");
  const g = C.ctxFind([ghost], C.MARK_ACTS, true);
  assert.deepEqual(say(g), ["— Forget it", "copy 121.375 MHz"]);
  assert.equal(g.found[0].last, true);
  // pressing an item is pressing its button
  g.found[0].el.click();
  assert.equal(pressed.at(-1), "Forget it");
});

test("greyed out or hidden in sight: left out of the menu, not greyed", () => {
  const r = C.ctxFind(
    [
      part(
        [
          btn("hear", "Hear it", { disabled: true }),
          btn("keep", "Add as a station…", { aria: true }),
          btn("move", "Move A there", { hidden: true }),
          btn("forget", "Forget it", { gone: true }),
        ],
        "92.4 MHz",
      ),
    ],
    C.MARK_ACTS,
    true,
  );
  assert.deepEqual(say(r), ["copy 92.4 MHz"]);
  // nothing in sight and nothing to copy: no menu
  assert.deepEqual(C.ctxFind([part([], null)], C.BAND_ACTS, false), { found: [], copy: null });
  assert.deepEqual(C.ctxFind([null], C.MARK_ACTS, true), { found: [], copy: null });
});

test("a band's name: Watch this band with ‹receiver› or Stop watching, then Hear whoever talks; no Copy", () => {
  const r = C.ctxFind(
    [
      part(
        [btn("scan", "Hear whoever talks"), btn("watch", "Watch this band with B")],
        "446.0 MHz",
      ),
    ],
    C.BAND_ACTS,
    false,
  );
  assert.deepEqual(say(r), ["Watch this band with B", "Hear whoever talks"]);
  assert.deepEqual(say(C.ctxFind([part([btn("unwatch", "Stop watching")])], C.BAND_ACTS, false)), [
    "Stop watching",
  ]);
  // a scan that can't start now (the line under it says why): not offered
  assert.deepEqual(
    say(
      C.ctxFind(
        [part([btn("scan", "Hear whoever talks", { disabled: true })])],
        C.BAND_ACTS,
        false,
      ),
    ),
    [],
  );
});

test("a row: its own Hear it or Stop and Keep; a channel someone talked on: Skip or Don't skip; each with Copy", () => {
  assert.deepEqual(
    say(
      C.ctxFind(
        [
          part(
            [
              btn("hear", "Hear it"),
              btn("keep", "Add as a station…", { menu: "Add as a station…" }),
            ],
            "145.5 MHz",
          ),
        ],
        C.ROW_ACTS,
        true,
      ),
    ),
    ["Hear it", "Add as a station…", "copy 145.5 MHz"],
  );
  // private radio's row offers neither: Copy only
  assert.deepEqual(say(C.ctxFind([part([], "446.00625 MHz")], C.ROW_ACTS, true)), [
    "copy 446.00625 MHz",
  ]);
  assert.deepEqual(
    say(C.ctxFind([part([btn("skip", "Don't skip")], "446.03125 MHz")], C.TALKED_ACTS, true)),
    ["Don't skip", "copy 446.03125 MHz"],
  );
});

test("an entry in Caught: the catch clicked on first (its Hear it, Read this moment), then the entry's Keep and note; Copy", () => {
  const one = part([btn("read", "Read this moment"), btn("hear", "Hear it (this one)")]);
  const spot = part(
    [
      btn("hear", "Hear it (newest)"),
      btn("keep", "Add as a station…", { menu: "Add as a station…" }),
      btn("note", "Edit name, tags and note"),
    ],
    "121.375 MHz",
  );
  assert.deepEqual(say(C.ctxFind([one, spot], C.CAUGHT_ACTS, true)), [
    "Hear it (this one)",
    "Read this moment",
    "Add as a station…",
    "Edit name, tags and note",
    "copy 121.375 MHz",
  ]);
  assert.deepEqual(say(C.ctxFind([null, spot], C.CAUGHT_ACTS, true)), [
    "Hear it (newest)",
    "Add as a station…",
    "Edit name, tags and note",
    "copy 121.375 MHz",
  ]);
  // its sound not kept, no Keep offered: the note and Copy
  assert.deepEqual(
    say(
      C.ctxFind(
        [null, part([btn("note", "Add a name, tags or a note")], "156.8 MHz")],
        C.CAUGHT_ACTS,
        true,
      ),
    ),
    ["Add a name, tags or a note", "copy 156.8 MHz"],
  );
});

test("the buttons the menus repeat say so, with their own words", () => {
  const hear = src("Hear.tsx"),
    panel = src("Panel.tsx"),
    acts = src("BandActs.tsx"),
    caught = src("CaughtList.tsx");
  assert.match(hear, /icon="stop" data-act="stop" onClick=\{p\.ear\.stop\}>\s*Stop\s*<\/Button>/);
  assert.match(hear, /icon="speaker"\s+data-act="hear"\s+busy=/);
  // a receiver goes there by itself where one can (a loan): no separate Move <it> there
  assert.doesNotMatch(hear, /data-act="move"/);
  // other attributes (a title) may stand between the button's menu words and its onClick
  assert.match(
    panel,
    /data-act="keep"\s+data-menu="Add as a station…"[^>]*?onClick=\{\(\) => \(mark \? keepThrough\(p, facts[,)]/,
  );
  assert.match(
    panel,
    /data-act="forget"\s+onClick=\{\(\) => p\.onForget\(m!\.id\)\}\s*>\s*Forget it/,
  );
  // the heading says kHz beside MHz below 30 MHz; what it copies stays MHz alone
  assert.match(
    panel,
    /data-copy=\{`\$\{f\} MHz`\} title=\{`\$\{f\} MHz`\}>\s*\{mhzWords\(p\.mhz, mode, b\?\.id\)\}\s*<\/span>/,
  );
  assert.match(
    panel,
    /data-act="stop"\s+onClick=\{p\.ear\.stop\}\s+aria-label=\{`Stop \$\{said\}`\}\s*>\s*Stop/,
  );
  assert.match(panel, /data-act="hear"\s+onClick=\{\(\) => hearRow\(/);
  assert.match(acts, /data-act="watch"/);
  assert.match(acts, /data-act="unwatch"\s+run=/);
  assert.match(acts, /data-act="scan"\s+busy=/);
  assert.match(acts, /data-act="skip"\s+onClick=\{\(\) => ear\.skip\(/);
  assert.match(
    caught,
    /data-act="keep"\s+data-menu="Add as a station…"[^>]*onClick=\{\(\) => onKeep\(s\)\}/,
  );
  assert.match(caught, /data-act="note"\s+onClick=\{\(\) => setEditing\(true\)\}/);
  assert.match(caught, /icon="play"\s+data-act="hear"/);
  assert.match(
    caught,
    /className="rd-link rd-cg-read"\s+data-act="read"[^>]*onClick=\{\(\) => goToLine\(line\.feed, line\.id\)\}\s*>\s*Read this moment/,
  );
});

test("opened on the four things only: a secondary click, or Shift+F10 on them or inside; shown first, as a click would", () => {
  const panel = src("Panel.tsx"),
    map = src("Map.tsx"),
    acts = src("BandActs.tsx"),
    caught = src("CaughtList.tsx"),
    menu = src("CtxMenu.tsx");
  // the heading of a mark or frequency in Selected; Shift+F10 anywhere in its view
  assert.match(panel, /<div className="rd-fv" onKeyDown=\{ctx\.onKeyDown\}>/);
  assert.match(panel, /<h2 tabIndex=\{-1\} \{\.\.\.ctx\}>\s*\{title\}\s*<\/h2>/);
  assert.match(
    panel,
    /<h2 tabIndex=\{-1\} \{\.\.\.ctxOn\(\(\) => bandCtx\(b\.id, bandName\(b\)\)\)\}>/,
  );
  assert.match(
    panel,
    /\{\.\.\.ctxOn\(\(t\) => rowCtx\(h\.key, said, t\.closest\("li"\), ROW_ACTS\)\)\}/,
  );
  // on the scale: a mark and a band's name, each shown first
  assert.match(
    map,
    /const ctx = ctxOn\(\s*\(\) =>\s+\(?to\.t === "mark"\s+\? markCtx\([^]*?\),\s+\(\) => p\.onSel\(to\),?\s*\);/,
  );
  // a dot's click hears its mark (and shows it); its menu is on what it shows
  assert.match(
    map,
    /onClick=\{\(\) => \(p\.onHearMark \? p\.onHearMark\(m\.id\) : p\.onSel\(to\)\)\}\s+onContextMenu=\{ctx\.onContextMenu\}/,
  );
  assert.match(
    map,
    /\{\.\.\.ctxOn\(\s*\(\) => bandCtx\(b\.id, bandLabel\(b\)\),\s+\(\) => p\.onSel\(\{ t: "band", id: b\.id \}\),?\s*\)\}/,
  );
  assert.match(
    acts,
    /className="rd-block rd-bacts"\s+onKeyDown=\{ctxOn\(\(\) => bandCtx\(b\.id, bandName\(b\)\)\)\.onKeyDown\}/,
  );
  assert.match(acts, /rowCtx\(\s*`t\$\{r\.mhz\}`/);
  assert.match(caught, /<li\s+className="rd-cg-spot"\s+\{\.\.\.ctxOn\(\(t\) =>\s+caughtCtx\(/);
  // a secondary click or the keys; selected text and fields keep the system's menu
  assert.match(
    menu,
    /if \(!keepsSystemMenu\(e\.target\)\) open\(e, e\.currentTarget, \{ x: e\.clientX, y: e\.clientY \}\);/,
  );
  assert.match(
    menu,
    /if \(isMenuKey\(e\) && !keepsSystemMenu\(e\.target\)\) open\(e, e\.target as HTMLElement, null\);/,
  );
  // drawn once, wide or narrow
  assert.match(src("Screen.tsx"), /<CtxHost \/>/);
  assert.match(src("List.tsx"), /<CtxHost \/>/);
});

test("the menu: its items press the buttons; Copy says Copied; the line before what removes; nothing else", () => {
  const menu = src("CtxMenu.tsx");
  assert.match(
    menu,
    /\.\.\.found\.filter\(\(f\) => !f\.last\)\.map\(own\),\s*\.\.\.\(copy \? \[\{ key: "copy", title: "Copy the frequency", last: false, copy \}\] : \[\]\),\s*\.\.\.found\.filter\(\(f\) => f\.last\)\.map\(own\),/,
  );
  assert.match(
    menu,
    /\{it\.last && !items\[i - 1\]\?\.last && <div role="separator" className="rd-ctx-sep" \/>\}/,
  );
  assert.match(menu, /menu\.close\(false\);\s*it\.el!\.click\(\);/);
  assert.match(menu, /return copyText\(it\.copy\);/);
  assert.match(src("../lib/copy.ts"), /toast\("Copied"\)/);
  // no item of its own: only what it found, and Copy
  assert.equal((menu.match(/<MenuItem/g) || []).length, 1);
  assert.doesNotMatch(menu, /\.hear\(|playReplay|onMove|retune/);
  // where nothing in sight can be done, no menu: it closes without drawing
  assert.match(
    menu,
    /if \(\+\+tries < 6\) frame = requestAnimationFrame\(look\);\s*else menu\.close\(false\);/,
  );
  // looked for two frames on: what the click showed has drawn, the parts that ask the server too
  assert.match(
    menu,
    /frame = requestAnimationFrame\(\(\) => \{\s+frame = requestAnimationFrame\(look\);\s+\}\);/,
  );
});
