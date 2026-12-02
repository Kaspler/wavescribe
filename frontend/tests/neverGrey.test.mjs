// A control is never disabled without its reason in sight: the forms whose Save waits for answers
// say what is missing at the question (lib/needs.ts), and a station's Start or Listen says why it
// can't act yet when pressed (reading/ready.ts). These places used to grey out with no reason.
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("no station's Start or Listen is greyed out while the server starts", () => {
  for (const f of [
    "reading/PhoneList.tsx",
    "reading/Rack.tsx",
    "reading/Column.tsx",
    "shell/StationCard.tsx",
  ]) {
    assert.doesNotMatch(src(f), /disabled=\{!S\.status\?\.ready\}/, f);
  }
  assert.doesNotMatch(src("reading/Column.tsx"), /disabled=\{!canListen\}/);
});

test("the forms that wait for answers say what is missing instead of greying out", () => {
  assert.doesNotMatch(src("manage/Outputs.tsx"), /disabled=\{!ready\}/);
  assert.doesNotMatch(src("manage/AlertRules.tsx"), /disabled=\{!ready\}/);
  assert.doesNotMatch(src("manage/SummarySchedule.tsx"), /noneChosen \|\| needLang/);
  assert.doesNotMatch(src("manage/Receivers.tsx"), /disabled=\{!id\.trim\(\)/);
});

test("the card's Hear it, when it can't, says why in sight, not only on hover", () => {
  assert.match(src("shell/StationCard.tsx"), /id="card-hear-why"/);
});
