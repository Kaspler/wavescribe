// A first visit to Radio, fixed: the plan sheet with nothing found leads to a look
// around; Add a receiver in the narrow list is the bar's own popover; an antenna whose length
// isn't said asks for it once, under Your antennas; the receiver menu's watch line; a chosen
// receiver's actions in Selected, the same list as its menu; a free lane, the scale's foot and the
// time axis in plain words; "Where you are" in My setup and Look around. Made-up names only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

// the page's modules import each other without an extension, as Vite resolves them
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
const { antennaLine, lightOf } = await import("../src/radio/reach.ts");
const { lengthUnsaid } = await import("../src/radio/setup/model.ts");
const { rxMenuItems } = await import("../src/radio/rxitems.ts");
const { regionWords } = await import("../src/radio/look.ts");
const { bottomNote } = await import("../src/radio/words.ts");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("the plan sheet with nothing found: the server's one line and Look around for me, nothing to tick or start", () => {
  const s = src("radio/PlanSheet.tsx");
  assert.match(
    s,
    /if \(!cur\.found\.finds\.length && !cur\.found\.asks_first\.length\) \{\s*return \(\s*<div className=\{`rd-la rd-plan\$\{phone \? " rd-phone" : ""\}`\}>\s*\{back\}\s*\{title\}\s*<p className="rd-la-lead">\{cur\.found\.words\}<\/p>\s*<div className="rd-la-go">\s*<a className="btn btn-primary" href=\{LOOK_HASH\}>\s*Look around for me\s*<\/a>\s*<\/div>\s*<\/div>/,
  );
  // something found but nothing to tick: no tick prompt, no Start
  assert.match(s, /const tickable = rows\.now\.length \+ rows\.choose\.length > 0;/);
  assert.match(
    s,
    /\{tickable && " Tick what you want; the picture shows where the receivers would go\."\}/,
  );
  assert.match(
    s,
    /\{tickable && \(\s*<div className="rd-la-go">\s*<Button\s+variant="primary"\s+icon="check"/,
  );
  // the Mac's capacity line, null now where it isn't measured: nothing for it
  assert.match(
    s,
    /\[cur\.capacity\.receivers, cur\.capacity\.mac\]\.filter\(Boolean\)\.join\(" "\)/,
  );
});

test("Add a receiver in the narrow list opens the bar's popover, the serial number behind its own link", () => {
  const l = src("radio/List.tsx");
  assert.match(l, /import \{ AddReceiver \} from "\.\/AddReceiver";/);
  assert.doesNotMatch(l, /setup\/add/);
  // near an edge, the popover slides back inside the window
  assert.match(
    src("radio/AddReceiver.tsx"),
    /style=\{shift \? \{ translate: `\$\{shift\}px 0` \} : undefined\}/,
  );
});

test("an antenna whose length isn't said: its line once, under Your antennas, opening its length", () => {
  assert.equal(lengthUnsaid({ size_known: false }), true);
  assert.equal(lengthUnsaid({ size_known: true }), false);
  assert.equal(lengthUnsaid({ size_known: null }), false, "a kind without a length");
  assert.equal(lengthUnsaid(null), false);
  const row = (band, level) => ({ band, level, why: `why ${band}`, score: null, fit: null });
  const KINDS = [
    {
      key: "whip",
      name: "Magnetic whip",
      group: null,
      picture: "whip",
      size: {
        min_cm: 10,
        max_cm: 200,
        step_cm: 1,
        default_cm: 60,
        label: "length",
        assumed: false,
      },
      suits_mhz: null,
      weak_mhz: null,
      note: null,
    },
  ];
  const unsaid = { id: "w1", name: "Window whip", kind: "whip", size_cm: null, size_known: false };
  const A = {
    id: "a",
    antenna: "w1",
    reach: [row("x1", "likely")],
    texts: { tuned: "Strong ones are likely at any length. Give its length.", place: null },
  };
  const B = { ...A, id: "b" };
  const l = antennaLine([A, B], [unsaid], KINDS, null, lightOf([A, B], null));
  assert.equal(l.tail, "", "the banner names the antenna, and asks nothing of its length");
  assert.equal(l.note, null, "nor on its hover");
  const said = antennaLine(
    [A],
    [{ ...unsaid, size_cm: 60, size_known: true }],
    KINDS,
    null,
    lightOf([{ ...A, texts: { tuned: "Tuned for about 125 MHz.", place: null } }], null),
  );
  assert.equal(
    said.note,
    "Tuned for about 125 MHz.",
    "with its length said, its hover says what it is tuned for",
  );
  const y = src("radio/setup/Yours.tsx");
  assert.match(
    y,
    /\{lengthUnsaid\(a\) && a\.texts\?\.tuned && \(\s*<button\s+type="button"\s+className="rd-link su-ant-len"[^>]*onClick=\{\(\) => \{\s+setOpen\(false\);\s+setAt\(a\.id\);\s+\}\}\s*>\s*\{a\.texts\.tuned\}\s*<\/button>/,
  );
  assert.match(y, /<AntennaPicker\s+setup=\{setup\}\s+at=\{at\}/);
  const p = src("radio/setup/Picker.tsx");
  assert.match(
    p,
    /const current = antennas\.find\(\(a\) => a\.id === \(at \?\? me\?\.antenna\)\) \|\| null;/,
  );
  assert.match(
    p,
    /\(at && root\.current\?\.querySelector<HTMLElement>\(`\[id="ant-len-\$\{tag\}"\]`\)\)/,
    "opened at its length",
  );
  assert.match(
    p,
    /\{a\.texts\?\.tuned && !lengthUnsaid\(a\) && <span className="m-hint">\{a\.texts\.tuned\}<\/span>\}/,
    "not under each receiver",
  );
  assert.match(
    src("radio/setup/MySetup.tsx"),
    /const tuned = preview \? preview\.tuned : lengthUnsaid\(a\) \? null : \(?cur\?\.texts\?\.tuned \?\? null\)?;/,
  );
});

test("the receiver menu's watch line says where it goes and what to press there", () => {
  const job = {
    words: "free",
    writing: [],
    showing: [],
    hearing: null,
    trouble: null,
    movable: true,
    free: true,
    aside: null,
  };
  const ctx = {
    band: { id: "2m", name: "Amateurs 2 m" },
    watches: true,
    look: null,
    otherScan: null,
    paused: false,
  };
  assert.equal(
    rxMenuItems("a", job, ctx).find((i) => i.key === "watch").line,
    "Opens Amateurs 2 m; press Watch this band there to start it.",
  );
  assert.equal(
    rxMenuItems("a", job, { ...ctx, band: null }).find((i) => i.key === "watch").line,
    "Opens a band; press Watch this band there to start it.",
  );
});

test("a chosen receiver's panel offers its menu's items, from the one list", () => {
  const m = src("radio/RxMenu.tsx");
  assert.match(
    m,
    /export function useRxActs\(id: string \| null, o: RxActsOpts, ask: \(id: string\) => void\)/,
  );
  assert.match(
    m,
    /export function RxMenu\(\{ menu, \.\.\.o \}: RxActsOpts & \{ menu: MenuApi \}\)/,
  );
  assert.match(m, /export function RxActions\(/);
  assert.equal((m.match(/rxMenuItems\(/g) ?? []).length, 1, "one list feeds both");
  const s = src("radio/Screen.tsx");
  assert.match(s, /<RxMenu menu=\{rxMenu\} \{\.\.\.rxActs\} \/>/);
  assert.match(s, /rxActs=\{rxActs\}\s+\/>/);
  // a press shows why it can't be done there, never a greyed button
  assert.doesNotMatch(m.split("export function RxActions")[1], /disabled=/);
});

test("a free lane, the scale's foot and the time axis in plain words", () => {
  const lane = src("radio/Lane.tsx");
  // the caption is a state; only its spoken label says nothing of it is kept
  assert.doesNotMatch(lane, /\{viewing \? " · what it shows isn't kept" : ""\}/);
  assert.match(lane, /\$\{viewing \? ", what it shows isn't kept" : ""\}/);
  assert.doesNotMatch(lane, /shown while you look/);
  assert.equal(bottomNote(24), "24 MHz");
  assert.match(
    src("radio/Map.tsx"),
    /<div\s+className="rd-tb-time"\s+role="group"\s+aria-label="Time: newest on the right"\s+title="Time: newest on the right"\s*>/,
  );
});

test("one label, Where you are, with the band plan as its detail, in My setup and Look around", () => {
  assert.equal(
    regionWords("cept", "locale"),
    "band plan for Europe (CEPT), from this Mac's region.",
  );
  assert.match(
    src("radio/LookAround.tsx"),
    /<b>Where you are<\/b> · \{regionWords\(v\.region, v\.region_source\)\}/,
  );
  const my = src("radio/setup/MySetup.tsx");
  assert.match(my, /\{first \? "3\. Where you are" : "Where you are"\}/);
  assert.doesNotMatch(my, /Band names/);
  assert.match(src("radio/setup/checkWords.ts"), /tries: \["Check Where you are, below\."\]/);
});
