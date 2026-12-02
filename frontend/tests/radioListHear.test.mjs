// Hear it in the narrow list (a phone, or a narrow window on the Mac itself): the panel's own
// Hear, with the same tick, words and "Move C there", worked out in one place for both; a reader
// on another machine still gets no control.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
const list = src("List.tsx"),
  panel = src("Panel.tsx"),
  hear = src("Hear.tsx");
const part = (s, from, to) =>
  s.slice(s.indexOf(from), to ? s.indexOf(to, s.indexOf(from)) : undefined);

test("the panel and the list offer Hear it from one rule: a fact in its place, the tick where its kind or the server asks, any free receiver offered", () => {
  const rule = part(hear, "export function hearHere(", "\n}\n");
  assert.match(rule, /hearRule\(o\.cls, o\.policies\)/);
  assert.match(rule, /o\.ear\.m\.missing === false/);
  assert.match(
    rule,
    /r\?\.code === "acknowledge" && sameMhz\(r\.mhz, o\.mhz\) \?\s+\(?\s*r\.says \?\? null\s*\)?\s+: null/,
  );
  assert.match(rule, /const tick = on \?\s+\(?\s*rule\.tick \?\? asked\s*\)?\s+: null;/);
  assert.match(rule, /jobs\[rx\.id\]\?\.free \|\| o\.jobs\[rx\.id\]\?\.movable/);
  for (const [name, s] of [
    ["panel", panel],
    ["list", list],
  ]) {
    assert.match(s, /hearHere\(\{/, name);
    assert.doesNotMatch(s, /\bhearRule\(/, `${name} has no rule of its own`);
    // never greyed out for the tick or a free receiver: pressed, it points at what it needs
    assert.match(
      s,
      /<HearButton\s+\{\.\.\.hp\}\s+view=\{hv\}\s+onBlocked=\{\(w\) => told\.tell\(w === "tick" \? "rd-[a-z]+-tick" : "rd-[a-z]+-free"\)\}\s+secondary=\{stay && offer\}\s+\/>/,
      name,
    );
    assert.match(s, /<HearLines \{\.\.\.hp\} view=\{hv\} onMove=/, name);
    // the same tick, the server's sentence as hearHere gives it, never the page's own, with the
    // kind's warning beside it
    assert.match(
      s,
      /<ListenTick\s+id="rd-[a-z]+-tick"\s+says=\{(asks|tick)\}\s+warning=\{warning\}\s+checked=\{ok\}\s+onChange=\{setOk\}\s+told=\{told\}\s+\/>/,
      name,
    );
    // where a fact rules hearing and adding out, it is said in their place: no dead button
    assert.match(s, /<p className="rd-fact">\{fact\}<\/p>/, name);
    assert.doesNotMatch(s, /I may receive/, name);
  }
});

test("only the list on the Mac itself hears and moves: the ear's watcher once, the move's line in the move's own words; the reader's list has none of it", () => {
  const local = part(list, "function LocalList()", "\nfunction LocalRows("),
    remote = part(list, "function RemoteList()");
  assert.match(local, /const ear = useEar\(\);/);
  assert.equal(local.match(/\{ear\.watch\}/g)?.length, 1);
  assert.match(local, /moveReceiver\(rx, c\)/);
  assert.match(local, /barText\(movedBar\(r, \{ live: liveOf \}\)\)/);
  assert.match(local, /barText\(\s*refusedBar\(\s*rx,\s+c,\s+/);
  // its own move isn't told as a cover going back by itself
  assert.match(
    local,
    /useCoverReturns\(\s*v\?\.receivers,\s+\(id\) => Date\.now\(\) - \(own\.current\[id\] \?\? 0\) < OWN_MOVE_MS,?\s*\)/,
  );
  for (const word of ["useEar", "GoTo", "HearButton", "moveReceiver", "AtSection"])
    assert.doesNotMatch(remote, new RegExp(word), word);
  assert.doesNotMatch(part(list, "function RemoteRows("), /HearButton|moveReceiver|onMove/);
});

test("a frequency gone to has its own tick: the list's section is keyed by the frequency", () => {
  assert.match(list, /<AtSection\s+key=\{at\.mhz\}\s+/);
  assert.match(part(list, "function AtSection("), /const \[ok, setOk\] = useState\(false\);/);
});
