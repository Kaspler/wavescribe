// Adding a station on a receiver lent there (Hear it or a look) keeps the loan as its place: the
// Radio line says what that stopped, with Undo, as for any move. And the Selected panel's Hear it
// asks what the server asks first (the receiver it takes stops something meanwhile), as a click
// on the picture does, never a silent no. Asked to stop a station to move the receiver, Add can
// still add the new one to wait.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { KEPT_MOVE_TOPIC, takeKeptMove, tellKeptMove } from "../src/radio/keptMove.ts";
import { barText, movedBar } from "../src/radio/moved.ts";
import { on } from "../src/lib/store.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

/** An add's answer where receiver A, lent to FM to listen, stays there to write it. */
const ADDED = {
  id: "harbour",
  name: "Harbour FM",
  receiver: { id: "a", center_mhz: 92.6, moved: true },
  loan_kept: {
    receiver: "a",
    stopped: [{ id: "relay", name: "Hilltop Relay" }],
    moved: {
      receiver: { id: "a", center_mhz: 92.6, moved: true },
      stopped: [{ id: "relay", name: "Hilltop Relay" }],
      started: [],
      handed: [],
      failed: [],
      instead: null,
      undo: { center_mhz: 145.0 },
    },
  },
};

test("an add that kept a loan tells the Radio line what it stopped, with Undo, once", () => {
  let told = 0;
  const off = on(KEPT_MOVE_TOPIC, () => told++);
  tellKeptMove(ADDED);
  off();
  assert.equal(told, 1);
  const r = takeKeptMove();
  assert.deepEqual(
    [r.receiver.id, r.receiver.center_mhz, r.stopped.map((x) => x.name), r.undo],
    ["a", 92.6, ["Hilltop Relay"], { center_mhz: 145.0 }],
  );
  assert.match(barText(movedBar(r)), /Hilltop Relay/);
  assert.ok(movedBar(r).acts.some((a) => a.act.kind === "undo"));
  assert.equal(takeKeptMove(), null);
});

test("an add with no loan kept tells nothing", () => {
  let told = 0;
  const off = on(KEPT_MOVE_TOPIC, () => told++);
  tellKeptMove({ ...ADDED, loan_kept: null });
  tellKeptMove({ id: "x" });
  tellKeptMove(null);
  off();
  assert.equal(told, 0);
  assert.equal(takeKeptMove(), null);
});

test("Add as a station tells it, and the Radio screen says it in its move line", () => {
  assert.match(
    src("shell/KeepDialog.tsx"),
    /closeKeep\(\);\n(\s*\/\/[^\n]*\n)*\s*tellKeptMove\(made\);/,
  );
  assert.match(src("radio/Screen.tsx"), /on\(KEPT_MOVE_TOPIC, \(\) => keptMoveNow\.current\(\)\)/);
  assert.match(
    src("radio/Screen.tsx"),
    /const r = takeKeptMove\(\);[\s\S]{0,300}showBar\(movedBar\(r, opts\)/,
  );
});

test("the Selected panel's Hear it goes by the rules a click does, so what the server asks is asked", () => {
  const s = src("radio/Screen.tsx");
  assert.match(
    s,
    /const panelEar: typeof ear = \{\s*\.\.\.ear,\s*hear: \(req\) => \{[\s\S]{0,500}hearByRules\(\s*hearDeps,/,
  );
  assert.match(s, /ear=\{panelEar\}\s+onMove=/);
});

test("asked to stop a station to move the receiver, Add can still add it to wait, nothing moved", () => {
  const s = src("shell/KeepDialog.tsx");
  assert.match(
    s,
    /run=\{\(\) => keep\(false, true\)\}>\s*Add it to wait for a receiver\s*<\/ActButton>/,
  );
  assert.match(s, /as unknown as KeptStation,\s+wait \? "any" : device,\s+chosen,?\s*\);/);
});
