// What Wavescribe asks once per kind of radio, on the page: the ask a refusal carries, who gave a
// confirmation, what taking one back stopped, and the rules that don't bend (the server's sentence
// word for word, never ticked for the person, one tick everywhere). Made-up kinds and sentences.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  askFor,
  askOf,
  asksFirst,
  backLabel,
  byWords,
  daysWords,
  stoppedWords,
  takeBackHere,
} from "../src/manage/confirmWords.ts";
import { asksOf } from "../src/journey/words.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("a refusal's ask: its kind, act and sentence as the server sent them", () => {
  assert.deepEqual(
    askOf({ code: "unconfirmed", kind: "k1", act: "keep_more", says: "S1.", confirm: "POST …" }),
    { kind: "k1", act: "keep_more", says: "S1." },
  );
  assert.deepEqual(
    askOf({ code: "acknowledge", kind: "k2", says: "S2." }),
    { kind: "k2", act: "listen", says: "S2." },
    "acknowledge is listening",
  );
  assert.equal(
    askOf({ code: "unconfirmed", kind: "k1", act: "keep_more" }),
    null,
    "no sentence, nothing to tick",
  );
  assert.equal(askOf({ code: "held", kind: "k1", says: "S" }), null);
  assert.equal(askOf(null), null);
  const c = {
    kinds: { k1: { name: "n", acts: { keep_more: null }, says: { keep_more: "S1." } } },
    waiting: [],
  };
  assert.deepEqual(askFor(c, "k1", "keep_more"), { kind: "k1", act: "keep_more", says: "S1." });
  assert.equal(askFor(c, "k1", "listen"), null, "an act the kind doesn't ask");
});

test("who gave it, and whether the page can take it back", () => {
  const at = new Date(2026, 10, 29, 12).getTime() / 1000;
  assert.equal(byWords({ at, by: "page" }), "here, 29 Nov");
  assert.equal(byWords({ at, by: "cli" }), "on the command line, 29 Nov");
  assert.equal(byWords({ at: null, by: "stations file" }), "in the stations file");
  assert.equal(byWords({ at, by: "token t1" }), "by a program with a token, 29 Nov");
  assert.equal(
    takeBackHere({ at: null, by: "stations file" }),
    false,
    "only the file takes it back",
  );
  assert.equal(takeBackHere({ at, by: "earlier version" }), true);
  assert.equal(takeBackHere(null), false);
});

test("what taking one back stopped, in words", () => {
  assert.equal(
    stoppedWords("listen", { stations: ["s1", "s2"], ear: true, tuned: [] }),
    "Stopped 2 stations and the ear. They stay off until you confirm again.",
  );
  assert.equal(
    stoppedWords("listen", { stations: [], ear: false, tuned: ["b"] }),
    "Stopped 1 receiver tuned by hand.",
  );
  assert.equal(
    stoppedWords("listen", { stations: [], ear: false, tuned: [] }),
    "Taken back. Nothing of it was playing.",
  );
  assert.equal(
    stoppedWords("keep_more", { sound: true, text_days: 3 }),
    "Its sound is no longer kept. Its text is now kept 3 days.",
  );
  // The counts the server gives (`removes`), and the days in effect after it (`text_days`).
  assert.equal(
    stoppedWords("keep_more", {
      text_days: 3,
      removes: { lines: 1, sound: 2, catches: 0, finds: 3, alerts: 1 },
    }),
    "Its sound is no longer kept. Within a minute this removes 1 line with its translations and sound, the sound of 2 more lines and the frequency and time of 3 finds. 1 alert keeps only that it was raised. Its text is now kept 3 days.",
  );
  // A kind whose keep-more is sound alone, or nothing past the usual days: only other lines' sound.
  assert.equal(
    stoppedWords("keep_more", { text_days: 7, removes: { lines: 0, sound: 2 } }),
    "Its sound is no longer kept. Within a minute this removes the sound of 2 lines. Its text is now kept 7 days.",
  );
  assert.equal(
    stoppedWords("keep_more", { text_days: 0, removes: {} }),
    "Its sound is no longer kept. Nothing already kept is removed. Its text is no longer kept.",
  );
  // A part counted zero is left out, never said; all zero is one plain sentence.
  const zero = stoppedWords("keep_more", {
    text_days: 3,
    removes: { lines: 0, sound: 0, catches: 0, finds: 0, alerts: 0 },
  });
  assert.equal(
    zero,
    "Its sound is no longer kept. Nothing already kept is removed. Its text is now kept 3 days.",
  );
  assert.doesNotMatch(
    stoppedWords("keep_more", { removes: { lines: 2, sound: 0, finds: 0 } }),
    /\b0\b/,
  );
  assert.equal(stoppedWords("keep_more", {}), "Its sound is no longer kept.");
  assert.equal(backLabel(3), "Back to 3 days");
  assert.equal(backLabel(null), "Back to the default");
  assert.equal(daysWords(0), "never");
});

test("taking back leaving this Mac says what the answer says, whose alerts may still leave", () => {
  // the DELETE's `taking_back`: the server knows a kind whose alerts leave without the words
  const said = "Heard on it stops leaving. Its alerts still leave, without the words.";
  assert.equal(stoppedWords("send_out", { leaving: true }, said), said);
  // without it, only what holds for every kind: nothing about its alerts either way
  const plain = stoppedWords("send_out", { leaving: true });
  assert.match(plain, /leaves this Mac/);
  assert.doesNotMatch(plain, /alert/i);
  assert.equal(stoppedWords("send_out", {}, " "), plain);
  assert.equal(stoppedWords("send_out", {}, null), plain);
});

