// Taking a confirmation back says what it does first, in the server's words from its real
// behaviour and counts (confirmations.kinds[kind].taking_back[act]): beside Take back for listening
// and leaving this Mac, one press; for keeping more, which removes what was kept, a second press
// after that sentence shown whole in place, with no dialog. One given in the stations file says so
// instead of offering a button that can't work.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  BACK_WORDS,
  asksTwice,
  removeLabel,
  takingBack,
  takingBackCount,
} from "../src/manage/confirmWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const confs = {
  kinds: {
    utility: {
      name: "Utility",
      acts: { listen: { at: 1, by: "page" }, keep_more: { at: 1, by: "page" } },
      says: {},
      taking_back: {
        listen: "Its station stays listed, switched off.",
        keep_more: "Removes within a minute: 1 line heard on it.",
        send_out: null,
      },
    },
  },
  waiting: [],
};

test("what taking back does, from the server only, and which act asks twice", () => {
  assert.equal(takingBack(confs, "utility", "listen"), "Its station stays listed, switched off.");
  assert.equal(takingBack(confs, "utility", "send_out"), null, "not given: nothing to say");
  assert.equal(takingBack(confs, "private", "listen"), null);
  assert.equal(
    takingBack(
      { kinds: { utility: { name: "Utility", acts: {}, says: {} } }, waiting: [] },
      "utility",
      "listen",
    ),
    null,
    "an older server says nothing",
  );
  assert.equal(asksTwice("keep_more"), true);
  assert.equal(asksTwice("listen"), false);
  assert.equal(asksTwice("send_out"), false);
  assert.equal(BACK_WORDS.remove, "Take it back and remove what was kept");
  assert.equal(BACK_WORDS.leave, "Leave it");
  assert.doesNotMatch(
    BACK_WORDS.removes,
    /minute|hour|day|\d/,
    "without the server's sentence, no time it doesn't give",
  );
});

test("the second press names removing only when something would be removed, or the server doesn't count", () => {
  const counted = (n) => ({
    kinds: {
      utility: {
        name: "Utility",
        acts: { keep_more: { at: 1, by: "page" } },
        says: {},
        taking_back_count: { keep_more: n, listen: null },
      },
    },
    waiting: [],
  });
  assert.equal(takingBackCount(counted(4), "utility", "keep_more"), 4);
  assert.equal(takingBackCount(counted(0), "utility", "keep_more"), 0);
  assert.equal(takingBackCount(counted(4), "utility", "listen"), null);
  assert.equal(
    takingBackCount(confs, "utility", "keep_more"),
    null,
    "an older server doesn't count",
  );
  assert.equal(removeLabel(4), "Take it back and remove what was kept");
  assert.equal(removeLabel(0), "Take it back", "nothing to remove: no false label");
  assert.equal(
    removeLabel(null),
    "Take it back and remove what was kept",
    "not counted: removal can't be ruled out",
  );
  const c = src("manage/Confirm.tsx");
  assert.match(c, /\{removeLabel\(count\)\}\s*<\/Button>/);
  assert.match(src("manage/Radio.tsx"), /backCount=\{takingBackCount\(confs, cls, a\)\}/);
});

test("the line given: one press with its sentence beside it, or a second press after the sentence in place", () => {
  const c = src("manage/Confirm.tsx");
  assert.match(c, /\{here && !twice && <BackWhat sentence=\{what\} \/>\}/);
  assert.match(
    c,
    /: twice \?\s+\(?\s*<button\s+ref=\{opener\}\s+type="button"\s+className="cf-link"\s+aria-expanded=\{asking\}\s+onClick=\{\(\) => setAsking\(true\)\}/,
    "the first press only opens",
  );
  assert.match(
    c,
    /\{asking &&\s+\(?\s*<BackAsk sentence=\{what\} count=\{backCount\} busy=\{busy\} onYes=\{back\} onNo=\{leave\} \/>\s*\)?\s*\}/,
  );
  assert.match(
    c,
    /const leave = \(\) => \{\s+setAsking\(false\);\s+requestAnimationFrame\(\(\) => opener\.current\?\.focus\(\)\);\s+\};/,
    "Leave it hands the keyboard back",
  );
  assert.match(
    c,
    /\{!here && what \?\s+\(?\s*<span className="cf-by">\{what\}<\/span>/,
    "the stations file's sentence in place of a button",
  );
  // In place, never over the page: no dialog, the sentence focused so it is read first.
  const ask = c.slice(c.indexOf("function BackAsk"), c.indexOf("const BackWhat"));
  assert.doesNotMatch(ask, /role="dialog"|aria-modal/);
  assert.match(
    ask,
    /<p ref=\{said\} tabIndex=\{-1\}>\s*\{sentence \|\| BACK_WORDS\.removes\}\s*<\/p>/,
  );
});

test("the tick given: unticking keep-more asks first; the others say what they do", () => {
  const c = src("manage/Confirm.tsx");
  assert.match(c, /if \(!v && asksTwice\(ask\.act\) && !sure\) return setAsking\(true\);/);
  assert.match(
    c,
    /\{on && takeBackHere\(given\) && !asksTwice\(ask\.act\) && <BackWhat sentence=\{back\} \/>\}/,
  );
  assert.match(c, /onYes=\{\(\) => change\(false, true\)\}/);
});

test("every place a confirmation is taken back passes what that does", () => {
  assert.match(
    src("manage/Radio.tsx"),
    /<ConfirmedLine\s+key=\{a\}\s+kind=\{cls\}\s+act=\{a\}\s+given=\{g\}\s+back=\{takingBack\(confs, cls, a\)\}/,
  );
  assert.match(
    src("manage/WhereModels.tsx"),
    /<ConfirmedLine\s+kind=\{cls\}\s+act="send_out"\s+given=\{given\}\s+back=\{takingBack\(confs, cls, "send_out"\)\}/,
  );
  assert.match(src("journey/Journey.tsx"), /back=\{takingBack\(confs, ask\.kind, "listen"\)\}/);
  const css = src("manage/confirm.css");
  assert.match(
    css,
    /\.cf-back-ask \{[^}]*max-width: 66ch;/,
    "room for three lines on a phone, beside the button rather than a tooltip",
  );
});
