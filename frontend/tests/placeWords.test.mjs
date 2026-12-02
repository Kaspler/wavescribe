// The page names only places it has: Read, Radio (My setup, Look around, Caught), Internet and
// Settings' pages. A sentence that sends someone to a place that is gone (Find, Listen, Settings →
// Stations or Receivers, the display settings for the reading language) is caught here; comments
// may still tell a file's history.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { test } from "node:test";

const SRC = new URL("../src/", import.meta.url);
const files = (dir) =>
  readdirSync(dir).flatMap((f) => {
    const u = new URL(f, dir);
    return statSync(u).isDirectory() ? files(new URL(`${f}/`, dir)) : /\.tsx?$/.test(f) ? [u] : [];
  });
// Code without its comments: block comments, and lines or line ends that are comments.
const code = (t) =>
  t
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/[;,)}\]]\s*\/\/ .*$/gm, "");
const GONE =
  /Find →|Listen →|Find stations|Settings → (Stations|Receivers|Models)\b|under Stations\b|display settings|Tune by hand|Listen tab/;

test("no sentence on the page sends anyone to a place that is gone", () => {
  const hits = files(SRC).flatMap((u) =>
    code(readFileSync(u, "utf8"))
      .split("\n")
      .filter((l) => GONE.test(l))
      .map((l) => `${u.pathname.split("/src/")[1]}: ${l.trim().slice(0, 120)}`),
  );
  assert.deepEqual(hits, []);
});

test("Languages sends a station's own model to its card, and the reading language to Aa in Read", () => {
  assert.match(
    readFileSync(new URL("manage/Models.tsx", SRC), "utf8"),
    /A station can also name its own: on its card, ⋯ beside its name, then Edit\./,
  );
  assert.match(
    readFileSync(new URL("manage/home.tsx", SRC), "utf8"),
    /Readers choose their own language in Read, under Aa \(text\s+size and languages\)\. Alerts always use the source-language text\./,
  );
});
