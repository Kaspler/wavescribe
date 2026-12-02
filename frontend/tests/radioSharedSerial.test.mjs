// A dongle whose serial another on USB has too (the server's `shared`): Wavescribe opens a dongle
// by its serial, so it can't tell those apart. My setup says so in place of Use it, with the
// hardware guide, and the one-press Use it on Radio takes only one with its own serial.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const at = (f) => readFileSync(new URL(`../../${f}`, import.meta.url), "utf8");
const rx = at("frontend/src/manage/Receivers.tsx");

test("the server says which dongles share a serial, for each it lists", () => {
  assert.match(
    at("src/wavescribe/sources/sdr.py"),
    /return \[\{\*\*d, "shared": serials\.count\(d\["serial"\]\) > 1\} for d in _listed\[2\]\]/,
  );
  assert.match(at("frontend/src/radio/data.ts"), /\n {2}shared\?: boolean;\n\}/);
});

test("My setup: a shared one says so where Use it would be, with the hardware guide; Use it isn't offered for it", () => {
  assert.match(rx, /export const SHARED_GUIDE = "HARDWARE\.md#first-steps-with-the-dongles";/);
  assert.match(
    rx,
    /<>\s*Shares its serial with another receiver: give each its own first \(\s*<a className="rd-link" href=\{docUrl\(SHARED_GUIDE\)\}>\s*hardware guide\s*<\/a>\s*\)\.\s*<\/>/,
  );
  assert.match(rx, /\{d\.shared && <span className="rd-sub">\{SHARED_SERIAL\}<\/span>\}/);
  assert.match(
    rx,
    /\{!d\.shared && \(\n\s+<ActButton\s+size="sm"\s+icon="plus"\s+done="Receiver added"\n\s+run=\{async \(\) => \{\s+await makeReceiver\(d\.serial, taken\);\s+await onAdded\(\);\s+\}\}\s*>\n\s+Use it\n/,
  );
  // two with one serial are two rows, each its own
  assert.match(rx, /\{dongles\.map\(\(d, i\) => \(\n\s+<tr key=\{`\$\{d\.serial\}-\$\{i\}`\}>/);
  assert.match(
    rx,
    /plugged\s+in\.\{usable && " Use one; what it listens to can be changed afterwards\."\}/,
    "no Use one where none can be",
  );
  // the guide it points at says how
  const hw = at("docs/HARDWARE.md");
  assert.match(hw, /\n## First steps with the dongles\n/);
  assert.match(hw, /\*\*A unique serial per dongle\.\*\*/);
});

test("Radio's one press uses only one with its own serial, and says so where every one shares", () => {
  assert.match(rx, /const usable = dongles\.filter\(\(d\) => !d\.shared\);/);
  assert.match(rx, /then\(await makeReceiver\(usable\[0\]\.serial, \[\]\)\)/);
  assert.doesNotMatch(rx, /makeReceiver\(dongles\[0\]\.serial/);
  assert.match(
    rx,
    /USB receivers are plugged in, but each shares its serial with\s+another: give each its own first/,
  );
});
