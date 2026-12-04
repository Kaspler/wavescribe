// Settings' words as a newcomer reads them: Read calls what a station says a line, so Settings does
// too (the feed's event name `utterance` stays an identifier); Health's lag columns use the
// guide's words; the delivery log comes with the first connection; summaries that can't be made
// say why in the same words as Read.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { elements, inside, page, render, text } from "./render.mjs";
import { hasLog } from "../src/manage/deliveries.ts";
import { cantWhy } from "../src/manage/schedule.ts";
import { offSaid } from "../src/manage/off.ts";
import { MORE_MODELS } from "../src/lib/models.ts";
import { langNameEn } from "../src/lib/lang.ts";
import { T as Read } from "../src/reading/strings.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const doc = (f) => readFileSync(new URL(`../../docs/${f}`, import.meta.url), "utf8");
// Identifiers and comments are not words a person reads.
const words = (t) =>
  t
    .replace(/\/\/.*$/gm, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/"utterance"/g, "")
    .replace(/\/feed\/v1\/utterances/g, "")
    .replace(/\b\w+\.utterances\b/g, "");
const same = (t) => t.replace(/\s+/g, " ").trim();

test("Settings says line where Read does, never utterance", async () => {
  // Every word these screens can say, drawn or not: a lint over their text, until the page's
  // lint rules take it.
  for (const f of [
    "manage/Status.tsx",
    "manage/Outputs.tsx",
    "manage/Models.tsx",
    "manage/home.tsx",
    "manage/SummarySchedule.tsx",
  ])
    assert.doesNotMatch(words(src(f)), /\b[Uu]tterances?\b/, f);
  const { OutputEditor } = await page("manage/Outputs.tsx");
  const html = render(OutputEditor, {
    o: { kind: "webhook", events: ["alert", "utterance"] },
    v: { rules: [], stations: [] },
    onDone: async () => {},
    onCancel() {},
  });
  const events = inside(html, "div", "chips").find((group) => /utterance|line/i.test(text(group)));
  assert.match(text(events), /\bline\b/i, "the chip for every line says line");
  assert.doesNotMatch(text(html), /utterance/i, "the event keeps its name, never shown");
  assert.ok(
    inside(html, "label", "field-label").some((l) => /\blines\b/i.test(text(l))),
    "how often lines are sent says lines",
  );
});

test("Health's lag columns say usual and slow, as the guide does, and a number keeps its unit", async () => {
  const { StationHealth } = await page("manage/Status.tsx");
  const s = {
    pipeline: {
      stations: {
        a: { connected: true, quiet_s: 5 },
        b: { connected: false, error: "it answered 503", retry_in_s: 3 },
      },
      lag: { a: { text_p50: 1.2, text_p95: 3.4, translated_p50: 2, translated_p95: 5, n: 7 } },
    },
  };
  const html = render(StationHealth, { s });
  // The guide's own clause that explains the two numbers.
  const clause = same(doc("GETTING_STARTED.md"))
    .match(/[^.:,]*\(p50\)[^.:]*\(p95\)/)[0]
    .trim();
  assert.ok(same(text(inside(html, "p", "section-desc")[0])).includes(clause), clause);
  const heads = inside(html, "th").map(text);
  assert.equal(heads.filter((h) => /p\d\d/.test(h)).length, 0, "no p50 or p95 for a heading");
  const said = clause.split(/\W+/);
  assert.equal(
    heads.filter((h) => said.includes(h.split(/\W+/).pop())).length,
    4,
    "text and translation, each in the guide's two words",
  );
  // A phone's narrow State cell: a number never parts from its unit, nor quiet from its time.
  const states = inside(html, "tr")
    .slice(1)
    .map((row) => text(inside(row, "td")[1]));
  assert.equal(states.length, 2);
  for (const cell of states) {
    assert.match(cell, /\d\u00a0(s|min|h)\b/, cell);
    assert.doesNotMatch(cell, /\d (s|min|h)\b|quiet /, cell);
  }
});

test("the delivery log comes with the first connection", () => {
  assert.equal(hasLog({ outputs: [], deliveries: [] }), false, "nothing to log before it");
  assert.equal(hasLog({ outputs: [{ id: "o" }], deliveries: [] }), true);
  assert.equal(hasLog({ outputs: [], deliveries: [{ id: 1 }] }), true, "kept after it is removed");
});

