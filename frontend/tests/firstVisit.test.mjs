// The first-visit notes: when a screen's note shows by itself (lib/firstVisit.ts), what each says
// (help/notes.ts), that every label it names is a string the page shows, and where the page puts
// them: in the flow of each screen, the alert's after the alert, none on the terms or the first
// start, found again from the header's ? and from Help.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import {
  NO_NOTES,
  PLACED_IN_RADIO,
  afterNever,
  afterNotNow,
  afterShown,
  allAgain,
  hiddenCount,
  screenOf,
  setOn,
  showsItself,
} from "../src/lib/firstVisit.ts";
import { NOTES, lineParts } from "../src/help/notes.ts";
import { DESCRIBED, SETTINGS_DESCRIBED } from "../src/lib/router.ts";

const SRC = new URL("../src/", import.meta.url).pathname;
const src = (f) => readFileSync(join(SRC, f), "utf8");

test("a note shows by itself the first time, stays through the visit, and Not now brings it back once", () => {
  let r = NO_NOTES;
  assert.equal(showsItself(r, "storage", "v1"), true, "the first time");
  r = afterShown(r, "storage", "v1");
  assert.equal(
    showsItself(r, "storage", "v1"),
    true,
    "back and forth in the same visit: still there",
  );
  assert.equal(afterShown(r, "storage", "v1"), r, "counted once per visit");
  assert.equal(showsItself(r, "storage", "v2"), false, "seen and left alone: not again by itself");
  let later = afterNotNow(r, "storage", "v1");
  assert.equal(showsItself(later, "storage", "v1"), false, "Not now: gone for this visit");
  assert.equal(showsItself(later, "storage", "v2"), true, "and back once in a later visit");
  later = afterShown(later, "storage", "v2");
  assert.equal(showsItself(later, "storage", "v3"), false, "only once");
  later = afterNotNow(later, "storage", "v3");
  assert.equal(
    showsItself(later, "storage", "v4"),
    false,
    "Not now again doesn't bring it back again",
  );
});

test("Don't show again: never by itself; the switch; and all of them once more", () => {
  const r = afterNever(afterShown(NO_NOTES, "health", "v1"), "health", "v1");
  assert.equal(showsItself(r, "health", "v1"), false);
  assert.equal(showsItself(r, "health", "v9"), false);
  assert.equal(hiddenCount(r), 1);
  const off = setOn(NO_NOTES, false);
  assert.equal(showsItself(off, "radio", "v1"), false, "notes off: none by itself");
  assert.equal(showsItself(setOn(off, true), "radio", "v1"), true);
  const again = allAgain(r);
  assert.equal(showsItself(again, "health", "v9"), true, "Show them all again");
  assert.equal(hiddenCount(again), 0);
  assert.equal(allAgain(off).off, true, "the switch stays as it was");
});

test("a note that waits for another: only in a later visit, and never beside it", () => {
  let r = NO_NOTES;
  assert.equal(
    showsItself(r, "tuning", "v1", "radio"),
    false,
    "The radio around you hasn't shown yet",
  );
  r = afterShown(r, "radio", "v1");
  assert.equal(showsItself(r, "tuning", "v1", "radio"), false, "not in the same visit");
  assert.equal(showsItself(r, "tuning", "v2", "radio"), true, "the next visit");
  const back = afterNotNow(r, "radio", "v1");
  assert.equal(
    showsItself(back, "tuning", "v2", "radio"),
    false,
    "The radio around you comes back then: one note at a time",
  );
});

test("which screen a route shows, and none on the terms, the first start or a frequency link", () => {
  assert.equal(screenOf({ kind: "live" }), "live");
  assert.equal(screenOf({ kind: "find", q: "" }), null, "no results yet");
  assert.equal(screenOf({ kind: "find", q: "flood" }), "find");
  // Radio's views, once Radio's pages place their notes (PLACED_IN_RADIO); none before.
  PLACED_IN_RADIO.add("radio");
  PLACED_IN_RADIO.add("look");
  PLACED_IN_RADIO.add("plan");
  PLACED_IN_RADIO.add("events");
  PLACED_IN_RADIO.add("caught");
  assert.equal(screenOf({ kind: "radio" }), "radio");
  assert.equal(screenOf({ kind: "radio", look: true }), "look");
  assert.equal(screenOf({ kind: "radio", plan: true }), "plan");
  assert.equal(screenOf({ kind: "radio", caught: true, events: true }), "events");
  assert.equal(screenOf({ kind: "radio", caught: true }), "caught");
  PLACED_IN_RADIO.clear();
  assert.equal(screenOf({ kind: "radio" }), null, "not placed: no note offered");
  assert.equal(screenOf({ kind: "radio", at: { mhz: 100 } }), null);
  assert.equal(screenOf({ kind: "settings", page: "storage" }), "storage");
  assert.equal(screenOf({ kind: "terms" }), null);
  assert.equal(screenOf({ kind: "start" }), null);
});

