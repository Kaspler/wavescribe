// Settings' words as a newcomer reads them: Read calls what a station says a line, so Settings does
// too (the feed's event name `utterance` stays an identifier); Health's lag columns use the
// guide's words; the delivery log comes with the first connection; summaries that can't be made
// say why in the same words as Read.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
// Identifiers and comments are not words a person reads.
const words = (t) =>
  t
    .replace(/\/\/.*$/gm, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/"utterance"/g, "")
    .replace(/\/feed\/v1\/utterances/g, "")
    .replace(/\b\w+\.utterances\b/g, "");

test("Settings says line where Read does, never utterance", () => {
  for (const f of [
    "manage/Status.tsx",
    "manage/Outputs.tsx",
    "manage/Models.tsx",
    "manage/home.tsx",
    "manage/SummarySchedule.tsx",
  ])
    assert.doesNotMatch(words(src(f)), /\b[Uu]tterances?\b/, f);
  const out = src("manage/Outputs.tsx");
  assert.match(
    out,
    /\["utterance", "Every line"\]/,
    "the event keeps its name; the chip says line",
  );
  assert.match(out, /label="Send lines every \(s\)"/);
});

test("Health's lag columns say usual and slow, as the guide does", () => {
  const s = src("manage/Status.tsx");
  assert.match(s, /\{ label: "Text, usual", num: true \},\s+\{ label: "slow", num: true \}/);
  assert.match(
    s,
    /\{ label: "Translated, usual", num: true \},\s+\{ label: "slow", num: true \},\s+\{ label: "Lines", num: true \}/,
  );
  assert.match(s, /the usual time \(p50\) and the slow one \(p95\)/);
  assert.doesNotMatch(s, /label: "(Text |Translated )?p(50|95)"/);
  const guide = readFileSync(new URL("../../docs/GETTING_STARTED.md", import.meta.url), "utf8");
  assert.match(guide, /the usual time \(p50\)\s+and the slow one \(p95\)/);
});

test("the delivery log comes with the first connection", () => {
  assert.match(
    src("manage/Outputs.tsx"),
    /\{\(v\.outputs\.length > 0 \|\| v\.deliveries\.length > 0\) &&\s+\(?\s*<Section\s+id="out-log"\s+title="Delivery log"/,
  );
});

test("summaries that can't be made say why as Read does", () => {
  const s = src("manage/SummarySchedule.tsx");
  assert.match(
    s,
    /Summaries can't be made now:(?:\s+|\s*\{" "\}\s*)\{v\.digest_code === "no_llm" \? "the model that writes them isn't running" : v\.digest\}/,
  );
  assert.match(
    src("reading/strings.ts"),
    /summaryNoModel: "Summaries aren't available yet: the model that writes them isn't running\."/,
  );
});

test("Languages says each thing once and names the way to more models", () => {
  const h = src("manage/home.tsx");
  assert.match(
    h,
    /description="Your languages: every station is translated into them, unless you gave one its own\."/,
  );
  const m = src("manage/Models.tsx");
  assert.equal(
    (m.match(/: Find more models, below, looks\s+for one online\.\s*<\/p>/g) || []).length,
    2,
  );
  assert.match(m, /<Advanced id="models-more" label="Find more models">/);
  assert.doesNotMatch(m, /search online below/);
});

test("Languages' first lines say what it means for the person: no file or arithmetic up top", () => {
  const h = src("manage/home.tsx");
  assert.match(
    h,
    /are written in \$\{main\}\$\{h\.translate_to\.length > 1 \? ", the first of your languages" : ""\}\./,
  );
  assert.doesNotMatch(h, /under \[defaults\]/);
  assert.match(
    h,
    /\{home\.source === "file" && home\.state !== "unset" &&\s+\(?\s*<p className="m-hint">Set in the stations file; choosing here replaces it\.<\/p>\s*\)?\s*\}/,
  );
  assert.ok(
    h.indexOf("<HomeChoiceEdit value={c}") <
      h.indexOf("Set in the stations file; choosing here replaces it."),
    "after the chips",
  );
  const m = src("manage/Models.tsx");
  assert.match(
    m,
    /description=\{`Models can use about \$\{mc\.budget_gb\} GB of this Mac's memory\. “Fits, but tight” means/,
  );
  assert.doesNotMatch(m, /memory minus 6 GB/);
  // The arithmetic stays in the guide.
  assert.match(
    readFileSync(new URL("../../docs/MODELS.md", import.meta.url), "utf8"),
    /unified memory minus 6 GB for macOS and other apps/,
  );
});

test("what is off for this run says how to have it on, in the server's words", async () => {
  const { offSaid } = await import("../src/manage/off.ts");
  assert.equal(
    offSaid(
      "Alerts are off for this run (…): start Wavescribe again without --no-alerts to have them.",
    ),
    "Alerts are off for this run (…): start Wavescribe again without --no-alerts to have them.",
  );
  for (const none of [null, undefined, "", "  ", 0, {}]) assert.equal(offSaid(none), null);
  const s = src("manage/Status.tsx");
  assert.match(s, /\{offSaid\(s\.store_off\) \?\?\s+"This run keeps nothing/);
  assert.match(
    s,
    /hint=\{\s*recOff\s+\?\s+\(?\s*offSaid\(r\.audio_off\) \?\?\s+"Recording is off:/,
  );
  assert.match(
    src("manage/AlertRules.tsx"),
    /\{offSaid\(v\.alerts_off\) \?\?\s+"This run was started with --no-alerts\./,
  );
});

test("Health's State cell keeps a number with its unit, and the quiet phrase whole, on a phone", () => {
  const s = readFileSync(new URL("../src/manage/Status.tsx", import.meta.url), "utf8");
  assert.match(
    s,
    /const together = \(s: string\) => s\.replace\(\/\(\\d\) \(s\|min\|h\)\\b\/g, "\$1\\u00a0\$2"\);/,
  );
  assert.match(s, /return \["on", `quiet\\u00a0\$\{together\(ago\(st\.quiet_s \|\| 0\)\)\}`\];/);
  assert.match(s, /together\(`next try in \$\{Math\.ceil\(st\.retry_in_s\)\} s`\)/);
});
