// Go to a frequency: what a person types, read as MHz, or why it can't be gone to.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { goTo } from "../src/radio/goto.ts";

const ONE = [[[24, 1766]]];
const THREE = [[[24, 1766]], [[24, 1766]], [[24, 1766]]];

test("takes a frequency as a person types it, in MHz to the hertz", () => {
  for (const [typed, mhz] of [
    ["101.5", 101.5],
    ["101,5", 101.5],
    ["101.5 MHz", 101.5],
    ["101.5mhz", 101.5],
    ["  101.5  ", 101.5],
    ["446.00625", 446.00625],
    ["145500 kHz", 145.5],
    ["145 500 kHz", 145.5],
    ["145500khz", 145.5],
    ["1.09 GHz", 1090],
    ["1090", 1090],
    ["92", 92],
    ["92.", 92],
    ["162025000 Hz", 162.025],
    ["118.0000001", 118],
  ])
    assert.deepEqual(goTo(typed, THREE), { mhz }, typed);
});

test("nothing typed is nothing; anything else that isn't a frequency is said so, plainly", () => {
  assert.equal(goTo("", THREE), null);
  assert.equal(goTo("   ", THREE), null);
  for (const typed of [
    "abc",
    "101.5 FM",
    "FM 101.5",
    "-5",
    "1.0.1",
    "101 5",
    "ch 3",
    "101,5,5",
    "1e3",
  ]) {
    const r = goTo(typed, THREE);
    assert.ok(r && "error" in r, typed);
    assert.match(
      r.error,
      /^“.+” isn't a frequency\. Type one such as 101\.5 or 145500 kHz\.$/,
      typed,
    );
  }
  assert.equal(
    goTo("a very long thing that is not a frequency at all", THREE).error,
    "“a very long thing that…” isn't a frequency. Type one such as 101.5 or 145500 kHz.",
  );
});

test("a comma before three digits is a decimal mark when that is in reach, else said as a thousands mark", () => {
  assert.deepEqual(goTo("101,500", THREE), { mhz: 101.5 }); // as many write 101.5
  assert.deepEqual(goTo("145,500 kHz", THREE), {
    error:
      "145.5 kHz is below what the receivers reach: 24 to 1766 MHz. If you meant 145500 kHz, type it without the comma.",
  });
  assert.deepEqual(goTo("1,090 MHz", THREE), {
    error:
      "1.09 MHz is below what the receivers reach: 24 to 1766 MHz. If you meant 1090 MHz, type it without the comma.",
  });
  // out of reach either way: no hint; and only a comma before exactly three digits is one
  assert.deepEqual(goTo("3,500 kHz", THREE), {
    error: "3.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("14,50 kHz", THREE), {
    error: "14.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
});

test("past what the receivers reach, it says so and what they reach", () => {
  assert.deepEqual(goTo("7.1", THREE), {
    error: "7.1 MHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("2400", THREE), {
    error: "2400 MHz is above what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("2.4 GHz", ONE), {
    error: "2.4 GHz is above what the receiver reaches: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("145.5 kHz", THREE), {
    error: "145.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  // a number too high for MHz that is in reach as kHz: what to type for it
  assert.deepEqual(goTo("145500", THREE), {
    error:
      "145500 MHz is above what the receivers reach: 24 to 1766 MHz. If you meant kHz, type 145500 kHz.",
  });
  // a gap between what the tuners reach, and reaches joined across receivers
  const gap = [
    [
      [52, 1100],
      [1250, 2200],
    ],
    [[24, 1766]],
  ];
  assert.deepEqual(goTo("1900", gap), { mhz: 1900 });
  assert.deepEqual(goTo("2300", gap), {
    error: "2300 MHz is above what the receivers reach: 24 to 2200 MHz.",
  });
  const holes = [
    [
      [52, 1100],
      [1250, 2200],
    ],
  ];
  assert.deepEqual(goTo("1200", holes), {
    error: "No receiver reaches 1200 MHz: it reaches 52 to 1100 and 1250 to 2200 MHz.",
  });
  assert.deepEqual(goTo("30", holes), {
    error: "30 MHz is below what the receiver reaches: 52 to 1100 and 1250 to 2200 MHz.",
  });
  // the ends are in reach; with no receiver known, anything is taken
  assert.deepEqual(goTo("24", THREE), { mhz: 24 });
  assert.deepEqual(goTo("1766", THREE), { mhz: 1766 });
  assert.deepEqual(goTo("3000", []), { mhz: 3000 });
});

test("the field sits at the head of the dial and in the phone list's head, typed into in spite of the dial's no-select", () => {
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  const list = readFileSync(new URL("../src/radio/List.tsx", import.meta.url), "utf8");
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  assert.match(screen, /head=\{\s*<GoTo /);
  assert.match(list, /<Head\s+remote=\{false\}[\s\S]*?>\s*<GoTo\s+/);
  // the remote reader's head has none
  assert.match(list, /<Head remote \/>/);
  assert.match(css, /\.rd-dial \.rd-goto \.input \{[^}]*user-select: text/);
  // a frequency is shown as a click would show it, and nothing more: no hearing, no move
  const go = screen.slice(screen.indexOf("const goTo = "), screen.indexOf("const heard = v.heard"));
  assert.match(go, /setSel\(\{ t: "freq", mhz \}\)/);
  assert.doesNotMatch(go, /ear\.|send\(|onTravel/);
});

test("a frequency gone to is named to the hertz it needs, the same in the panel, the phone list's heading, what a screen reader hears and the bar", async () => {
  const { fmtMhz } = await import("../src/radio/words.ts");
  assert.equal(fmtMhz(goTo("446.00625", THREE).mhz, "nfm"), "446.00625");
  assert.equal(fmtMhz(goTo("145500 kHz", THREE).mhz, "nfm"), "145.500");
  assert.equal(fmtMhz(goTo("92,35", THREE).mhz, "wfm"), "92.35");
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  // the panel's heading is fmtMhz's; the list's heading and both spoken lines too
  assert.match(src("radio/Panel.tsx"), /const f = fmtMhz\(p\.mhz, mode\)/);
  assert.match(
    src("radio/List.tsx"),
    /const f = fmtMhz\(mhz, mode\);[\s\S]*title=\{`At \$\{f\} MHz`\}/,
  );
  assert.match(src("radio/List.tsx"), /return `\$\{fmtMhz\(mhz, /);
  assert.match(src("radio/Screen.tsx"), /return `\$\{fmtMhz\(mhz, b\?\.mode\)\} MHz/);
  // and the bar names what it plays with the Radio screen's words, not another rounding
  assert.match(
    src("components/NowPlaying.tsx"),
    /import \{ fmtMhz, policiesOf \} from "\.\.\/radio\/words";/,
  );
  assert.doesNotMatch(
    src("components/NowPlaying.tsx"),
    /import \{[^}]*\bfmtMhz\b[^}]*\} from "\.\.\/manage\/bands"/,
  );
});
