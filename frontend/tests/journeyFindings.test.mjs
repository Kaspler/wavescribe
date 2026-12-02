// The first run as an owner's test found it: a country found by typing, both suggestions when this
// Mac's time zone and region setting differ (the time zone's first), where the band plan comes from
// said truly, and why some radio asks first in plain words that match what asks.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { findPicks } from "../src/lib/pick.ts";
import { KINDS_ASK, KINDS_WHY, countryOptions, countrySuggestions } from "../src/journey/words.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const C = countryOptions([
  { code: "CI", name: "Côte d’Ivoire" },
  { code: "DE", name: "Deutschland" },
  { code: "GB", name: "United Kingdom" },
  { code: "PT", name: "Portugal" },
  { code: "US", name: "United States" },
  { code: "AU", name: "Australia" },
]);
const found = (t) => findPicks(t, C).map((o) => o.value);

test("a country is found from the start of any word of its name, its English name or its code, case and accents aside", () => {
  assert.deepEqual(found("united"), ["GB", "US"]);
  assert.deepEqual(found("king"), ["GB"], "a word inside the name");
  assert.deepEqual(found("cote"), ["CI"], "accents aside");
  assert.deepEqual(found("ivo"), ["CI"], "after an apostrophe");
  assert.deepEqual(found("germ"), ["DE"], "its English name, where the shown one differs");
  assert.deepEqual(
    found("us"),
    ["US"],
    "a code typed whole comes first; never inside a word (Australia)",
  );
  assert.deepEqual(found("PT"), ["PT"]);
  assert.deepEqual(found("xyz"), []);
  assert.equal(found("").length, C.length, "opened empty: the whole list");
  assert.equal(
    C.find((o) => o.value === "DE").hint,
    "Germany · DE",
    "the English name beside it, so a match on it is seen",
  );
  assert.equal(C.find((o) => o.value === "PT").hint, "PT");
});

test("the picker is a combobox with its list, in the journey in place of the native select", () => {
  const ui = src("components/ui.tsx");
  const pick = ui.slice(
    ui.indexOf("export function ListPick"),
    ui.indexOf("/** Several languages"),
  );
  assert.match(pick, /role="combobox"\s+aria-autocomplete="list"/);
  assert.match(pick, /aria-activedescendant=/);
  assert.match(pick, /role="listbox"/);
  assert.match(pick, /role="option"\s+aria-selected=/);
  assert.match(
    pick,
    /e\.key === "Escape" && open[\s\S]*?setText\(null\)/,
    "Escape closes with the choice as it was",
  );
  assert.match(pick, /aria-live="polite"/, "how many match, or none, is said");
  const j = src("journey/Journey.tsx");
  assert.match(j, /<ListPick\s+id="jy-country"\s+label="Country"/);
  assert.doesNotMatch(j, /<Select aria-label="Country"/);
});

test("both suggestions when the time zone and the region setting differ, each with where it comes from; an older server's one", () => {
  const tz = { country: "JP", name: "Japan", from: "this Mac's time zone" };
  const rs = { country: "FR", name: "France", from: "this Mac's region setting" };
  assert.deepEqual(countrySuggestions({ suggestions: [tz, rs], suggestion: tz }), [tz, rs]);
  assert.deepEqual(countrySuggestions({ suggestions: [], suggestion: null }), []);
  assert.deepEqual(
    countrySuggestions({ suggestion: rs }),
    [rs],
    "an older server: its one suggestion",
  );
  assert.deepEqual(countrySuggestions(null), []);
  assert.match(
    src("journey/Journey.tsx"),
    /countrySuggestions\(where\)\.map\(\(s\) => \(\s*<p key=\{s\.country\} className="jy-suggest">\s*Suggested from \{s\.from\}/,
  );
});

test("where the band plan comes from: the time zone said, nothing said when nothing is known", () => {
  const r = src("manage/Radio.tsx");
  assert.match(r, /zone: ", from this Mac's time zone"/);
  assert.match(r, /zone: "guessed from this Mac's time zone: until you choose/);
  assert.match(
    r,
    /\{REGION_FROM\[v\.region_source\] \|\| ""\}/,
    "an unknown source (none) says nothing rather than a wrong thing",
  );
  assert.match(src("radio/look.ts"), /zone: ", from this Mac's time zone"/);
});

test("why some radio asks first: the reason, then what it asks before, true to what asks", () => {
  assert.match(KINDS_WHY, /^Broadcast stations are for everyone\./);
  assert.match(KINDS_WHY, /listen to some of it but not record or pass on/);
  assert.equal(
    KINDS_ASK,
    "So Wavescribe asks you once per kind, as that kind needs, before it listens to it, keeps what's said for longer, or sends it anywhere.",
  );
  assert.doesNotMatch(KINDS_WHY + KINDS_ASK, /than the default/);
});
