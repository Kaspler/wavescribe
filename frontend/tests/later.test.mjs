// A station's translation giving way, and translating its lines afterwards: the header's words,
// the pauses the page remembers once they end, a request's progress and refusals, the chips.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  LATER_HELPS,
  PAUSED_HEAD,
  isEnded,
  laterOf,
  laterProgress,
  laterWords,
  moreToAsk,
  newlyTranslated,
  pausedOf,
  pausedOnly,
  refusalWords,
  trackPauses,
  translatedIn,
  translatedLater,
} from "../src/lib/later.ts";
import { T, pausedLines } from "../src/reading/strings.ts";

const MESSAGE =
  "Translation paused: catching up. This Mac fell behind with translation, so this station's lines stay in their own language for now.";
const REASON =
  "Translation paused on Harbour FM: this Mac fell behind and is catching up. Its words are still written down as they are said";
const req = (o = {}) =>
  laterOf({
    id: "a1b2c3d4",
    station: "harbour",
    languages: ["en"],
    state: "translating",
    total: 40,
    done: 12,
    failed: 0,
    gone: 0,
    found: 40,
    skipped: 0,
    translated: [5, 6],
    message: "",
    ...o,
  });

test("the header says Translation paused, with the load's own reason, only when that is why it is behind", () => {
  const paused = {
    harbour: { translation_paused: { since: 1, lines: 3, message: MESSAGE } },
    city: {},
  };
  assert.equal(pausedOnly({ load: { state: "behind", reason: REASON }, stations: paused }), true);
  assert.equal(PAUSED_HEAD, "Translation paused");
  assert.deepEqual(pausedLines(REASON), [`${REASON}.`]);
  // text late, or translation late, says Behind as before, even with a station paused
  assert.equal(
    pausedOnly({
      load: { state: "behind", reason: "Text is 2 min behind on City News" },
      stations: paused,
    }),
    false,
  );
  assert.equal(
    pausedOnly({ load: { state: "overloaded", reason: REASON }, stations: paused }),
    false,
  );
  assert.equal(
    pausedOnly({ load: { state: "behind", reason: REASON }, stations: { harbour: {} } }),
    false,
  );
  assert.equal(pausedOnly({ load: { state: "ok", reason: null }, stations: paused }), false);
  assert.equal(pausedOnly(null), false);
});

test("a station's pause is read from its status; anything else is no pause", () => {
  assert.deepEqual(pausedOf({ since: 100.5, lines: 7, message: MESSAGE }), {
    since: 100.5,
    lines: 7,
    message: MESSAGE,
  });
  assert.equal(pausedOf(null), null);
  assert.equal(pausedOf({ since: 1, lines: 2 }), null);
  assert.deepEqual(pausedOf({ message: MESSAGE, lines: -3 }), {
    since: 0,
    lines: 0,
    message: MESSAGE,
  });
});

test("a pause that ends with lines left untranslated is offered; paused again, it isn't until that ends", () => {
  const p = { since: 100, lines: 12, message: MESSAGE };
  let s = trackPauses({}, { harbour: { translation_paused: p } }, {}, 200);
  assert.deepEqual(Object.keys(s.paused), ["harbour"]);
  assert.deepEqual(s.resumed, {});
  s = trackPauses(s.paused, { harbour: { translation_paused: null } }, s.resumed, 300);
  assert.deepEqual(s.resumed, { harbour: { since: 100, lines: 12, at: 300 } });
  assert.deepEqual(s.paused, {});
  // paused again: the offer waits for this pause to end
  s = trackPauses(
    s.paused,
    { harbour: { translation_paused: { ...p, since: 400, lines: 2 } } },
    s.resumed,
    400,
  );
  assert.deepEqual(s.resumed, {});
  // a station stopped while paused is offered too: its lines are still untranslated
  s = trackPauses(s.paused, {}, s.resumed, 500);
  assert.deepEqual(s.resumed, { harbour: { since: 400, lines: 2, at: 500 } });
  // a pause that left nothing untranslated offers nothing
  s = trackPauses({ city: { since: 1, lines: 0, message: MESSAGE } }, {}, {}, 600);
  assert.deepEqual(s.resumed, {});
});

test("a request is read from the server's answer; anything else is none", () => {
  assert.equal(req().total, 40);
  assert.deepEqual(req().translated, [5, 6]);
  assert.equal(laterOf({ id: "x", station: "s", state: "sleeping" }), null);
  assert.equal(laterOf(null), null);
  const odd = laterOf({
    id: "x",
    station: "s",
    state: "done",
    total: "9",
    translated: [1, "2", 3.5],
  });
  assert.equal(odd.total, 0);
  assert.deepEqual(odd.translated, [1]);
});

