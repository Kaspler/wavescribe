// Opening My setup at one receiver (Radio's receiver menu, or the lane of one not plugged in): the
// receiver is taken once My setup is on screen, never in a render, since React can throw a render
// away (the first visit in a session renders My setup while its code arrives) and the receiver
// would be lost with it. Made-up receiver ids only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

globalThis.location ??= { hash: "" };
const { showReceiver, takeReceiver, useShownReceiver } = await import("../src/radio/setup/at.ts");
const { renderToStaticMarkup: render } = await import("react-dom/server");
const { createElement: h } = await import("react");

test("the receiver asked for is taken once", () => {
  showReceiver("b");
  assert.equal(location.hash, "#/radio/setup");
  assert.equal(takeReceiver(), "b");
  assert.equal(takeReceiver(), null);
});

test("a render that never reaches the screen leaves the receiver for the one that does", () => {
  const shown = [];
  const Probe = ({ ready }) => {
    useShownReceiver(ready, (id) => shown.push(id));
    return null;
  };
  showReceiver("c");
  render(h(Probe, { ready: true })); // rendered, never committed: no effect runs
  render(h(Probe, { ready: false }));
  assert.deepEqual(shown, []);
  assert.equal(takeReceiver(), "c");
});

test("My setup takes it through the hook, not while rendering", () => {
  const src = readFileSync(new URL("../src/radio/setup/MySetup.tsx", import.meta.url), "utf8");
  assert.match(src, /useShownReceiver\(!!setup,/);
  assert.doesNotMatch(src, /takeReceiver/);
});
