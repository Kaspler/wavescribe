// Health's files that couldn't be read at start: the server's rows (damaged.py) in its own words,
// a person's files first. Made-up paths only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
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

test("Health shows the section only while there are any, each row as the server says it, with no lamp of its own", () => {
  const s = readFileSync(new URL("../src/manage/Status.tsx", import.meta.url), "utf8");
  assert.match(
    s,
    /\{damaged\.length > 0 && \(\n\s+<Section\s+id="st-damaged"\s+title="Files that couldn't be read at start"/,
  );
  assert.match(
    s,
    /damaged\.map\(\(f\) => \(\n\s+<li key=\{f\.file\} className="m-item">\n\s+<p>\{f\.said\}<\/p>/,
  );
  assert.doesNotMatch(
    s.slice(s.indexOf('id="st-damaged"'), s.indexOf("</Section>", s.indexOf('id="st-damaged"'))),
    /Lamp|toast/,
  );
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

test("the line stands where each is asked again, and Health leads to each place", () => {
  const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  const a = read("manage/AskedAgain.tsx");
  assert.match(a, /const said = before \? `\$\{before\}: \$\{why\}\.` : /);
  assert.match(a, /<a href="#\/settings\/health">Details in Health<\/a>\./);
  assert.match(
    read("terms/TermsPage.tsx"),
    /\{!v\.accepted && <AskedAgain what="terms" className="terms-again" \/>\}/,
  );
  assert.match(
    read("journey/Journey.tsx"),
    /<h1>Wavescribe listens to the radio for you<\/h1>\n\s+<AskedAgain what="setup" className="jy-said" \/>/,
  );
  assert.match(
    read("manage/Confirm.tsx"),
    /\{!on &&\s+\(?\s*<AskedAgain\s+what="confirmations"\s+before="If you confirmed this before"\s+className="cf-warn"\s+\/>\s*\)?\s*\}/,
  );
  assert.match(
    read("manage/Models.tsx"),
    /<AskedAgain what="licences" before="If you accepted it before" \/>/,
  );
  assert.match(read("manage/Status.tsx"), /Asked again:(?:\s+|\s*\{" "\}\s*)\{againOf\(f\)\.map/);
});
