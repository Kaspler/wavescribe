// Settings → Languages has one home for the languages of every station: Translate into, with
// what it reaches under it. The lower section that wrote languages into each station (and so
// quietly stopped every station following Translate into) is gone; one station's own languages
// stay on its card, which says whether it follows yours.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { reachOf } from "../src/lib/homeLanguage.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const set = (...t) => ({ state: "set", translate_to: t });
const st = (id, translate_to, follows_home) => ({
  id,
  name: id.toUpperCase(),
  translate_to,
  follows_home,
});

test("each language with how many stations, yours first, then the most used", () => {
  const r = reachOf(
    [
      st("a", ["en"], true),
      st("b", ["en", "nl"], false),
      st("c", ["nl", "fr"], false),
      st("d", ["en"], true),
    ],
    set("en"),
  );
  assert.deepEqual(r.rows, [
    { lang: "en", n: 3 },
    { lang: "nl", n: 2 },
    { lang: "fr", n: 1 },
  ]);
  assert.equal(r.total, 4);
  assert.deepEqual(r.own, [
    { id: "b", name: "B" },
    { id: "c", name: "C" },
  ]);
});

test("a language of yours no station uses yet still shows, at 0", () => {
  assert.deepEqual(reachOf([st("a", ["nl"], false)], set("en")).rows, [
    { lang: "en", n: 0 },
    { lang: "nl", n: 1 },
  ]);
});

test("only a station the server says doesn't follow is named; nothing to follow, none named", () => {
  assert.deepEqual(
    reachOf([st("a", ["en"], undefined)], set("en")).own,
    [],
    "an older server says nothing",
  );
  assert.deepEqual(reachOf([st("a", ["nl"], false)], { state: "unset", translate_to: [] }).own, []);
  assert.deepEqual(
    reachOf([st("a", ["nl"], false)], { state: "none", translate_to: [] }).own,
    [{ id: "a", name: "A" }],
    "None is a choice: its own languages differ from it",
  );
  for (const none of [null, undefined, [], "x"])
    assert.deepEqual(reachOf(none, set("en")), { rows: [{ lang: "en", n: 0 }], total: 0, own: [] });
});

test("one section: the lower adder that unhooked every station is gone", () => {
  const manage = src("manage/Manage.tsx");
  assert.match(manage, /\(\) => <Models before=\{<HomeLanguage \/>\} \/>/);
  assert.doesNotMatch(manage, /TranslationLanguages/);
  const stations = src("manage/Stations.tsx");
  assert.doesNotMatch(
    stations,
    /Translation languages|Translate every station into it|function TranslationLanguages|function Languages\(/,
  );
});

test("Translate into names the stations with their own, each opening its card at Edit", () => {
  const h = src("manage/home.tsx");
  assert.match(
    h,
    /<Reach home=\{home\} \/>\n      <p className="m-hint">\s*Each further language is one more translation of every line/,
  );
  assert.match(
    h,
    /href=\{`#\/s\/\$\{s\.id\}`\}\s+title="Opens its card in Read, at Edit"\s+onClick=\{\(\) => askCard\(s\.id, true\)\}/,
  );
  assert.match(
    h,
    /has languages of its own: changing yours leaves it as it is\. On its card, Use\s+your languages makes it follow yours\./,
  );
  assert.match(
    h,
    /With languages of their own: \{names\}\. Changing yours leaves them as they are; on a\s+card, Use your languages makes it follow yours\./,
  );
  // The words it points to are the card's own.
  assert.match(src("manage/home.tsx"), /\["Use your languages", onUse\]/);
});

test("the card says whether it follows yours or has its own, and nothing when it isn't said", () => {
  const c = src("shell/StationCard.tsx");
  assert.match(
    c,
    /follows === true\s+\? `\$\{pair\} · follows your languages`\s+: follows === false\s+\? `\$\{pair\} · its own languages`\s+: pair/,
  );
  assert.match(
    c,
    /langLine\(st, typeof view\?\.follows_home === "boolean" \? view\.follows_home : null\)/,
  );
});
