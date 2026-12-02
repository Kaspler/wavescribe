// The kinds' rules come from the server (`kind_rules`, beside kind_names): what may be done with a
// kind now and what is kept of it. lib/kinds.ts reads them once for every page; What's kept lists
// the kinds the server keeps a policy for, says what each keeps in the server's line, and offers
// no sound switch for a kind nothing of which is ever heard.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { daysOf, heardEver, keptLine, kindWarning, offerOf } from "../src/lib/kinds.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const FACT = "No decoder for it: it shows that a signal is there.";
const RULES = {
  digital: {
    offers: {
      hear: { now: false, after: null, fact: FACT },
      scan: { now: true, after: null, fact: null },
    },
    kept: { line: "Frequency and time of each find kept", days: null, sound: false, leaves: false },
    fact: FACT,
  },
  private: {
    offers: { hear: { now: false, after: "listen", fact: null } },
    kept: { line: "Shown live · nothing kept", days: 0, sound: false, leaves: false },
  },
  amateur: {
    offers: { hear: { now: true, after: null, fact: null } },
    kept: { line: "Words kept 7 days", days: 7, sound: false, leaves: false },
  },
};

test("a kind is heard now, after a confirmation, or never, as the server says", () => {
  assert.equal(heardEver(RULES, "amateur"), true);
  assert.equal(heardEver(RULES, "private"), true, "opened by a confirmation");
  assert.equal(heardEver(RULES, "digital"), false);
  assert.equal(
    heardEver(null, "digital"),
    true,
    "an older server says nothing: the page keeps what it showed",
  );
  assert.equal(heardEver(RULES, "unknown"), true);
});

test("an act's offer, what is kept and the warning, each null where the server says nothing", () => {
  assert.deepEqual(offerOf(RULES, "digital", "hear"), { now: false, after: null, fact: FACT });
  assert.equal(offerOf(RULES, "digital", "ear"), null);
  assert.equal(offerOf(undefined, "digital", "hear"), null);
  assert.equal(keptLine(RULES, "digital"), "Frequency and time of each find kept");
  assert.equal(keptLine(RULES, "nope"), null);
  assert.equal(
    kindWarning(
      { private: { label: "Private radio", name: "private radio", warning: "Check yours." } },
      "private",
    ),
    "Check yours.",
  );
  assert.equal(
    kindWarning({ private: { label: "Private radio", name: "private radio" } }, "private"),
    null,
  );
});

test("What's kept holds no list of kinds: the rows are the server's policies", () => {
  const r = src("manage/Radio.tsx");
  assert.match(
    r,
    /const classes = Object\.keys\(v\.policies \?\? \{\}\)\.filter\(\(c\) => c !== "broadcast"\);/,
  );
  assert.doesNotMatch(r, /\["amateur", "utility", "private", "digital"\]/);
});

test("each row says what it keeps, and a kind with nothing to hear has no sound switch", () => {
  const r = src("manage/Radio.tsx");
  assert.match(r, /const hearable = heardEver\(confs\?\.kind_rules, cls\);/);
  assert.match(r, /\{line && <span className="rd-sub rd-kept-line">\{line\}<\/span>\}/);
  assert.match(
    r,
    /\{hearable\s+\?\s+\(?\s*<Switch\s+label=\{`\$\{label\}: keep audio`\}(?:(?!\/>)[^])*\/>\s*\)?\s+:\s+\(?\s*<span className="m-muted">nothing to hear<\/span>\s*\)?\s*\}/,
  );
  assert.match(
    r,
    /k === "never" \? "Not kept" : l/,
    "Never isn't 'shown live only' for what is never heard",
  );
  assert.match(
    r,
    /cols=\{\[\s*\{ label: "Kind of radio" \},\s+\{ label: "Kept for" \},\s+\{ label: "Audio kept" \},\s+\{ label: "Leaves this machine" \},?\s*\]\}/,
  );
});

test("the page state and the confirmations carry the rules", () => {
  assert.match(src("lib/live.ts"), /S\.kindRules = state\.kind_rules \?\? null;/);
  assert.match(src("lib/types.ts"), /kind_rules\?: KindRules;/);
  assert.match(src("manage/confirmWords.ts"), /kind_rules\?: KindRules;/);
  assert.match(
    readFileSync(new URL("../../docs/GETTING_STARTED.md", import.meta.url), "utf8"),
    /for\n  digital radio, the frequency and time of each find; each row says which under its choice, and\n  how long the frequency and time of that kind's finds are kept\)/,
  );
});

