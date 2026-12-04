// What Wavescribe asks once per kind of radio, on the page: the ask a refusal carries, who gave a
// confirmation, what taking one back stopped, and the rules that don't bend (the server's sentence
// word for word, never ticked for the person, one tick everywhere). Made-up kinds and sentences.
import assert from "node:assert/strict";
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
import { elements, hasClass, inside, page, render, text } from "./render.mjs";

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

test("the tick is the shared one beside the server's sentence word for word, never ticked for the person", async () => {
  const { ConfirmTick } = await page("manage/Confirm.tsx");
  const ask = { kind: "k1", act: "listen", says: "S1, in the server's own words." };
  const open = render(ConfirmTick, { ask });
  const [box] = elements(open, "input");
  assert.equal(box.type, "checkbox");
  assert.equal("checked" in box, false, "never ticked for the person");
  assert.deepEqual(inside(open, "label").map(text), [ask.says], "the server's words, only those");
  const tick = elements(open, "div").find((d) => hasClass(d, "need-tick"));
  assert.ok(tick, "the one tick every place uses (components/ui NeedTick)");
  assert.equal("data-need" in tick, false, "in Settings ticking is the act itself, never missing");
  const given = render(ConfirmTick, { ask, given: { at: 1764417600, by: "page" } });
  assert.equal("checked" in elements(given, "input")[0], true, "ticked once given");
});

test("a confirmation given is taken back where it was given: here, or only in the stations file", async () => {
  const { ConfirmedLine } = await page("manage/Confirm.tsx");
  const line = (act, given) => render(ConfirmedLine, { kind: "k1", act, given, onChanged() {} });
  const here = elements(line("listen", { at: 1764417600, by: "page" }), "button");
  assert.equal(here.length, 1, "Take back, in place");
  assert.equal("aria-expanded" in here[0], false, "once: it removes nothing kept");
  const [twice] = elements(line("keep_more", { at: 1764417600, by: "page" }), "button");
  assert.equal(twice["aria-expanded"], "false", "keep-more asks a second press first");
  assert.deepEqual(elements(line("listen", { at: null, by: "stations file" }), "button"), []);
});

test("what waits for a confirmation is the server's line, with its choices", async () => {
  const { WaitingLines } = await page("manage/Confirm.tsx");
  const lines = [
    { kind: "k1", act: "keep_more", line: "L1, as the server says it.", back_to_days: 3 },
    { kind: "k2", act: "listen", line: "L2, as the server says it." },
  ];
  const html = render(WaitingLines, { lines, confs: { kinds: {}, waiting: lines }, then() {} });
  assert.deepEqual(inside(html, "p").map(text), [lines[0].line, lines[1].line]);
  const choices = inside(html, "li").map((li) => elements(li, "button"));
  assert.deepEqual(
    choices.map((b) => b.length),
    [2, 1],
    "Confirm…, and back to the default days where the server offers it",
  );
  assert.deepEqual(
    choices.map(([opener]) => opener["aria-expanded"]),
    ["false", "false"],
    "Confirm… opens the sentence to tick, closed until pressed",
  );
});

test("one way to confirm: the kind's own call, taken back the same way, and a station's for its region", async (t) => {
  const sent = [];
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  globalThis.fetch = async (url, init) => {
    sent.push([init.method, url, init.body ?? null]);
    return new Response("{}", { status: 200 });
  };
  const { confirmKind, confirmStation, takeBack } = await import("../src/lib/confirmations.ts");
  await confirmKind("k1", "listen");
  await takeBack("k1", "keep_more");
  await confirmStation("s1", "utility");
  assert.deepEqual(sent, [
    ["POST", "/api/v1/radio/confirmations/k1/listen", null],
    ["DELETE", "/api/v1/radio/confirmations/k1/keep_more", null],
    ["POST", "/api/v1/stations/s1/confirm", '{"follow_region":"utility"}'],
  ]);
  assert.equal("acknowledge" in JSON.parse(sent[2][2]), false, "no acknowledge in a station's");
  // Radio's own (a band's guide, the plan sheet) make the same calls for listening
  const { confirmListen, withdrawListen } = await import("../src/radio/data.ts");
  sent.length = 0;
  await confirmListen("k2");
  assert.deepEqual(await withdrawListen("k2"), {
    name: "k2",
    withdrawn: true,
    stopped: { stations: [], ear: false, tuned: [] },
  });
  assert.deepEqual(sent, [
    ["POST", "/api/v1/radio/confirmations/k2/listen", null],
    ["DELETE", "/api/v1/radio/confirmations/k2/listen", null],
  ]);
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
