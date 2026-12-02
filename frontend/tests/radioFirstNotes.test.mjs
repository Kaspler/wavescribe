// Radio's first-visit notes (the designer's pattern, section 2): The radio around you at the top
// of the panel beside the scale, giving way once something is selected; Tuning by hand there a
// visit after it; Caught's and Events' at the top of Caught; Look around's and the plan's under
// their headings; none by itself where no receiver is yet, but there when asked for. Each placed
// screen is named in lib/firstVisit.ts, so the header's ? and Help offer only notes that show.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { NOTES } from "../src/help/notes.ts";
import { PLACED_IN_RADIO } from "../src/lib/firstVisit.ts";
import { noteOf } from "../src/radio/aboutNote.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
// the set as this module gives it, before another test file's own use of it
const PLACED = [...PLACED_IN_RADIO];

test("every note Radio places is named as placed, and each is a note", () => {
  assert.deepEqual(PLACED.sort(), ["caught", "events", "look", "plan", "radio", "tuning"]);
  for (const s of PLACED) assert.ok(NOTES[s], s);
  assert.equal(
    NOTES.tuning.after,
    "radio",
    "Tuning by hand waits for The radio around you, never beside it",
  );
});

test("which note a Radio address is about: The radio around you, Caught's or Events'; none at a frequency link", () => {
  assert.equal(noteOf("#/radio"), "radio");
  assert.equal(noteOf("#/radio/caught"), "caught");
  assert.equal(noteOf("#/radio/events"), "events");
  assert.equal(
    noteOf("#/radio/at/101.7"),
    null,
    "a frequency link is already about that frequency",
  );
  assert.equal(noteOf("#/radio/look"), null, "Look around's page shows its own");
  assert.equal(noteOf("#/radio/plan"), null, "the plan's page shows its own");
  assert.equal(noteOf("#/radio/setup"), null, "My setup shows its own");
});

test("beside the scale: the panel's top holds the address's note; The radio around you and Tuning by hand only when asked for", () => {
  const panel = src("radio/Panel.tsx");
  assert.match(
    panel,
    /<div\s+className="rd-pane"\s+id="rd-pane"[^>]*>\n\s+<RadioNote about=\{p\.about \?\? null\} busy=\{!!p\.sel\} \/>/,
    "the top of the panel, before what is selected",
  );
  assert.match(
    src("radio/Screen.tsx"),
    /<Panel\s+tabs=\{tabs\}\s+caught=\{caught\}\s+about=\{noteOf\(hash\)\}/,
  );
  const fn = src("radio/FirstNotes.tsx");
  assert.match(
    fn,
    /\{NOTE\.open === "radio" && <FirstVisit screen="radio" \/>\}/,
    "never by itself: the panel stays labels and states",
  );
  assert.match(fn, /\{tuning && NOTE\.open === "tuning" && <FirstVisit screen="tuning" \/>\}/);
  assert.match(
    fn,
    /if \(about !== "radio"\) return about \? <FirstVisit key=\{about\} screen=\{about\} \/> : null;/,
  );
});

test("in the narrow list: The radio around you under the heading, giving way once a frequency is shown; Caught's and Events' in Caught; no Tuning by hand without a scale", () => {
  const list = src("radio/List.tsx");
  assert.match(list, /const about = noteOf\(hash\);/);
  assert.match(
    list,
    /<\/Head>\n\s+\)\}\n\s+\{v && !none &&\s+\(?\s*<RadioNote about=\{about === "radio" \? about : null\} busy=\{at != null\} tuning=\{false\} \/>\s*\)?\s*\}/,
  );
  assert.match(
    list,
    /<Section title="Caught" count=\{caught\.spots\?\.length \|\| undefined\} id="rd-sv-caught">\n\s+<RadioNote about=\{about === "radio" \? null : about\} busy=\{false\} \/>\n\s+<CaughtList/,
  );
});

test("Look around's and the plan's notes under their headings, in every state of the sheet", () => {
  assert.match(
    src("radio/LookAround.tsx"),
    /Where shall I look\?\s*<\/h1>\n\s+<FirstVisit screen="look" \/>\n\s+<p className="rd-la-lead">/,
  );
  const plan = src("radio/PlanSheet.tsx");
  assert.match(
    plan,
    /const title =\s+\(?\s*<>\s*<h1 className="rd-la-h" tabIndex=\{-1\} ref=\{head\}>\s*Stations you can add from here\s*<\/h1>\s*<FirstVisit screen="plan" \/>\s*<\/>\s*\)?\s*;/,
  );
  assert.equal(
    (plan.match(/\{back\}\n\s+\{title\}/g) ?? []).length,
    4,
    "the loading, done, nothing-found and plan states",
  );
});

test("with no receiver yet, The radio around you only when asked for: the card already says what a receiver is", () => {
  assert.match(
    src("radio/NoReceiver.tsx"),
    /<div className="rd-none">\n\s+\{asked\}\n/,
    "at the top of the card",
  );
  for (const f of ["radio/Screen.tsx", "radio/List.tsx"])
    assert.match(
      src(f),
      /<NoneState\s+kind=\{none\}[\s\S]*?inApp=\{!!v\.tools\?\.mac_app\}\s+asked=\{<AskedNote screen="radio" \/>\}/,
      f,
    );
  assert.match(
    src("radio/FirstNotes.tsx"),
    /return NOTE\.open === screen \? <FirstVisit screen=\{screen\} \/> : null;/,
  );
});

test("Choosing an antenna: My setup, above Your antennas, only while a receiver has no antenna chosen", () => {
  assert.match(
    src("radio/setup/MySetup.tsx"),
    /\{setup\.receivers\.some\(\(r\) => !r\.antenna\) && <FirstVisit screen="antenna" \/>\}\n\s+<YourAntennas\s+/,
  );
  assert.equal(NOTES.antenna.after, "setup", "one note at a time with My setup's");
});
