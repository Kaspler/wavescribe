// #/radio/at/<mhz>[/<kind>] on the Radio page: arriving selects the frequency (with the kind the
// address names) and puts the focus on its Hear it; nothing starts, no receiver moves; the address
// gives way to #/radio once something else is shown, so the same link works again. And a Listen
// elsewhere on the page now opens Radio there, never Tune by hand.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const body = (s, start) => {
  const i = s.indexOf(start);
  assert.ok(i >= 0, start);
  return s.slice(i, s.indexOf("\n  });", i) + 5);
};

test("arriving: the frequency selected with its kind, the focus on Hear it; no sound, no move", () => {
  const screen = src("radio/Screen.tsx"),
    list = src("radio/List.tsx");
  const wide = body(screen, "const at = useArrival(hash, !!v, (a) => {");
  assert.match(
    wide,
    /setSel\(a\.mode \? \{ t: "freq", mhz: a\.mhz, mode: a\.mode \} : \{ t: "freq", mhz: a\.mhz \}\)/,
  );
  // the focus once the panel shows what was arrived at, not the frequency shown before
  assert.match(
    screen,
    /if \(!focusNext\.current\) return;\s*focusNext\.current = false;\s*requestAnimationFrame\(\(\) => focusHear\("\.rd-panel", "\.rd-panel \.rd-bhead h2"\)\);\s*\}, \[sel\]\);/,
  );
  const narrow = body(list, "const arrival = useArrival(hash, !!v, (a) => {");
  assert.match(narrow, /show\(a\.mhz, a\.mode \?\? null\)/);
  assert.match(list, /focusHear\("#rd-sv-at", "#rd-sv-at h2"\);\s*\}\);\s*\}, \[arrived\]\);/);
  for (const b of [wide, narrow])
    assert.doesNotMatch(b, /\.hear\(|\.retune\(|moveReceiver|onMove|send\(/);
  // the kind the address names is the kind heard there
  assert.match(src("radio/Panel.tsx"), /mode = p\.want \?\? b\?\.mode \?\? h\?\.mode \?\? null/);
  assert.match(list, /mode = at\.kind \?\? b\?\.mode \?\? h\?\.mode \?\? null/);
});

test("the address stays while its frequency is shown, then gives way to #/radio without a step back", () => {
  const hear = src("radio/Hear.tsx");
  const hook = hear.slice(
    hear.indexOf("export function useArrival"),
    hear.indexOf("const AT_PREFIX"),
  );
  assert.match(
    hook,
    /useEffect\(\(\) => \{\s*if \(!ready \|\| !at\) return;\s*shown\.current = at\.mhz;\s*show\(at\);\s*\}, \[hash, ready\]\);/,
  );
  assert.match(hook, /if \(shown\.current == null \|\| still\) return;/);
  // to Radio, or to Events where the map shows that (a link from Read with its moment)
  assert.match(hook, /leave\(still: boolean, to: string = RADIO_HASH\)/);
  assert.match(hook, /history\.replaceState\(history\.state, "", to\);/);
  assert.doesNotMatch(hook, /location\.hash =|pushState/);
  // Hear it is waited for a few frames (the ear may not have answered), else the heading
  assert.match(hear, /export function focusHear\(root: string, fallback: string, frames = 45\)/);
  // where its kind asks first: the tick before it
  assert.match(hear, /if \(tick\) return tick\.focus\(\);/);
});

test("Listen elsewhere opens Radio at the frequency, with its kind; nothing is left for Tune by hand", () => {
  const api = src("manage/api.ts");
  const fn = api.slice(
    api.indexOf("export function listenTo"),
    api.indexOf("}\n", api.indexOf("export function listenTo")) + 1,
  );
  assert.match(fn, /location\.hash = radioAt\(mhz, mode\);/);
  assert.doesNotMatch(fn, /sessionStorage|#\/listen/);
});
