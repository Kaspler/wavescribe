// Settings → Languages has one home for the languages of every station: Translate into, with
// what it reaches under it. The lower section that wrote languages into each station (and so
// quietly stopped every station following Translate into) is gone; one station's own languages
// stay on its card, which says whether it follows yours.
import { test } from "node:test";
import assert from "node:assert/strict";
import { inside, page, render, text } from "./render.mjs";
import { USE_YOURS, translateReachOf } from "../src/lib/homeLanguage.ts";
import { langNameEn } from "../src/lib/lang.ts";

const set = (...t) => ({ state: "set", translate_to: t });
const st = (id, translate_to, follows_home) => ({
  id,
  name: id.toUpperCase(),
  translate_to,
  follows_home,
});

test("each language with how many stations, yours first, then the most used", () => {
  const r = translateReachOf(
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
  assert.deepEqual(translateReachOf([st("a", ["nl"], false)], set("en")).rows, [
    { lang: "en", n: 0 },
    { lang: "nl", n: 1 },
  ]);
});

test("only a station the server says doesn't follow is named; nothing to follow, none named", () => {
  assert.deepEqual(
    translateReachOf([st("a", ["en"], undefined)], set("en")).own,
    [],
    "an older server says nothing",
  );
  assert.deepEqual(
    translateReachOf([st("a", ["nl"], false)], { state: "unset", translate_to: [] }).own,
    [],
  );
  assert.deepEqual(
    translateReachOf([st("a", ["nl"], false)], { state: "none", translate_to: [] }).own,
    [{ id: "a", name: "A" }],
    "None is a choice: its own languages differ from it",
  );
  for (const none of [null, undefined, [], "x"])
    assert.deepEqual(translateReachOf(none, set("en")), {
      rows: [{ lang: "en", n: 0 }],
      total: 0,
      own: [],
    });
});

test("a station's card offers to follow yours in the very words the lines pointing to it use", async () => {
  const { FollowWord } = await page("manage/home.tsx");
  const act = (props) =>
    inside(render(FollowWord, { home: set("fi"), ...props }), "button", "m-follow-act").map(text);
  assert.deepEqual(act({ follows: false, onUse() {} }), [USE_YOURS]);
  assert.equal(act({ follows: true, onOwn() {} }).length, 1);
  assert.notDeepEqual(act({ follows: true, onOwn() {} }), [USE_YOURS], "following: the other way");
  assert.deepEqual(act({ follows: false }), [], "nothing to press where it can't be changed");
});

test("the card says whether it follows yours or has its own, and nothing when it isn't said", async () => {
  const { langLine } = await page("shell/StationCard.tsx");
  const station = { id: "a", name: "A", language: "sw", translate_to: ["fi", "sw"] };
  const unsaid = langLine(station, null);
  assert.ok(unsaid.includes(langNameEn("fi")), "what it is written in");
  const follows = langLine(station, true);
  const own = langLine(station, false);
  for (const line of [follows, own]) assert.ok(line.startsWith(unsaid) && line !== unsaid, line);
  assert.notEqual(follows, own);
});
