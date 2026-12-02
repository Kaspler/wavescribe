// One name per kind of radio, the server's (lib/kinds.ts): the page names no kind itself. Its
// label titles rows, cards and lists; its name stands in sentences; its line says what it covers.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { kindLabel, kindName, kindOf, kindWords } from "../src/lib/kinds.ts";

const ROOT = new URL("../src/", import.meta.url).pathname;
const src = (f) => readFileSync(join(ROOT, f), "utf8");
const names = {
  amateur: { label: "Radio amateurs", name: "radio amateurs", words: "Licensed hobbyists." },
  utility: { label: "Aircraft and ship radio", name: "aircraft and ship radio" },
};

test("a kind's label, name and line come from the server; an older server's kind shows as its own", () => {
  assert.equal(kindLabel(names, "amateur"), "Radio amateurs");
  assert.equal(kindName(names, "utility"), "aircraft and ship radio");
  assert.equal(kindWords(names, "amateur"), "Licensed hobbyists.");
  assert.equal(kindWords(names, "utility"), null);
  assert.equal(
    kindLabel(null, "utility", "aircraft and ship radio"),
    "Aircraft and ship radio",
    "the confirmations' name, as a title",
  );
  assert.equal(kindLabel(null, "digital"), "Digital", "else its id");
  assert.equal(kindName(undefined, "private"), "private");
  assert.deepEqual(kindOf(names, "amateur"), {
    label: "Radio amateurs",
    name: "radio amateurs",
    words: "Licensed hobbyists.",
  });
});

// Every source file of the page, radio/ included, but the band names (bands.ts: places on the
// dial, not kinds).
const files = (dir) =>
  readdirSync(join(ROOT, dir)).flatMap((f) => {
    const rel = join(dir, f);
    if (statSync(join(ROOT, rel)).isDirectory())
      return rel.endsWith("node_modules") ? [] : files(rel);
    return /\.(ts|tsx)$/.test(f) && rel !== join("manage", "bands.ts") ? [rel] : [];
  });

test("no kind of radio is named by the page itself, as a title or in a table of its own", () => {
  const LABELS =
    /["'`](Broadcast radio|Radio amateurs|Aircraft and ship radio|Private radio|Digital radio|Broadcast|Amateur|Utility|Private|Digital)["'`]/;
  const TABLE = /\b(broadcast|amateur|utility|private|digital):\s*\{?\s*(name:\s*)?["'`][A-Za-z]/;
  // a look around's groups (radio/look.ts GROUP_WHAT) are places to look, not kinds: two of their
  // ids are two kinds' ids too
  const look = src(join("radio", "look.ts")).split("\n"),
    g0 = look.findIndex((l) => l.startsWith("export const GROUP_WHAT")),
    g1 = look.indexOf("};", g0);
  const groups = (f, n) => f === join("radio", "look.ts") && n > g0 && n <= g1;
  const found = files(".")
    .flatMap((f) =>
      src(f)
        .split("\n")
        .map((line, i) => [f, i + 1, line]),
    )
    .filter(
      ([f, n, line]) =>
        !/^\s*(\/\/|\*|\/\*)/.test(line) &&
        (LABELS.test(line) || (TABLE.test(line) && !groups(f, n))),
    );
  assert.deepEqual(
    found.map(([f, n, l]) => `${f}:${n}: ${l.trim()}`),
    [],
  );
  // and radio/ says none of the kinds' old names in a sentence of its own ("private radio",
  // "air and sea"…): each kind's name there is the server's
  const OLD =
    /\b(private radio|digital radio|amateur radio|utility radio|broadcast radio|air and sea)\b/i;
  const said = files("radio")
    .flatMap((f) =>
      src(f)
        .split("\n")
        .map((line, i) => [f, i + 1, line.replace(/(^|\s)\/\/.*$/, "")]),
    )
    .filter(([, , line]) => !/^\s*(\*|\/\*)/.test(line) && OLD.test(line));
  assert.deepEqual(
    said.map(([f, n, l]) => `${f}:${n}: ${l.trim()}`),
    [],
  );
});

test("What's kept and the station card take the server's label and line", () => {
  const r = src("manage/Radio.tsx");
  assert.match(r, /kindLabel\(confs\?\.kind_names, "broadcast"\)/);
  assert.match(r, /kindLabel\(confs\?\.kind_names, cls, confs\?\.kinds\?\.\[cls\]\?\.name\)/);
  assert.match(r, /kindWords\(confs\?\.kind_names, cls\)/);
  assert.doesNotMatch(r, /CLASSES/);
  assert.match(
    src("shell/card.ts"),
    /\[\s*"Kind of radio",\s+s\.kind === "sdr" &&\s+s\.privacy &&\s+\(kinds\?\.\[s\.privacy\]\?\.label \|\|/,
  );
  assert.match(src("shell/StationCard.tsx"), /detailRows\(merged, S\.kindNames\)/);
  assert.match(src("lib/live.ts"), /S\.kindNames = state\.kind_names \?\? null;/);
});

test("the Radio tab titles a kind by the server's label and names it in a sentence by its name", () => {
  const r = (f) => src(join("radio", f));
  assert.match(r("Panel.tsx"), /<Tag>\{kindLabel\(S\.kindNames, b\.privacy\)\}<\/Tag>/);
  assert.match(
    r("List.tsx"),
    /kindLabel\(S\.kindNames, cls\),\s+h \|\| m \? `\$\{markWord\(cls, v\.policies\)\} on the air`/,
  );
  assert.match(r("List.tsx"), /sub: \[kindLabel\(S\.kindNames, k\.privacy\), mhz != null/);
  // the leads name each kind the table leaves out by the server's name, never the page's own
  assert.match(
    r("LookAround.tsx"),
    /\{lookLead\(\(k\) => kindName\(S\.kindNames, k\), S\.kindRules\)\}/,
  );
  assert.match(
    r("CaughtList.tsx"),
    /\{caughtLead\(\(c\) => kindName\(S\.kindNames, c\), S\.kindRules\)/,
  );
  assert.match(r("look.ts"), /; those on \$\{list\} last until Wavescribe stops/);
  // what may be done with a kind is the server's table (offers.ts), never a set of kinds here
  assert.doesNotMatch(r("words.ts"), /KEEPABLE|new Set\(\[/);
  assert.doesNotMatch(r("words.ts"), /CLASS_WORDS/);
});
