// Making something one of your stations is "add"; "keep" is storing alone (one word per meaning,
// for a newcomer). No screen of the page says "Keep as a station", a bare Keep or Kept label,
// "kept station(s)", "When kept" or a plan "follow" for adding. Comments aside; identifiers stay.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const ROOT = new URL("../src/", import.meta.url).pathname;
const walk = (dir) =>
  readdirSync(join(ROOT, dir)).flatMap((f) => {
    const rel = join(dir, f);
    return statSync(join(ROOT, rel)).isDirectory() ? walk(rel) : /\.(ts|tsx)$/.test(f) ? [rel] : [];
  });
const FILES = walk(".");
const OLD = [
  /\b(Keep|Kept|keep|kept|keeping)\b( it)? as a station/, // the button, the dialog's name, the moment
  />\s*(Keep|Kept|kept)\s*</, // a bare Keep or Kept as a button or a tag
  /label="(Keep|Kept)"/,
  /["'`]Kept( ·|: written)/, // Kept as a lasting tag (an antenna saved, "Kept: rabbit ears…", is storing)
  /`Kept \$\{/, // "Kept Valley FM: …"
  /\bkept stations?\b/i,
  /\bKept channels\b/,
  /until you keep it/,
  /\b(When|If) kept\b/, // the dialog's answer back: "Once added: …"
  /\band keep it\b|\bthis to keep it\b|\bwhen you keep it\b/, // "Move it and keep it", "Tick this to keep it", "starts when you keep it"
  /\b(keep|Keep) the ones you want\b/,
  /\bkeep(ing)? a station\b/,
  /\bpress Keep\b/,
  /\bfollow from here\b|\bcan follow\b|\bfollow these\b/,
];

test("no Keep or Kept as a station, no kept station, no follow for adding, anywhere on the page", () => {
  const found = FILES.flatMap((f) => {
    const s = readFileSync(join(ROOT, f), "utf8").replace(/\/\*[\s\S]*?\*\//g, (c) =>
      c.replace(/[^\n]/g, " "),
    );
    return s
      .split("\n")
      .map((line, i) => [
        f,
        i + 1,
        line.replace(/(^|\s)\/\/.*$/, "").replace(/\{\/\*.*?\*\/\}/g, ""),
      ]);
  }).filter(([, , line]) => OLD.some((re) => re.test(line)));
  assert.deepEqual(
    found.map(([f, n, l]) => `${f}:${n}: ${l.trim()}`),
    [],
  );
});

// The page's twin of the server's "keep … as a station" check (tests/radio/test_add_not_keep.py),
// on the page's whole sources, comments included: a comment says what the screen says, so it adds
// a station too. Not across an "add": "nothing is kept until you add it as a station" is storing.
const KEEP_AS_STATION =
  /\b(keep|keeps|keeping|kept)\b(?:(?!\badd\b)[^.:;]){0,30}\bas (a |your )?stations?\b/i;

test("nothing in the page's sources, comments included, says keep … as a station", () => {
  const found = FILES.flatMap((f) =>
    readFileSync(join(ROOT, f), "utf8")
      .split("\n")
      .map((line, i) => [f, i + 1, line]),
  ).filter(([, , line]) => KEEP_AS_STATION.test(line));
  assert.deepEqual(
    found.map(([f, n, l]) => `${f}:${n}: ${l.trim()}`),
    [],
  );
});

test("the new words are where the old ones were", () => {
  const src = (f) => readFileSync(join(ROOT, f), "utf8");
  assert.match(src("radio/Panel.tsx"), />\s*Add as a station…\s*<\/Button>/);
  assert.match(src("radio/Panel.tsx"), /Your stations <span className="num rd-cnt">/);
  assert.match(src("radio/Panel.tsx"), /`Your station · \$\{st!\.words\}`/);
  assert.match(src("radio/List.tsx"), /<Section title="Your channels"/);
  assert.match(src("radio/CaughtList.tsx"), /<Tag tone="good">your station<\/Tag>/);
  assert.match(src("radio/PlanSheet.tsx"), />\s*Stations you can add from here\s*<\/h1>/);
  assert.match(src("radio/PlanSheet.tsx"), />\s*You can add these now\s*<\/h2>/);
  assert.match(src("radio/PlanSheet.tsx"), /Asking Wavescribe what your receivers can reach…/);
  assert.match(src("radio/LookAround.tsx"), />\s*Stations you can add from here\s*<\/a>/);
  assert.match(
    src("components/NowPlaying.tsx"),
    /<span className="np-long">Add as a station…<\/span>\s*<span className="np-short">Add…<\/span>/,
  );
  assert.match(
    src("components/playingBar.ts"),
    /"Your station: written whenever a receiver covers it\."/,
  );
  assert.match(src("shell/KeepDialog.tsx"), /className="keep-title">\s*Add as a station\s*<\/h2>/);
  assert.match(src("shell/KeepDialog.tsx"), /aria-label="Close without adding it"/);
  assert.match(src("shell/KeepDialog.tsx"), />\s*Add it anyway\s*<\/Button>/);
  assert.match(src("shell/KeepDialog.tsx"), /\n\s+Add as a station\n\s+<\/ActButton>/);
  assert.match(src("shell/InternetPage.tsx"), /\n\s+Add as a station…\n\s+<\/Button>/);
  assert.match(
    src("shell/InternetPage.tsx"),
    />Your station\{kept\.disabled \? ", off" : ""\}<\/Tag>/,
  );
  assert.match(src("shell/InternetPage.tsx"), /<span>Your internet stations:<\/span>/);
  assert.match(src("shell/card.ts"), /"Your station · written down, in Read"/);
  assert.match(src("reading/strings.ts"), /caughtWhat: "Open radio, not one of your stations"/);
  assert.match(src("shell/keepWords.ts"), /`Once added: \$\{words\}, not translated\.`/);
  assert.match(src("shell/keepWords.ts"), /export const ADDED_NOW = "Added\. Text starts now\.";/);
  assert.match(
    src("shell/keepWords.ts"),
    /export const ADDED_WAITS = "Added\. It's written whenever a receiver is there\.";/,
  );
});
