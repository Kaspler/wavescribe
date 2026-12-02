// A screen's file that fails to arrive is fetched once more, then the page reloads once, and only
// then does the error screen show.
import assert from "node:assert/strict";
import { test } from "node:test";
import { RELOAD_GUARD_MS, RELOAD_KEY, reloadOnce, retrying } from "../src/lib/retry.ts";

function page(stored = {}) {
  const kept = { ...stored };
  return {
    reloads: 0,
    waited: [],
    t: 1_000_000,
    kept,
    reload() {
      this.reloads++;
    },
    now() {
      return this.t;
    },
    get: (k) => (k in kept ? kept[k] : null),
    set: (k, v) => {
      kept[k] = v;
    },
    wait(ms) {
      this.waited.push(ms);
      return Promise.resolve();
    },
  };
}

const failing = (...outcomes) => {
  let calls = 0;
  const load = () => {
    const o = outcomes[calls++];
    return o instanceof Error ? Promise.reject(o) : Promise.resolve(o);
  };
  return { load, calls: () => calls };
};

test("a file that fails once arrives on the second try, with no reload", async () => {
  const p = page();
  const f = failing(new TypeError("Failed to fetch dynamically imported module"), "screen");
  assert.equal(await retrying(f.load, p)(), "screen");
  assert.equal(f.calls(), 2);
  assert.deepEqual(p.waited, [400]);
  assert.equal(p.reloads, 0);
});

test("one that fails twice reloads the page once instead of showing the error", async () => {
  const p = page();
  const f = failing(new TypeError("reset"), new TypeError("reset"));
  const pending = retrying(f.load, p)();
  let settled = false;
  pending.then(
    () => (settled = true),
    () => (settled = true),
  );
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(p.reloads, 1);
  assert.equal(settled, false); // the reload replaces the page: nothing to show meanwhile
});

test("a CSS preload isn't tried in place (it would come unstyled): the page reloads", async () => {
  const p = page();
  const f = failing(new Error("Unable to preload CSS for /assets/Screen-1.css"), "unstyled");
  retrying(f.load, p)();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(f.calls(), 1);
  assert.equal(p.reloads, 1);
});

test("after a reload for a file, a failure within the guard reaches the error screen", async () => {
  const p = page({ [RELOAD_KEY]: String(1_000_000 - 5_000) });
  const gone = new TypeError("Failed to fetch dynamically imported module");
  const f = failing(gone, gone);
  await assert.rejects(retrying(f.load, p)(), gone);
  assert.equal(p.reloads, 0);
  p.t += RELOAD_GUARD_MS;
  assert.equal(reloadOnce(p), true); // a later one may reload again
});

test("where nothing can be kept, it never reloads (no guard, so no loop)", () => {
  const p = page();
  p.set = () => {};
  assert.equal(reloadOnce(p), false);
  assert.equal(p.reloads, 0);
});