test("the journey offers a kind's tick only for a goal chosen, and never private radio", () => {
  const g = (id, chosen) => ({ id, name: id, words: "", receiver: true, internet: false, chosen });
  assert.deepEqual(asksOf([g("air_sea", true), g("amateurs", false)]), ["utility"]);
  assert.deepEqual(asksOf([g("air_sea", false)]), []);
  assert.ok(
    !asksOf([g("fm_radio", true), g("amateurs", true), g("air_sea", true)]).includes("private"),
  );
});

test("the sentence is the server's, never ticked for the person, with one tick everywhere", () => {
  const confirm = src("manage/Confirm.tsx");
  assert.match(
    confirm,
    /import \{ Button, NeedTick, toast \} from "\.\.\/components\/ui"/,
    "the one shared tick, not another",
  );
  assert.doesNotMatch(confirm, /told=/, "in Settings ticking is the act itself");
  assert.doesNotMatch(
    src("manage/confirm.css"),
    /need-tick|\.check\b/,
    "the tick's box is styled once, in ui.css",
  );
  assert.match(confirm, /\{ask\.says\}/);
  assert.doesNotMatch(confirm, /defaultChecked|checked=\{true\}/);
  for (const f of [
    "manage/Confirm.tsx",
    "manage/Radio.tsx",
    "manage/Status.tsx",
    "journey/Journey.tsx",
    "manage/confirmWords.ts",
  ]) {
    assert.doesNotMatch(
      src(f),
      /I may (listen|keep|let)|take responsibility/,
      `${f} words a sentence of its own`,
    );
  }
  // the journey's tick shows only what was given; nothing is confirmed by leaving the page
  const j = src("journey/Journey.tsx");
  assert.match(j, /given=\{confs\?\.kinds\?\.\[ask\.kind\]\?\.acts\?\.listen \?\? null\}/);
  assert.match(j, /Or leave it: Wavescribe asks the first time you listen\./);
  assert.doesNotMatch(j, /asks you the first time you listen to radio that isn't/, "the old fact");
  // one way to confirm: Settings' tick and Keep's make the same call, and take back the same way
  const v1Confirm = /v1\(\s*"POST",\s*"\/api\/v1\/radio\/confirmations\/\{kind\}\/\{act\}"/;
  assert.match(confirm, v1Confirm);
  assert.match(confirm, /v1\("DELETE", "\/api\/v1\/radio\/confirmations\/\{kind\}\/\{act\}"/);
  assert.match(src("shell/KeepDialog.tsx"), v1Confirm);
  assert.doesNotMatch(confirm, /(post|del|get)\b[^(]*\(\s*[`"]\/radio\//, "no page route left");
  // a station a change of region kept stricter is confirmed through the API's own call for it
  const stations = src("manage/Stations.tsx");
  assert.match(
    stations,
    /v1\("POST", "\/api\/v1\/stations\/\{id\}\/confirm", \{\s*params: \{ id: s\.id \},\s*body: \{ follow_region: s\.privacy_region \},/,
  );
  assert.doesNotMatch(stations, /acknowledge: true/, "no acknowledge sent in a station's change");
});

test("What's kept: no words-in-alerts switch; a refusal asks in place; what waits and what was given are shown", () => {
  const r = src("manage/Radio.tsx");
  assert.doesNotMatch(r, /quote_in_alerts|Words in alerts/);
  assert.match(
    r,
    /\{asksFirst\(confs, cls\) && <Tag tone="muted">asks first<\/Tag>\}/,
    "the tag comes from the confirmations view",
  );
  assert.doesNotMatch(r, /needs_ack/, "never from the policies' old field");
  assert.match(r, /askOf\(e\.data\)/);
  assert.match(r, /<ConfirmTick ask=\{pending\.ask\} then=\{\(\) => set\(pending\.changes\)\} \/>/);
  assert.match(r, /<WaitingLines lines=\{waiting\}/);
  assert.match(r, /<ConfirmedLine\s+/);
  assert.match(
    src("manage/Status.tsx"),
    /s\.radio_waiting\?\.length > 0[\s\S]{0,300}<WaitingLines lines=\{s\.radio_waiting\}/,
  );
});

test("asks first: only while listening to the kind asks and isn't confirmed, as the confirmations view says", () => {
  const view = {
    kinds: {
      utility: {
        name: "aircraft and ship radio",
        acts: { listen: null, keep_more: null, send_out: null },
        says: {},
      },
      private: {
        name: "walkie-talkies",
        acts: { listen: { at: 1, by: "page" }, keep_more: null },
        says: {},
      },
      amateur: { name: "radio amateurs", acts: { keep_more: null, send_out: null }, says: {} },
    },
    waiting: [],
  };
  assert.equal(asksFirst(view, "utility"), true);
  assert.equal(asksFirst(view, "private"), false, "confirmed");
  assert.equal(asksFirst(view, "amateur"), false, "listening to it asks nothing");
  assert.equal(asksFirst(view, "digital"), false, "not in the view: asks nothing");
  assert.equal(asksFirst(null, "utility"), false, "not loaded yet: no tag");
});