test("summaries that can't be made say why as Read does", () => {
  const why = cantWhy({ digest: "No model.", digest_code: "no_llm" });
  assert.ok(Read.summaryNoModel.includes(why), "the model not running, in Read's words");
  assert.equal(
    cantWhy({ digest: "This run keeps nothing.", digest_code: "no_store" }),
    "This run keeps nothing.",
    "any other reason in the server's",
  );
  assert.equal(cantWhy({ digest: null, digest_code: null }), null);
});

test("Languages names the way to more models by its own label, wherever it sends a person there", async () => {
  const { Recommended } = await page("manage/Models.tsx");
  const m = { models: [], chains: {}, recommended: { sw: [] }, downloads: {} };
  const notes = inside(
    render(Recommended, { m, reload: async () => {}, onAir: ["fi"] }),
    "p",
    "m-trouble",
  ).map(text);
  assert.equal(notes.length, 2, "a language nothing installed speaks, and one no model here does");
  assert.ok(notes[0].includes(langNameEn("sw")) && notes[1].includes(langNameEn("fi")));
  for (const n of notes) assert.ok(n.includes(MORE_MODELS), n);
});

test("Translate into says what it means for the person, and where the choice came from after it", async (t) => {
  const { H, HomeLanguage } = await page("manage/home.tsx");
  const was = { home: H.home, loaded: H.loaded };
  t.after(() => Object.assign(H, was));
  const home = (o) => ({
    state: "set",
    translate_to: ["fi"],
    source: "page",
    following: null,
    ...o,
  });
  const draw = (h) => {
    Object.assign(H, { home: h, loaded: true });
    return render(HomeLanguage);
  };
  const line = (html) => text(inside(html, "p", "m-line")[0]);
  const one = line(draw(home()));
  const two = line(draw(home({ translate_to: ["fi", "sw"] })));
  assert.ok(one.includes(langNameEn("fi")) && two.includes(langNameEn("fi")));
  assert.ok(!two.includes(langNameEn("sw")), "the first of them, the others not listed");
  assert.notEqual(one, two, "with more than one, it says this is the first");
  assert.doesNotMatch(one + two, /\[defaults\]|stations\.toml/, "no file up top");
  const hints = (h) => inside(draw(h), "p", "m-hint");
  const plain = hints(home());
  const fromFile = draw(home({ source: "file" }));
  const extra = inside(fromFile, "p", "m-hint").filter((h) => !plain.includes(h));
  assert.equal(extra.length, 1, "set in the stations file says so");
  assert.ok(
    fromFile.indexOf('class="m-home"') < fromFile.indexOf(extra[0]),
    "after the choice it is about",
  );
  assert.deepEqual(
    hints(home({ source: "file", state: "unset" })),
    hints(home({ state: "unset" })),
  );
  // The arithmetic stays in the guide.
  assert.match(doc("MODELS.md"), /unified memory minus 6 GB for macOS and other apps/);
});

test("what is off for this run says how to have it on, in the server's words", async () => {
  assert.equal(
    offSaid(
      "Alerts are off for this run (…): start Wavescribe again without --no-alerts to have them.",
    ),
    "Alerts are off for this run (…): start Wavescribe again without --no-alerts to have them.",
  );
  for (const none of [null, undefined, "", "  ", 0, {}]) assert.equal(offSaid(none), null);
  const { Retention } = await page("manage/Status.tsx");
  const kept = (s) => inside(render(Retention, { s }), "p", "m-line").map(text);
  assert.deepEqual(kept({ store: null, store_off: "Off, in the server's words." }), [
    "Off, in the server's words.",
  ]);
  const own = kept({ store: null });
  assert.ok(own.length === 1 && own[0].trim(), "an older server's run: the page's own line");
  const store = (audio_off) => ({
    store: {
      retention: { audio_days: null, audio_off },
      utterances: 3,
      oldest: 1764417600,
      db_bytes: 1e6,
      audio_bytes: 0,
      audio_files: 0,
    },
  });
  const hint = (s) => inside(render(Retention, { s }), "p", "field-hint").map(text);
  assert.ok(
    hint(store("Audio off, in the server's words.")).includes("Audio off, in the server's words."),
  );
  assert.ok(!hint(store(null)).includes("Audio off, in the server's words."));
});