test("each note: a short title, three lines, and the guide the router names for its screen", () => {
  for (const [id, n] of Object.entries(NOTES)) {
    const words = n.title.split(/\s+/).length;
    assert.ok(
      (words >= 2 && words <= 4) || n.title === "Look around" || n.title === "My setup",
      `${id}: title of two to four words`,
    );
    assert.equal(n.lines.length, 3, id);
    assert.doesNotMatch(n.lines[0], /\*\*/, `${id}: line 1 is the idea, with no label in it`);
    const own =
      id in SETTINGS_DESCRIBED ? SETTINGS_DESCRIBED[id] : id in DESCRIBED ? DESCRIBED[id] : null;
    if (own) assert.equal(n.guide, own, `${id}: Read the guide opens the screen's own part`);
  }
  for (const id of [...Object.keys(DESCRIBED), ...Object.keys(SETTINGS_DESCRIBED)]) {
    if (id === "terms" || id === "start")
      assert.ok(!(id in NOTES), `${id}: nothing stands before it`);
    else assert.ok(id in NOTES, `${id} has its note`);
  }
  for (const n of Object.values(NOTES)) if (n.after) assert.ok(n.after in NOTES);
  assert.deepEqual(lineParts("Type in **Search or ask**, so *flood* finds"), [
    { text: "Type in " },
    { text: "Search or ask", label: true },
    { text: ", so " },
    { text: "flood", example: true },
    { text: " finds" },
  ]);
});

/** Every .ts and .tsx file under src, but the notes themselves. */
function sources(dir = SRC) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return sources(p);
    return /\.tsx?$/.test(f) && !p.endsWith("help/notes.ts") ? [readFileSync(p, "utf8")] : [];
  });
}

test("every label a note names is a string the page shows, so a renamed button can't leave it pointing at nothing", () => {
  const labelsOf = (n) =>
    n.lines.flatMap((l) =>
      lineParts(l)
        .filter((p) => p.label)
        .map((p) => p.text),
    );
  const all = sources().join("\n");
  // Built from parts on the page, not one string: named here, never skipped quietly.
  const BUILT = {
    "Download what's missing": "Languages' button, with the size after it",
    Aa: "Read's text button, its label set apart from its text",
  };
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  for (const [id, n] of Object.entries(NOTES)) {
    for (const label of labelsOf(n)) {
      if (label in BUILT) continue;
      const literal = new RegExp(`["'\`]${esc(label)}["'\`]|>\\s*${esc(label)}\\s*<`);
      assert.match(all, literal, `${id}: "${label}" is no longer a string on the page`);
    }
  }
  for (const label of Object.keys(BUILT))
    assert.ok(
      Object.values(NOTES).some((n) => labelsOf(n).includes(label)),
      `${label}: still named by a note`,
    );
});

