// A model that isn't whole on disk any more (the server's `damaged`, a fragment naming the file):
// not installed, said in the server's words with the way out, its own Download as "Download
// again", Remove still offered; never the part-downloaded lines, since its files are fetched again.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { damagedText } from "../src/lib/models.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const entry = (o = {}) => ({
  id: "org/model-x",
  name: "Model X",
  capability: "asr",
  installed: false,
  size_gb: 1,
  tier: "default",
  accepted: true,
  in_use: [],
  ...o,
});

test("the server's reason inside one sentence with the way out, only while it isn't installed", () => {
  assert.equal(
    damagedText(entry({ damaged: "model.safetensors is cut short" })),
    "Model X isn't whole on this Mac (model.safetensors is cut short): download it again.",
  );
  assert.equal(
    damagedText(entry({ damaged: "tokenizer.json is missing", name: undefined })),
    "org/model-x isn't whole on this Mac (tokenizer.json is missing): download it again.",
  );
  assert.equal(damagedText(entry({ damaged: null })), null);
  assert.equal(damagedText(entry()), null, "an older server says nothing");
  assert.equal(damagedText(entry({ damaged: "config.json is missing", installed: true })), null);
});

test("the row: a tag, the sentence, Download again, Remove, and no part-downloaded lines", () => {
  const m = src("manage/Models.tsx");
  assert.match(m, /const damaged = downloading \? null : damagedText\(e\);/);
  assert.match(m, /const kept = downloading \|\| damaged \? null : keptText\(e\);/);
  assert.match(m, /const cut = downloading \|\| damaged \? null : cutText\(e\);/);
  assert.match(m, /damaged \?\s+\(?\s*<Tag tone="warn">not whole<\/Tag>/);
  assert.match(m, /\{damaged\s+\? "Download again"\s+: kept\s+\? againText\(e\)/);
  assert.match(m, /\{\(e\.installed \|\| kept \|\| damaged\) && e\.removable && \(/);
  assert.match(m, /\{damaged && <p className="m-trouble">\{damaged\}<\/p>\}/);
});
