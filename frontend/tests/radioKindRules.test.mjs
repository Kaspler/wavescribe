// What may be done with each kind of radio is the server's one table (kind_rules, radio/offers.py):
// the Radio page and Now playing read it (radio/offers.ts) and hold no sets of kinds of their own.
// Nothing is forbidden to the person: an act waits behind the kind's own tick, with its warning,
// or a fact is said in its place. The page never ticks for the person and never nudges.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import {
  foundWord,
  keptNothing,
  offering,
  quiet,
  settingOf,
  settingParts,
  UNLISTED,
  WHATS_KEPT,
} from "../src/radio/offers.ts";
import { kindFact, keptOf, offered, offerOf, openNow } from "../src/lib/kinds.ts";
import { policiesOf } from "../src/radio/words.ts";
import { lookLead } from "../src/radio/look.ts";
import { K, confirmationsWith, rulesWith } from "./kindTable.mjs";

const SRC = new URL("../src/", import.meta.url).pathname;
const files = (dir) =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(f) ? [p] : [];
  });
const PAGE = [
  ...files(join(SRC, "radio")),
  join(SRC, "components/NowPlaying.tsx"),
  join(SRC, "components/playingBar.ts"),
];

test("radio/ and Now playing hold no kind of radio of their own: no literal kind id in a condition, a set or a list", () => {
  const ids = /(["'`])(private|digital|utility)\1/g;
  for (const f of PAGE) {
    const lines = readFileSync(f, "utf8").split("\n");
    lines.forEach((line, i) => {
      if (line.trim().startsWith("//") || line.trim().startsWith("*")) return;
      for (const m of line.matchAll(ids)) {
        // the one name for what no band plan lists, given by the server's table
        if (
          f.endsWith("radio/offers.ts") &&
          /^export const UNLISTED = "private";$/.test(line.trim())
        )
          continue;
        assert.fail(`${f.slice(SRC.length)}:${i + 1}: ${m[0]} in "${line.trim()}"`);
      }
    });
  }
  assert.equal(UNLISTED, "private");
});

test("an offer is read as the table says: now, behind its tick in the server's sentence with the kind's warning, or its fact", () => {
  const P = policiesOf(K.policies, confirmationsWith());
  assert.deepEqual(offering(P, "broadcast", "hear"), { state: "open" });
  assert.deepEqual(offering(P, "private", "hear"), {
    state: "tick",
    after: "listen",
    says: K.says.private.listen,
    warning: K.kind_names.private.warning,
  });
  assert.deepEqual(offering(P, "private", "caught"), {
    state: "tick",
    after: "keep_more",
    says: K.says.private.keep_more,
    warning: K.kind_names.private.warning,
  });
  assert.deepEqual(offering(P, "digital", "add"), { state: "fact", fact: K.defaults.digital.fact });
  // scanning asks nothing of any kind
  for (const k of Object.keys(K.defaults))
    assert.deepEqual(offering(P, k, "scan"), { state: "open" }, k);
  // a kind or an act the table doesn't carry: nothing offered
  assert.deepEqual(offering(P, "no-such-kind", "hear"), { state: "none" });
  assert.deepEqual(offering({}, "broadcast", "hear"), { state: "none" });
  assert.equal(offerOf(null, "broadcast", "hear"), null);
  assert.equal(openNow(null, "broadcast", "hear"), false);
  // the person's own tick opens it
  const Y = policiesOf(K.policies, confirmationsWith(["private"]));
  assert.deepEqual(offering(Y, "private", "hear"), { state: "open" });
  assert.equal(openNow(Y, "private", "add"), true);
});

test("lib/kinds.ts: offered (now or behind its tick), open now, the fact and what is kept, from the raw table alone", () => {
  const R = rulesWith();
  assert.equal(offered(R, "private", "watch"), true);
  assert.equal(openNow(R, "private", "watch"), false);
  assert.equal(offered(R, "digital", "watch"), false);
  assert.equal(offered(R, "utility", "add"), true);
  assert.equal(
    kindFact(R, "digital"),
    "Wavescribe doesn't decode digital radio: it shows that a signal is there.",
  );
  assert.equal(kindFact(R, "private"), null);
  assert.equal(keptOf(R, "digital").line, "Frequency and time of each find kept");
  assert.equal(keptNothing(R, "private"), true);
  assert.equal(keptNothing(R, "digital"), false);
  assert.equal(keptNothing(R, "broadcast"), false);
  assert.equal(offered(R, "no-such-kind", "hear"), false);
  assert.equal(offered(null, "broadcast", "hear"), false);
  assert.equal(kindFact(R, null), null);
});

test("quiet on the dial (seen, never New or lit) is the table's marks_quiet, as the server keeps its marks", () => {
  const R = rulesWith();
  assert.deepEqual(
    Object.keys(K.defaults).filter((k) => quiet(R, k)),
    Object.keys(K.defaults).filter((k) => K.defaults[k].marks_quiet),
  );
  assert.deepEqual(
    Object.keys(K.defaults).filter((k) => quiet(R, k)),
    ["private"],
  );
  assert.equal(
    quiet(K.private_listen, "private"),
    false,
    "found once listening to it is confirmed",
  );
  assert.deepEqual(
    rulesWith(["private"]),
    K.private_listen,
    "the tests' confirmed table is the server's",
  );
  assert.equal(quiet(R, "no-such-kind"), true);
  assert.equal(quiet(R, "utility"), false);
  // the server's word, never the page's guess from other cells
  assert.equal(quiet({ ...R, utility: { ...R.utility, marks_quiet: true } }, "utility"), true);
  assert.equal(foundWord(R, "private"), "seen");
  assert.equal(foundWord(R, "digital"), "found");
});

test("a setting that closes an act now is the server's sentence, said as plain text with What's kept the way there: never a fact or a tick", () => {
  const M = K.private_kept_more;
  const said = settingOf(M, "private", "caught");
  assert.ok(
    said,
    "keeping more ticked, its words kept no days: Caught on the air is closed by that setting",
  );
  assert.equal(M.private.offers.caught.now, false);
  assert.equal(M.private.offers.caught.fact, null);
  assert.equal(
    settingOf(rulesWith(), "private", "caught"),
    null,
    "before keeping more is ticked, it waits for that tick",
  );
  assert.equal(settingOf(M, "broadcast", "caught"), null);
  assert.equal(settingOf(null, "private", "caught"), null);
  assert.deepEqual(offering(M, "private", "caught"), { state: "none" }, "nothing to tick, no fact");
  const parts = settingParts(said);
  assert.ok(parts, "the server's sentence names What's kept");
  assert.equal(parts.join(WHATS_KEPT), said);
  assert.equal(settingParts("Set it elsewhere."), null);
  const need = readFileSync(join(SRC, "radio/need.tsx"), "utf8");
  assert.match(
    need,
    /const link =\s+\(?\s*<a className="rd-link" href=\{TAKE_BACK_HASH\}>\s*\{WHATS_KEPT\}\s*<\/a>\s*\)?;\n\s+return parts \?\s+\(?\s*<>\s*\{parts\[0\]\}\s*\{link\}\s*\{parts\[1\]\}\s*<\/>\s*\)?\s+:\s+\(?\s*<>\s*\{says\} \(\{link\}\)\s*<\/>\s*\)?;/,
  );
});

test("Look around's lead names each kind whose finds aren't kept by the server's name, and where that is set", () => {
  const lead = lookLead((k) => K.kind_names[k].name, rulesWith());
  assert.match(
    lead,
    /; those on walkie-talkies, business radio and unlisted frequencies last until Wavescribe stops\.$/,
  );
  assert.doesNotMatch(lead, /digital/, "a digital find's frequency and time are kept by default");
  assert.equal(
    lookLead((k) => k, null),
    "Your free receivers sweep the bands you tick. Finds show on the scale.",
  );
});

test("the tick: the server's sentence and the kind's warning where the act is, never ticked for the person, taken back in Settings", () => {
  const need = readFileSync(join(SRC, "radio/need.tsx"), "utf8");
  assert.match(
    need,
    /\{says\}\{" "\}\s*<span className="rd-hint">\s*\{warning && <>\{warning\} <\/>\}/,
  );
  assert.match(
    need,
    /Check(?:\s+|\s*\{" "\}\s*)<a\s+className="rd-link"\s+href=\{docUrl\("RADIO\.md#the-law-where-you-are"\)\}[^>]*>\s*The law where you are\s*<\/a>(?:\s+|\s*\{" "\}\s*)for this kind of radio; you can take it back in(?:\s+|\s*\{" "\}\s*)<a className="rd-link" href=\{TAKE_BACK_HASH\}>\s*Settings\s*<\/a>\s*\./,
  );
  assert.match(need, /export const TAKE_BACK_HASH = "#\/settings\/storage";/);
  for (const f of PAGE.filter((p) => p.endsWith(".tsx"))) {
    const s = readFileSync(f, "utf8"),
      name = f.slice(SRC.length);
    const code = s
      .split("\n")
      .filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l))
      .join("\n");
    // every tick of a kind carries its warning
    for (const m of s.matchAll(/<ListenTick\s[^>]*\/>/g))
      assert.match(m[0], /warning=\{/, `${name}: ${m[0]}`);
    // never ticked for the person, and no badge, reward or unlock for confirming
    assert.doesNotMatch(code, /setOk\(true\)|setAck\(true\)/, name);
    assert.doesNotMatch(code, /\bunlock|\breward|\bbadge\b/i, name);
  }
});
