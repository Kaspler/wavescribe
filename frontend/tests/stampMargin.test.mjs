// The margin a transcript's times are in is as wide as the widest time a line can show, so an
// earlier day's "30 Nov, 10:00" fits beside other stations as today's "09:30" does, never cut at
// the column's left edge. The forms come from the machine's language, so the page measures them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { stampForms, whenLabel } from "../src/lib/time.ts";
import { MARGIN_MIN_PX, MARK_PX, fitStampMargin, marginFor } from "../src/reading/stampMargin.ts";

const src = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf8");
/** A time with its digits set apart: each run of them as one mark, and how many there are. Digits
 * are drawn equally wide (.num), so two times of one skeleton differ only by their digit count. */
const shape = (s) => ({ skeleton: s.replace(/\d+/g, "#"), digits: s.replace(/\D/g, "").length });
/** Whether a time is one of the measured forms, or the same with fewer digits (narrower). */
const covered = (label) => {
  const s = shape(label);
  return stampForms()
    .map(shape)
    .some((f) => f.skeleton === s.skeleton && f.digits >= s.digits);
};

test("every time a line can show, today's, an earlier day's, another year's, is a measured form or narrower", () => {
  const now = new Date();
  const at = (days, h, m) =>
    new Date(now.getFullYear(), now.getMonth(), now.getDate() - days, h, m) / 1000;
  for (const [h, m] of [
    [0, 0],
    [9, 5],
    [23, 59],
  ]) {
    assert.match(whenLabel(at(0, h, m)), /^\d{2}\D\d{2}$/, "today's is the clock time alone");
    // Every day of the last two years and more, so every month and day of another year too.
    for (let d = 1; d <= 800; d++)
      assert.ok(covered(whenLabel(at(d, h, m))), `"${whenLabel(at(d, h, m))}" is measured`);
  }
});

test("an earlier day's time says its date, so it is wider than today's", () => {
  const [today, ...earlier] = stampForms();
  assert.equal(earlier.length, 12, "one form a month");
  for (const f of earlier) assert.ok(f.length > today.length, `"${f}" is longer than "${today}"`);
  assert.ok(!earlier.some((f) => f.includes("2026")), "no year is written");
});

test("the margin is the widest time with the play mark, never narrower than it was", () => {
  // The mark is the 10 px play icon and the 4 px gap before a time with sound.
  assert.match(
    src("reading/Column.tsx"),
    /<Icon name="play" size=\{10\} \/>\s*<time className="num">\{whenLabel\(para\.start\)\}<\/time>/,
  );
  assert.match(
    src("reading/reading.css"),
    /\n\.ts \{[^}]*\bgap: 4px;[^}]*\bfont-size: var\(--t-sm\);/,
  );
  assert.equal(MARK_PX, 10 + 4);
  assert.equal(marginFor(30), MARGIN_MIN_PX, "today's time alone keeps the margin it had");
  assert.equal(
    marginFor(75.2),
    76 + MARK_PX,
    "an earlier day's widens it, rounded up so it never clips",
  );
});

/** A page that draws each character `px.value` wide, and only in its body. */
function fakePage(px) {
  const set = {};
  const heard = {};
  const body = {
    kids: [],
    append(el) {
      this.kids.push(el);
    },
  };
  const element = () => ({
    style: { cssText: "" },
    className: "",
    textContent: "",
    attrs: {},
    kids: [],
    setAttribute(k, v) {
      this.attrs[k] = v;
    },
    append(el) {
      this.kids.push(el);
    },
    remove() {
      body.kids.splice(body.kids.indexOf(this), 1);
    },
    getBoundingClientRect() {
      const drawn = body.kids.includes(this);
      return {
        width: drawn ? Math.max(...this.kids.map((k) => k.textContent.length * px.value)) : 0,
      };
    },
  });
  const made = [];
  const doc = {
    body,
    createElement: () => {
      const el = element();
      made.push(el);
      return el;
    },
    documentElement: {
      style: {
        setProperty: (k, v) => {
          set[k] = v;
        },
      },
    },
    fonts: {
      addEventListener: (type, fn) => {
        heard[type] = fn;
      },
    },
  };
  return { doc, set, heard, body, made };
}

test("the page measures every form as a time is drawn, sets the margin, and again once its fonts load", () => {
  const px = { value: 6 };
  const page = fakePage(px);
  const longest = Math.max(...stampForms().map((f) => f.length));
  fitStampMargin(page.doc);
  assert.equal(page.set["--ts-w"], `${marginFor(longest * 6)}px`);
  const [ruler, ...forms] = page.made;
  assert.deepEqual(
    forms.map((f) => f.textContent),
    stampForms(),
    "every form, as the line's time is written",
  );
  assert.ok(
    forms.every((f) => f.className === "num"),
    "with equally wide digits, as .ts draws them",
  );
  assert.match(ruler.style.cssText, /font-size:var\(--t-sm\)/, "at the time's own size");
  assert.match(ruler.style.cssText, /visibility:hidden/);
  assert.equal(ruler.attrs["aria-hidden"], "true");
  assert.deepEqual(page.body.kids, [], "the ruler is gone once measured");
  px.value = 6.5; // the page's own font, wider than the fallback the first measure used
  page.heard.loadingdone();
  assert.equal(page.set["--ts-w"], `${marginFor(longest * 6.5)}px`);
  assert.deepEqual(page.body.kids, []);
});

test("everything lined up with the times uses the measured margin, set before the page is drawn", () => {
  const css = src("reading/reading.css");
  assert.match(
    css,
    /\n\.para \{\s+display: grid;\s+grid-template-columns: var\(--ts-w\) minmax\(0, 1fr\);\s+column-gap: 12px;/,
  );
  assert.match(
    css,
    /\n\.col-note \{\s+display: grid;\s+grid-template-columns: var\(--ts-w\) minmax\(0, 1fr\);\s+column-gap: 12px;/,
  );
  assert.match(
    css,
    /\n\.col-empty \{\s+padding: var\(--s8\) 0 0 calc\(var\(--ts-w\) \+ 12px\);\s+max-width: calc\(52ch \+ var\(--ts-w\) \+ 12px\);/,
  );
  assert.match(
    css,
    /\n\.transcript-inner \{\s+max-width: calc\(var\(--measure\) \+ var\(--ts-w\) \+ 12px\);/,
  );
  assert.doesNotMatch(css, /grid-template-columns: 52px/, "no fixed margin a dated time overflows");
  assert.match(src("styles/tokens.css"), new RegExp(`--ts-w: ${MARGIN_MIN_PX}px;`));
  const main = src("main.tsx");
  assert.ok(
    main.indexOf("fitStampMargin();") > 0 &&
      main.indexOf("fitStampMargin();") < main.indexOf("createRoot("),
  );
});