test("where the notes stand: in each screen's flow, the alert's after it, Read's above the columns", () => {
  assert.match(
    src("manage/Manage.tsx"),
    /<h2 className="m-title" id="m-title">\s*\{current\[1\]\}\s*<\/h2>\n\s+<FirstVisit screen=\{current\[0\]\} \/>/,
  );
  assert.match(
    src("help/Help.tsx"),
    /\{W\.screensTitle\}\s*<\/h1>\n\s+<FirstVisit screen="help" \/>/,
  );
  assert.match(
    src("reading/Reading.tsx"),
    /\{note && !\(first && !ids\.length\) && <FirstVisit screen=\{note\} className="fv-strip" \/>\}\n\s+\{content\}/,
  );
  assert.match(
    src("shell/Earlier.tsx"),
    /\{bar\}\n\s+<FirstVisit screen="earlier" className="fv-strip" \/>/,
  );
  assert.match(
    src("shell/InternetPage.tsx"),
    /Stations from around the world<\/h1>\n\s+<FirstVisit screen="internet" \/>/,
  );
  assert.match(
    src("radio/setup/MySetup.tsx"),
    /<h2 className="m-title">My setup<\/h2>\n\s+<FirstVisit screen="setup" \/>/,
  );
  assert.match(
    src("radio/setup/MySetup.tsx"),
    /\{setup\.receivers\.some\(\(r\) => !r\.antenna\) && <FirstVisit screen="antenna" \/>\}/,
  );
  const alerts = src("reading/Alerts.tsx");
  assert.match(
    alerts,
    /\{focused && <FirstVisit screen="alert" className="fv-in-alert" \/>\}\n\s+<\/div>\n\s+\)\}\n\s+<\/li>/,
    "after the alert and its buttons, never before",
  );
  // Nothing over the page: no backdrop, no dialog, no focus taken when it appears.
  const fv = src("help/FirstVisit.tsx");
  assert.match(fv, /role="note"/);
  assert.match(
    fv,
    /const t = setTimeout\(\(\) => keepNotes\(afterShown\(notes\(\), screen, VISIT\)\), SEEN_AFTER_MS\);\n\s+return \(\) => clearTimeout\(t\);/,
    "seen once it stood a moment, not when the page passed through",
  );
  assert.doesNotMatch(
    fv.replace(/^\/\/.*$/gm, ""),
    /role="dialog"|aria-modal|autoFocus|className="[^"]*backdrop/,
  );
  assert.match(
    fv,
    /<Button variant="ghost" size="sm" onClick=\{\(\) => close\("later"\)\}>\s*\{NOTE_WORDS\.notNow\}\s*<\/Button>\n\s+<Button variant="ghost" size="sm" onClick=\{\(\) => close\("never"\)\}>\s*\{NOTE_WORDS\.never\}\s*<\/Button>/,
    "the two weigh the same",
  );
  assert.match(
    fv,
    /hiddenHere: "Hidden on this screen\. To turn off the notes on every screen:",\n\s+hiddenWhere: "Help → Notes on each screen",/,
  );
});

test("found again from Help: each screen's note, the switch, and all of them once more", () => {
  const help = src("help/Help.tsx");
  assert.match(
    help,
    /const noteOf = \(s: \{ note: \[string, string\]; here\?: true \}\) =>\s+\(S\.manage \|\| !!s\.here\) && !!screenOf\(parse\(s\.note\[1\]\)\);/,
    "only a note its screen shows",
  );
  assert.match(
    help,
    /onClick=\{\(\) => \{\s+NOTE\.open = s\.note\[0\];\s+NOTE\.hidden = null;\s+emit\("notes"\);\s+go\(s\.note\[1\]\);\s+\}\}/,
  );
  assert.match(help, /<Switch\s+checked=\{!r\.off\}\s+label=\{W\.notesOn\}/);
  assert.match(help, /keepNotes\(allAgain\(notes\(\)\)\)/);
  const screens = src("help/screens.ts");
  for (const m of screens.matchAll(/note: \["([a-z]+)", "([^"]+)"\]/g))
    assert.ok(m[1] in NOTES, `${m[1]}: Help shows a note that exists`);
});

test("found again from the header's ?: About this screen on a screen with a note, else straight to Help", () => {
  const h = src("reading/Header.tsx");
  assert.match(h, /\{!gated && <HelpButton on=\{help\} \/>\}/);
  assert.match(
    h,
    /if \(!screen \|\| !note\) \{\n\s+return \(\n\s+<a\s+className=\{cx\("btn btn-ghost btn-md btn-icon hdr-help", on && "is-on"\)\}\s+href="#\/help"/,
    "no note: straight to Help, as before",
  );
  assert.match(
    h,
    /<span>\s*<strong>\{T\.aboutScreen\}<\/strong>\s*<span>\{note\.title\}<\/span>\s*<\/span>/,
  );
  assert.match(
    h,
    /NOTE\.open = screen;\n\s+NOTE\.hidden = null;/,
    "opens the note even after Don't show again",
  );
});
