// Text size, theme, look, waterfall colours and the stations shown, as each device keeps them in
// its own browser: the defaults on a new one, a choice brought back on the next visit, and
// storage that is unreadable or blocked (docs/FEATURES.md, Read and listen).
import assert from "node:assert/strict";
import { test } from "node:test";

const KEY = "wavescribe.prefs";

/** A device: its browser's storage (`blocked` throws as a private window may), the page it
 * applies the choices to, and a fresh copy of the module that reads them on load. */
let copy = 0;
async function device(box = new Map(), { blocked = false } = {}) {
  const no = () => {
    throw new Error("storage is blocked");
  };
  globalThis.localStorage = blocked
    ? { getItem: no, setItem: no, removeItem: no }
    : {
        getItem: (k) => box.get(k) ?? null,
        setItem: (k, v) => box.set(k, String(v)),
        removeItem: (k) => box.delete(k),
      };
  const root = { dataset: {} };
  globalThis.document = { documentElement: root, querySelectorAll: () => [] };
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
  const prefs = await import(`../src/lib/prefs.ts?copy=${++copy}`);
  return { prefs, box, root };
}

const DEFAULTS = { size: "m", theme: "", look: "chart", fall: "", hidden: [] };
const chosen = ({ P }) => ({
  size: P.size,
  theme: P.theme,
  look: P.look,
  fall: P.fall,
  hidden: P.hidden,
});

test("a new device starts at medium, the system's theme, Chart, all shown", async () => {
  const { prefs } = await device();
  assert.deepEqual(chosen(prefs), DEFAULTS);
  assert.equal(prefs.fallOf(), "sea", "the waterfall takes Chart's own colours");
  assert.equal(prefs.visible("a"), true);
});

test("what a device chose comes back on its next visit, and stays on it", async () => {
  const { prefs, box, root } = await device();
  prefs.setPrefs({ size: "xl", theme: "dark", look: "warm", fall: "sea", hidden: ["b"] });
  assert.deepEqual(root.dataset, { size: "xl", theme: "dark", look: "warm", fall: "sea" });

  const again = await device(box); // the same browser, the page opened again
  assert.deepEqual(chosen(again.prefs), {
    size: "xl",
    theme: "dark",
    look: "warm",
    fall: "sea",
    hidden: ["b"],
  });
  assert.equal(again.prefs.fallOf(), "sea", "the chosen colours over Warm's own");
  assert.equal(again.prefs.visible("b"), false);
  assert.equal(again.prefs.visible("a"), true);
  again.prefs.applyLook();
  assert.deepEqual(again.root.dataset, root.dataset);

  const other = await device(); // another device: its own storage, nothing chosen there
  assert.deepEqual(chosen(other.prefs), DEFAULTS);
  assert.equal(other.prefs.visible("b"), true);
});

test("back to the system's theme and the look's colours clears them", async () => {
  const { prefs, root } = await device();
  prefs.setPrefs({ theme: "light", look: "carbon", fall: "warm" });
  assert.deepEqual(root.dataset, { size: "m", theme: "light", look: "carbon", fall: "warm" });
  prefs.setPrefs({ theme: "", look: "chart", fall: "" });
  assert.deepEqual(root.dataset, { size: "m" });
  assert.equal(prefs.fallOf(), "sea");
});

test("a stored value the page can't read leaves the defaults", async () => {
  for (const stored of ["{not json", "null", "[]", "7"]) {
    const { prefs } = await device(new Map([[KEY, stored]]));
    assert.deepEqual(chosen(prefs), DEFAULTS, stored);
  }
});

test("an older device's choices keep what they name and default the rest", async () => {
  const { prefs } = await device(new Map([[KEY, JSON.stringify({ size: "l", src: true })]]));
  assert.deepEqual(chosen(prefs), { ...DEFAULTS, size: "l" });
  assert.equal(prefs.P.src, true);
});

test("a look no longer offered is shown as Chart, with Chart's colours", async () => {
  const { prefs, root } = await device(new Map([[KEY, JSON.stringify({ look: "neon" })]]));
  prefs.applyLook();
  assert.equal(root.dataset.look, undefined);
  assert.equal(prefs.lookOf(prefs.P.look).value, "chart");
  assert.equal(prefs.fallOf(), "sea");
});

test("storage blocked: the defaults, and a choice is still applied", async () => {
  const { prefs, root } = await device(new Map(), { blocked: true });
  assert.deepEqual(chosen(prefs), DEFAULTS);
  prefs.setPrefs({ size: "s", hidden: ["a"] });
  assert.equal(root.dataset.size, "s");
  assert.equal(prefs.visible("a"), false);
});
