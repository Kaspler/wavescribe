// The kinds' rules come from the server (`kind_rules`, beside kind_names): what may be done with a
// kind now and what is kept of it. lib/kinds.ts reads them once for every page; What's kept lists
// the kinds the server keeps a policy for, says what each keeps in the server's line, and offers
// no sound switch for a kind nothing of which is ever heard.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  daysOf,
  heardEver,
  keptLine,
  kindWarning,
  offerOf,
  tickWarning,
} from "../src/lib/kinds.ts";
import {
  chosenDays,
  daysValue,
  KEPT_COLS,
  keptFoot,
  keptKinds,
  keptRow,
} from "../src/manage/kept.ts";
import { onlineWords } from "../src/manage/confirmWords.ts";
import { caughtNone } from "../src/reading/colNote.ts";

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
  assert.deepEqual(keptKinds({ broadcast: {}, private: {}, amateur: {}, digital: {} }), [
    "private",
    "amateur",
    "digital",
  ]);
  assert.deepEqual(keptKinds({ broadcast: {}, marine: {} }), ["marine"]); // one it never heard of
  assert.deepEqual(keptKinds(null), []);
});

test("each row says what it keeps, and a kind with nothing to hear has no sound switch", () => {
  assert.deepEqual(
    KEPT_COLS.map((c) => c.label),
    ["Kind of radio", "Kept for", "Audio kept", "Leaves this machine"],
  );
  const amateur = keptRow(RULES, "amateur", 7);
  assert.equal(amateur.hearable, true);
  assert.equal(amateur.line, "Words kept 7 days");
  assert.deepEqual(amateur.options[0], ["never", "Never: shown live only"]);
  // nothing of it is ever heard: no sound switch, and Never isn't "shown live only"
  const digital = keptRow(RULES, "digital", "keep");
  assert.equal(digital.hearable, false);
  assert.equal(digital.line, "Frequency and time of each find kept");
  assert.deepEqual(digital.options[0], ["never", "Not kept"]);
  assert.deepEqual(digital.options.at(-1), ["keep", "Like broadcast stations"]);
});

test("the page state carries the rules", async () => {
  const { S, loadState } = await import("../src/lib/live.ts");
  const was = globalThis.fetch;
  globalThis.fetch = async () =>
    Response.json({
      stations: [],
      recent: [],
      alerts: [],
      kind_rules: RULES,
      status: { stations: {} },
    });
  try {
    await loadState();
    assert.deepEqual(S.kindRules, RULES);
  } finally {
    globalThis.fetch = was;
  }
  assert.match(
    readFileSync(new URL("../../docs/GETTING_STARTED.md", import.meta.url), "utf8"),
    /for\n  digital radio, the frequency and time of each find; each row says which under its choice, and\n  how long the frequency and time of that kind's finds are kept\)/,
  );
});

test("Caught says which kinds come there and which a confirmation opens, from the rules", async () => {
  const { kindName, kindsFor } = await import("../src/lib/kinds.ts");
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
  // the column's own line, from the rules and the kinds' names; the fixed one without rules
  const names = { private: { label: "Private radio", name: "private radio" } };
  assert.equal(
    caughtNone(rules, names),
    T.caughtNoneFor(
      ["broadcast", "amateur"].map((k) => kindName(names, k)),
      [{ label: "Private radio", act: "keep_more" }],
    ),
  );
  assert.equal(caughtNone(null, names), T.caughtNone);
});

test("every tick carries its kind's warning until given, except where its place shows its own", () => {
  const names = { private: { label: "Private radio", warning: "Check the law where you are." } };
  assert.equal(tickWarning(names, "private", true, false), "Check the law where you are.");
  assert.equal(tickWarning(names, "private", true, true), null, "given: no warning");
  assert.equal(tickWarning(names, "private", false, false), null, "its place shows its own");
  assert.equal(tickWarning(names, "amateur", true, false), null, "a kind with none");
  // where models run shows the kind's own warning beside its switch (wiring: the prop each of
  // its two ticks is given, which nothing else here can see)
  const w = src("manage/WhereModels.tsx");
  assert.equal((w.match(/<ConfirmTick\s(?:(?!\/>)[^])*warning=\{false\}\s+\/>/g) || []).length, 2);
  // what may go online, each row as the server gives it
  assert.deepEqual(onlineWords({ switchable: false, online: true }), {
    fixed: "Always goes",
    label: "",
  });
  assert.equal(onlineWords({ switchable: false, online: false }).fixed, "Stays on this Mac");
  assert.deepEqual(onlineWords({ switchable: true, online: true }), { fixed: null, label: "Goes" });
  assert.equal(onlineWords({ switchable: true, waits: true }).label, "Waits for your confirmation");
  assert.equal(onlineWords({ switchable: true }).label, "Stays here");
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
  assert.equal(
    keptRow(rules, "amateur", 7).found,
    "The frequency and time of each find are kept 7 days, as its words are.",
  );
  assert.equal(keptRow(rules, "digital", "never").found, null);
  // the foot says where private radio was found only where no row says it
  assert.equal(
    keptFoot(rules, ["amateur", "digital"]),
    "Changes apply at once, also to what's already kept: a shorter time removes older text within a minute. " +
      '"Leaves this machine" covers the text feed, webhooks, mesh messages and other Wavescribes following this one. ' +
      "An alert carries what was said where that kind's text is kept.",
  );
  assert.match(
    keptFoot(null, ["amateur"]),
    /within a minute\. Where private radio was found is kept as long as its text: with "Never", only until Wavescribe stops, and choosing "Never" again removes what was saved of it at once\. "Leaves/,
  );
});

test("adding a station asks with its kind's warning beside the tick, as every listening tick does", () => {
  // wiring: the warning the dialog hands its tick, which nothing else here can see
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
  // the choice: Never is "never", not 0; what it sends back is the server's own form
  assert.equal(keptRow(RULES, "amateur", "never").value, "never");
  assert.equal(keptRow(RULES, "amateur", "keep").value, "keep");
  assert.ok(!keptRow(RULES, "amateur", 7).options.some(([v]) => v === "0"));
  assert.deepEqual(keptRow(RULES, "amateur", 14).options.at(-1), ["14", "14 days"]); // its own
  assert.equal(chosenDays("never"), "never");
  assert.equal(chosenDays("keep"), "keep");
  assert.equal(chosenDays("30"), 30);
  // taking a confirmation back sets the kind's default days in the same form
  assert.equal(daysValue(daysOf(0)), "never");
  assert.equal(daysValue(daysOf("never")), "never");
  assert.equal(daysValue(daysOf(null)), "keep");
  assert.equal(daysValue(daysOf(7)), 7);
});