test("Caught says which kinds come there and which a confirmation opens, from the rules", async () => {
  const { kindsFor } = await import("../src/lib/kinds.ts");
  const { T } = await import("../src/reading/strings.ts");
  const rules = {
    broadcast: { offers: { caught: { now: true, after: null, fact: null } } },
    amateur: { offers: { caught: { now: true, after: null, fact: null } } },
    private: { offers: { caught: { now: false, after: "keep_more", fact: null } } },
    digital: { offers: { caught: { now: false, after: null, fact: FACT } } },
  };
  assert.deepEqual(kindsFor(rules, "caught"), {
    now: ["broadcast", "amateur"],
    after: [{ kind: "private", act: "keep_more" }],
  });
  assert.equal(kindsFor(null, "caught"), null);
  assert.equal(
    T.caughtNoneFor(
      ["broadcast radio", "radio amateurs"],
      [{ label: "Private radio", act: "keep_more" }],
    ),
    "Nothing caught yet. What a watch or a scan writes down without being added as a station comes here: broadcast radio and radio amateurs. Private radio too, once you confirm you may keep its words.",
  );
  assert.equal(
    T.caughtNoneFor(["broadcast radio"], []),
    "Nothing caught yet. What a watch or a scan writes down without being added as a station comes here: broadcast radio.",
  );
  assert.doesNotMatch(
    T.caughtNoneFor(["a", "b", "c"], []),
    /private|digital/,
    "a kind with a fact isn't named",
  );
  const col = src("reading/Column.tsx");
  assert.match(
    col,
    /const k = kindsFor\(S\.kindRules, "caught"\);\n  if \(!k\) return T\.caughtNone;/,
  );
  assert.match(col, /<p className="col-empty">\{caughtNone\(\)\}<\/p>/);
});

test("every tick carries its kind's warning until given, except where its place shows its own", () => {
  const c = src("manage/Confirm.tsx");
  assert.match(c, /const warn = warning && !on \? kindWarning\(S\.kindNames, ask\.kind\) : null;/);
  assert.match(
    c,
    /\{warn && <p className="cf-warn">\{warn\}<\/p>\}\n\s+\{!on &&\s+\(?\s*<AskedAgain\s+what="confirmations"(?:(?!\/>)[^])*\/>\s*\)?\}\n\s+<NeedTick/,
  );
  const w = src("manage/WhereModels.tsx");
  assert.equal(
    (w.match(/<ConfirmTick\s(?:(?!\/>)[^])*warning=\{false\}\s+\/>/g) || []).length,
    2,
    "where models run shows the kind's own warning beside its switch",
  );
  assert.doesNotMatch(w, /const ORDER = \[/);
  assert.match(w, /\{Object\.keys\(classes\)\.map\(\(cls\) => \{/);
  assert.match(
    w,
    /\{!row\.switchable && row\.online \?\s+\(?\s*<span className="jb-kind-v">Always goes<\/span>/,
  );
});

test("each What's kept row says how long where its finds were heard is kept, the foot only without it", async () => {
  const { foundLine } = await import("../src/lib/kinds.ts");
  const rules = {
    amateur: {
      kept: {
        line: "Words kept 7 days",
        days: 7,
        sound: false,
        leaves: false,
        found_line: "The frequency and time of each find are kept 7 days, as its words are.",
      },
    },
    digital: {
      kept: { line: "Nothing kept", days: 0, sound: false, leaves: false, found_line: null },
    },
  };
  assert.equal(
    foundLine(rules, "amateur"),
    "The frequency and time of each find are kept 7 days, as its words are.",
  );
  assert.equal(foundLine(rules, "digital"), null);
  assert.equal(foundLine(null, "amateur"), null);
  const r = src("manage/Radio.tsx");
  assert.match(
    r,
    /\{found && <span className="rd-sub rd-kept-line rd-found-line">\{found\}<\/span>\}/,
  );
  assert.match(
    r,
    /applies\.\s*\{foundLine\(confs\?\.kind_rules, "broadcast"\) &&\s+\(?\s*<span className="rd-sub rd-found-line">/,
  );
  assert.match(
    r,
    /\{!classes\.some\(\(c\) => foundLine\(confs\?\.kind_rules, c\)\) &&\s+'Where private radio was found is kept/,
  );
  assert.match(r, /within\s+a minute\.\{" "\}/, "the foot's sentences keep their space");
});

test("adding a station asks with its kind's warning beside the tick, as every listening tick does", () => {
  const k = src("shell/KeepDialog.tsx");
  assert.match(
    k,
    /<ListenTick\s+id="keep-tick"\s+says=\{says \?\? ""\}\s+warning=\{kindWarning\(S\.kindNames, mark\.privacy\)\}/,
  );
  assert.doesNotMatch(k, /cf-warn/, "shown once, by the tick itself");
});

test('a kind\'s days are a number, "keep" or "never": What\'s kept writes them so, never 0', () => {
  assert.equal(daysOf("never"), 0);
  assert.equal(daysOf("keep"), null);
  assert.equal(daysOf(3), 3);
  assert.equal(daysOf(null), null); // an older answer: as long as the store keeps text
  const r = src("manage/Radio.tsx");
  assert.match(r, /\[\s*\["never", "Never: shown live only"\]/);
  assert.match(
    r,
    /e\.target\.value === "keep" \|\| e\.target\.value === "never"\s+\? e\.target\.value\s+: \+e\.target\.value/,
  );
  assert.doesNotMatch(r, /\["0", "Never/);
  assert.match(src("manage/Confirm.tsx"), /w\.back_to_days === 0 \? "never"/);
});
