// The shortcuts list (? anywhere) names the keys the page really takes, Radio's among them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("Radio's keys for hearing by hand are listed as Selected's Details takes them", () => {
  const app = src("App.tsx"),
    hear = src("radio/HearDetails.tsx");
  // the step, ten steps with Shift, and the next signal with Option
  assert.match(hear, /k\.shiftKey \? 10 : 1/);
  assert.match(hear, /k\.altKey \? jump!\(mhz, dir\)/);
  for (const row of [
    "Step the frequency up",
    "Step it down",
    "Ten steps at once",
    "The next signal that way",
  ])
    assert.ok(app.includes(`"${row}"`), row);
  assert.match(app, /<Kbd>⌥<\/Kbd> with them\s*<\/>,\s+"The next signal that way"/);
});

test("the list names no place that is gone", () => {
  const keys = src("App.tsx").split("function Shortcuts")[1] || "";
  assert.ok(keys.length > 0, "the Shortcuts dialog is in App.tsx");
  assert.doesNotMatch(keys, /\bListen\b|\bFind\b/);
});

test("Radio's keys on the map are listed, each one the page takes", () => {
  const app = src("App.tsx"),
    map = src("radio/Map.tsx");
  const group = app.slice(
    app.indexOf("const map: [React.ReactNode, string][] = ["),
    app.indexOf("// Radio takes these while a frequency is heard by hand"),
  );
  for (const row of [
    "Move the receiver whose window has the focus, half a window",
    "Move it band by band",
    "Go to a frequency, starting with that digit",
    "Move what you hear, while something plays; Shift for ten steps",
    "Stop what you hear",
    "Zoom the scale in or out",
    "The whole scale",
  ])
    assert.ok(group.includes(`"${row}"`), row);
  assert.match(app, /<h3>Radio, on the map<\/h3>\s*<dl>\s*\{map\.map\(/);
  // and the page takes them
  assert.match(map, /e\.key === "PageUp" \|\| e\.key === "PageDown"\s+\? bandTravel\(/);
  assert.match(src("radio/goto.ts"), /\(\?:Digit\|Numpad\)\(\[1-9\]\)/);
  assert.match(
    src("components/NowPlaying.tsx"),
    /if \(!stepping \|\| k\.metaKey \|\| \(k\.key !== "ArrowUp" && k\.key !== "ArrowDown"\)\) return;/,
  );
  assert.match(
    map,
    /if \(e\.key === "\+" \|\| e\.key === "="\) zoom\(1\);\s*else if \(e\.key === "-" \|\| e\.key === "_"\) zoom\(-1\);\s*else if \(e\.key === "0"\) whole\(\);/,
  );
});