test("progress reads as 12 of 40 lines, and each state says what it is doing in plain words", () => {
  assert.equal(laterProgress(req()), "12 of 40 lines");
  assert.equal(laterProgress(req({ total: 1, done: 0 })), "0 of 1 line");
  assert.equal(laterWords(req()), "Translating behind what is being said now: 12 of 40 lines.");
  assert.equal(
    laterWords(req({ state: "held" })),
    "Waiting while the Mac catches up with live translation: 12 of 40 lines.",
  );
  assert.equal(
    laterWords(req({ state: "queued", done: 0 })),
    "Waiting for the lines asked for before: 0 of 40 lines.",
  );
  assert.equal(laterWords(req({ state: "cancelled" })), "Stopped after 12 of 40 lines.");
  assert.equal(
    laterWords(
      req({
        state: "failed",
        message: "The translation model couldn't be loaded (12 of 40 lines translated)",
      }),
    ),
    "The translation model couldn't be loaded (12 of 40 lines translated).",
  );
  assert.equal(
    laterWords(req({ state: "done", done: 38, failed: 2 })),
    "Translated 38 of 40 lines. The model couldn't translate 2 of them.",
  );
  assert.equal(
    laterWords(req({ state: "done", done: 40, found: 160 })),
    "Translated 40 of 40 lines. 120 more lines have no translation: ask again for them.",
  );
});

test("once ended, the offer comes back when it stopped short or found more than it took", () => {
  assert.equal(isEnded(req()), false);
  assert.equal(isEnded(req({ state: "held" })), false);
  assert.equal(moreToAsk(req({ state: "done", done: 40 })), false);
  assert.equal(moreToAsk(req({ state: "done", done: 40, found: 41 })), true);
  assert.equal(moreToAsk(req({ state: "cancelled" })), true);
  assert.equal(moreToAsk(req({ state: "failed" })), true);
});

test("each refusal in plain words, by its code; another keeps the server's own", () => {
  assert.equal(
    refusalWords("nothing_untranslated", "Harbour FM", "x"),
    "Nothing to translate: every line Harbour FM said in the last 24 hours has its translation.",
  );
  assert.match(
    refusalWords("nothing_untranslated", "Harbour FM", "x", 3),
    /^Nothing to translate: the 3 lines of Harbour FM .* couldn't translate before/,
  );
  assert.match(
    refusalWords("no_languages", "Harbour FM", "x"),
    /^Harbour FM isn't translated into any language\. Choose one under Translate into first/,
  );
  assert.match(refusalWords("no_translator", "H", "x"), /Download one under Settings → Languages/);
  assert.match(refusalWords("too_many", "H", "x"), /Let one finish, or stop one\.$/);
  assert.match(refusalWords("bad_range", "H", "x"), /start must come before its end/);
  assert.match(refusalWords("bad_limit", "H", "x"), /more lines than can be translated at once/);
  assert.equal(refusalWords("something_new", "H", "The server says why"), "The server says why.");
  assert.equal(refusalWords(undefined, "H", ""), "Translating couldn't start.");
});

test("lines translated since last looked at are read again once each", () => {
  let seen = new Set();
  let got = newlyTranslated(seen, [9, 8]);
  assert.deepEqual(got.fresh, [9, 8]);
  got = newlyTranslated(got.seen, [9, 8, 7]);
  assert.deepEqual(got.fresh, [7]);
  assert.deepEqual([...got.seen].sort(), [7, 8, 9]);
});

test("a window of older lines is read again only when it shows a line just translated", () => {
  const win = [{ id: 40 }, { id: 41 }, { id: null }, { id: 42 }];
  assert.equal(translatedIn(win, new Set([41])), true);
  assert.equal(translatedIn(win, new Set([7, 8])), false);
  assert.equal(translatedIn(win, undefined), false);
  assert.equal(translatedIn(null, new Set([41])), false, "no window open");
});

test("a line translated afterwards says so in a quiet chip; busy and no model offer translating later", () => {
  const same = (a, b) => a.split("-")[0] === b.split("-")[0];
  assert.equal(translatedLater(["translated:en:later"], "en-GB", same), true);
  assert.equal(translatedLater(["translated:en:later"], "fr", same), false);
  assert.equal(translatedLater(["untranslated:en:busy"], "en", same), false);
  assert.equal(translatedLater(undefined, "en", same), false);
  assert.ok(LATER_HELPS.has("busy") && LATER_HELPS.has("no_model") && !LATER_HELPS.has("declined"));
  assert.equal(
    T.noTranslationWhy("busy", "Spanish"),
    "No translation: the Mac was too busy to translate this line in time. These are the words as heard, in Spanish.",
  );
});
