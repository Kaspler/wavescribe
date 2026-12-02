// Earlier's alerts say their severity in a word, as Read's alerts do.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("Earlier's alert rows carry the severity word Read shows, not only a mark", () => {
  const earlier = read("shell/Earlier.tsx");
  const alerts = read("reading/Alerts.tsx");
  const chip =
    /sev-\$\{a\.severity\}`\)?\}>\s*<i aria-hidden="true" \/>\s*\{SEV_WORD\[a\.severity\]\}\s*<\/span>/;
  assert.match(alerts, chip, "Read's chip");
  assert.match(earlier, chip, "the same chip in Earlier's list");
  assert.doesNotMatch(earlier, /className="sr-only">, \{SEV_WORD/, "said once, visibly");
});
