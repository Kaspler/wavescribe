// Health's files that couldn't be read at start: the server's rows (damaged.py) in its own words,
// a person's files first. Made-up paths only.
import assert from "node:assert/strict";
import { test } from "node:test";
import { elements, inside, page, render, text } from "./render.mjs";
import { damagedRows } from "../src/manage/damaged.ts";

const set = {
  file: "config/ui.toml",
  said: "config/ui.toml was damaged (line 3: a missing quote), so Wavescribe started with fresh settings. A copy is kept as config/ui.damaged-1.toml.",
  by_hand: false,
  copy: "config/ui.damaged-1.toml",
  at: 1,
};
const hand = {
  file: "config/alerts.toml",
  said: "config/alerts.toml can't be read (line 9), so its alert rules are left out. The file is left as it is: correct it.",
  by_hand: true,
  copy: null,
  at: 2,
};

test("a person's files first, then the files set aside; nothing that isn't a row", () => {
  assert.deepEqual(
    damagedRows([set, hand]).map((f) => f.file),
    ["config/alerts.toml", "config/ui.toml"],
  );
  assert.deepEqual(damagedRows(undefined), []);
  assert.deepEqual(damagedRows({}), []);
  assert.deepEqual(damagedRows([null, 3, { file: "x" }, { file: "y", said: "" }]), []);
});

test("what a file set aside asks again, said where it is asked, from the same field", async () => {
  const { askedAgain, againOf, AGAIN } = await import("../src/manage/damaged.ts");
  const ui = {
    file: "config/ui.toml",
    name: "the settings file",
    said: "config/ui.toml couldn't be read (…)",
    by_hand: false,
    copy: "x",
    asks_again: ["setup", "terms", "confirmations"],
    at: 1,
  };
  const lic = {
    file: "data/licenses-accepted.json",
    name: "the list of accepted licences",
    said: "…",
    by_hand: false,
    copy: "y",
    asks_again: ["licences"],
    at: 2,
  };
  const hand = {
    file: "config/alerts.toml",
    name: "the alert rules file",
    said: "Line 2 of config/alerts.toml can't be read",
    by_hand: true,
    copy: null,
    asks_again: [],
    at: 3,
  };
  assert.equal(
    askedAgain([ui, lic, hand], "terms"),
    "asked again because the settings file couldn't be read at start",
  );
  assert.equal(
    askedAgain([ui, lic, hand], "licences"),
    "asked again because the list of accepted licences couldn't be read at start",
  );
  assert.equal(askedAgain([hand], "confirmations"), null);
  assert.equal(
    askedAgain([{ ...ui, asks_again: undefined }], "terms"),
    null,
    "an older server doesn't say which: nothing is said",
  );
  assert.equal(
    askedAgain([{ ...ui, name: undefined }], "setup"),
    "asked again because config/ui.toml couldn't be read at start",
  );
  assert.deepEqual(againOf(ui), ["setup", "terms", "confirmations"]);
  assert.deepEqual(againOf({ ...ui, asks_again: ["terms", "nonsense"] }), ["terms"]);
  assert.deepEqual(Object.keys(AGAIN), ["setup", "terms", "confirmations", "licences"]);
});

test("the line stands where each is asked again, from the same field, and leads to Health", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const { TS } = await import("../src/terms/state.ts");
  const { askedAgain } = await import("../src/manage/damaged.ts");
  const was = { status: S.status, view: TS.view };
  t.after(() => {
    S.status = was.status;
    TS.view = was.view;
  });
  const ui = {
    file: "config/ui.toml",
    name: "the settings file",
    said: "…",
    by_hand: false,
    copy: "x",
    asks_again: ["terms", "confirmations"],
    at: 1,
  };
  S.status = { damaged_files: [ui] };
  const why = (what) => askedAgain([ui], what);
  const { AskedAgain } = await page("manage/AskedAgain.tsx");
  const own = render(AskedAgain, { what: "terms" });
  assert.equal(
    text(own),
    `${why("terms")[0].toUpperCase()}${why("terms").slice(1)}. Details in Health.`,
  );
  assert.deepEqual(
    elements(own, "a").map((a) => a.href),
    ["#/settings/health"],
  );
  const after = render(AskedAgain, { what: "confirmations", before: "B" });
  assert.ok(
    text(after).startsWith(`B: ${why("confirmations")}.`),
    "after what may have been given",
  );
  assert.equal(render(AskedAgain, { what: "licences" }), "", "nothing where no file asks it again");

  const { default: TermsPage } = await page("terms/TermsPage.tsx");
  const terms = (accepted) => {
    TS.view = { available: true, accepted, markdown: "", what_changed: [] };
    return inside(render(TermsPage, { mode: "first" }), "p", "terms-again").map(text);
  };
  assert.equal(terms(false).length, 1, "the terms, while not accepted");
  assert.deepEqual(terms(true), []);

  const { ConfirmTick } = await page("manage/Confirm.tsx");
  const ask = { kind: "k1", act: "listen", says: "S1." };
  const tick = (given) =>
    inside(render(ConfirmTick, { ask, given }), "p", "cf-warn").filter((p) =>
      text(p).includes(why("confirmations")),
    );
  assert.equal(tick(null).length, 1, "a confirmation's tick, while not given");
  assert.deepEqual(tick({ at: 1764417600, by: "page" }), []);
});
