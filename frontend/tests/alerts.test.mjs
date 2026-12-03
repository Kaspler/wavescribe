// Alert events: only a new or more serious alert is news; reminders and ended incidents are noted.
import assert from "node:assert/strict";
import { test } from "node:test";
import { takeAlert } from "../src/lib/alerts.ts";
import { alertOf } from "../src/lib/heard.ts";

const alert = (change, extra = {}) => ({
  id: 7,
  rule: "road-closed",
  severity: "medium",
  change,
  ...extra,
});

test("a new alert and one grown more serious ring; nothing else does", () => {
  let held;
  const seen = [];
  for (const [change, severity] of [
    ["new", "medium"],
    ["update", "medium"],
    ["reminder", "medium"],
    ["escalated", "high"],
    ["update", "high"],
    ["ended", "high"],
  ]) {
    const { alert: a, rings } = takeAlert(held, alert(change, { severity }));
    held = a;
    seen.push(`${change}:${rings ? "rings" : "quiet"}:${a.lately ?? "-"}`);
  }
  assert.deepEqual(seen, [
    "new:rings:-",
    "update:quiet:-",
    "reminder:quiet:reminder",
    "escalated:rings:-",
    "update:quiet:-",
    "ended:quiet:ended",
  ]);
});

test("a reminder is kept through later updates, and an ended incident stays ended", () => {
  let { alert: a } = takeAlert(undefined, alert("new"));
  a = takeAlert(a, alert("reminder")).alert;
  a = takeAlert(a, alert("update", { mentions: 4 })).alert;
  assert.equal(a.lately, "reminder");
  assert.equal(a.mentions, 4);
  a = takeAlert(a, alert("ended")).alert;
  a = takeAlert(a, alert("update")).alert;
  assert.equal(a.lately, "ended");
});

test("a reminder for an alert the page never had doesn't ring", () => {
  assert.equal(takeAlert(undefined, alert("reminder")).rings, false);
});

test("an alert kept while its rule was muted never rings, whatever the event says", () => {
  for (const change of ["new", "escalated", "update", undefined]) {
    const { alert: a, rings } = takeAlert(undefined, alert(change, { status: "muted" }));
    assert.equal(rings, false, String(change));
    assert.equal(a.status, "muted");
  }
});

test("without a change, only an alert not seen before rings", () => {
  const first = takeAlert(undefined, alert(undefined));
  assert.equal(first.rings, true);
  assert.equal(takeAlert(first.alert, alert(undefined, { mentions: 2 })).rings, false);
});

test("an alert read back from the API is held as a live one is: stations by id, its quote", () => {
  // As GET /api/v1/alerts/{id} gives it to the page: its actions as kept, where its words are.
  const given = {
    type: "alert",
    id: 7,
    rule: "road-closed",
    kind: "llm",
    severity: "medium",
    status: "covered",
    time: "1970-01-01T00:16:50Z",
    first_at: 1000,
    last_at: 1010,
    mentions: 2,
    terms: [],
    reason: null,
    checked: false,
    station: { id: "valley", name: "Valley FM" },
    stations: [
      { id: "valley", name: "Valley FM" },
      { id: "coast", name: "Coast" },
    ],
    language: "es",
    text: "Cortada la carretera del puerto",
    translations: { en: "The harbour road is closed" },
    context: [],
    segment_id: 41,
    delivered_at: 1003,
    actions: { notify: "ok", covered_by: 6 },
    spans: [[0, 7]],
    exact_words: true,
    place: "this_mac",
    place_words: "on this Mac",
    leaves: false,
    untrusted: true,
  };
  assert.deepEqual(alertOf(given), {
    id: 7,
    rule: "road-closed",
    severity: "medium",
    first_at: 1000,
    last_at: 1010,
    stations: ["valley", "coast"],
    language: "es",
    quote: "Cortada la carretera del puerto",
    terms: [],
    mentions: 2,
    segment_id: 41,
    status: "covered",
    actions: { notify: "ok", covered_by: 6 },
    delivered_at: 1003,
    kind: "llm",
    reason: null,
    checked: false,
    spans: [[0, 7]],
    exact_words: true,
    summaries: { en: "The harbour road is closed" },
    place: "this_mac",
    place_words: "on this Mac",
    leaves: false,
  });
  // One whose words may not leave this machine, read from another: no words, so nothing marked,
  // and no model had a part in it.
  const away = alertOf({
    ...given,
    text: "",
    spans: undefined,
    exact_words: undefined,
    place: undefined,
    place_words: undefined,
    leaves: undefined,
    checked: null,
  });
  assert.equal(away.quote, "");
  assert.deepEqual(away.spans, []);
  assert.equal(away.checked, null);
  assert.ok(!("place" in away), "said only where a model judged it");
});
