// The models banner names the stations that wait and the speech model each waits for.
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import {
  awaitedModels,
  keepNeeds,
  keepNeedsLine,
  neededModels,
  onAirSpeech,
  optionalOffer,
  speaks,
  totalGb,
} from "../src/lib/models.ts";

const entry = (id, size_gb) => ({
  id,
  capability: "asr",
  installed: false,
  size_gb,
  tier: "default",
  accepted: false,
  in_use: [],
});

test("only the stations without their speech model, by the model they wait for", () => {
  const needs = [
    { what: ["he-IL"], entry: entry("whisper-test", 1.5) },
    { what: ["translation"], entry: entry("translator-test", 5.4) },
  ];
  assert.deepEqual(awaitedModels(["he-IL"], needs), [
    { id: "whisper-test", languages: ["he-IL"], gb: 1.5 },
  ]);
  // Two stations in the same language wait for one model, named once.
  assert.deepEqual(awaitedModels(["he-IL", "he-IL"], needs), [
    { id: "whisper-test", languages: ["he-IL"], gb: 1.5 },
  ]);
});

test("one model for two languages: named once, for both", () => {
  const needs = [{ what: ["am-ET", "ti-ER"], entry: entry("omni-test", 3) }];
  assert.deepEqual(awaitedModels(["ti-ER", "am-ET"], needs), [
    { id: "omni-test", languages: ["ti-ER", "am-ET"], gb: 3 },
  ]);
});

test("a language no missing model is for, or a list not loaded yet: nothing named", () => {
  assert.deepEqual(
    awaitedModels(["fr-FR"], [{ what: ["he-IL"], entry: entry("whisper-test", 1.5) }]),
    [],
  );
  assert.deepEqual(awaitedModels(["fr-FR"], []), []);
});

// What "Download what's missing" fetches follows the person's choices: a translator only once the
// server recommends one (a language was chosen to translate into); until then it is optional.
const model = (id, capability, size_gb, installed = false) => ({
  id,
  name: id,
  capability,
  installed,
  size_gb,
  tier: "default",
  accepted: false,
  in_use: [],
});
const view = (over = {}) => ({
  models: [
    model("vad-x", "vad", 0.0023),
    model("gate-x", "gate", 0.004),
    model("speech-x", "asr", 2.34),
    model("writer-x", "translate", 5.54),
    model("words-x", "translate", 2.75),
  ],
  chains: {
    vad: ["vad-x"],
    gate: ["gate-x"],
    asr: ["speech-x"],
    translate: ["writer-x", "words-x"],
  },
  recommended: { "es-ES": [{ id: "speech-x", why: "" }] },
  optional: {
    translation: [
      { id: "writer-x", why: "" },
      { id: "words-x", why: "" },
    ],
  },
  llm: "writer-x",
  ...over,
});
const translators = [
  { id: "writer-x", why: "" },
  { id: "words-x", why: "" },
];

test("no language to translate into: no translator in what's missing, offered as optional", () => {
  const m = view();
  const needs = neededModels(m);
  assert.deepEqual(
    needs.map((n) => n.entry.id),
    ["vad-x", "gate-x", "speech-x"],
  );
  assert.equal(totalGb(needs).toFixed(2), "2.35");
  assert.deepEqual(optionalOffer(m), {
    entry: m.models[3],
    uses: "For translations, summaries and questions",
  });
});

test("a language chosen: the translator is in what's missing, and nothing is optional", () => {
  const m = view({
    recommended: { "es-ES": [{ id: "speech-x", why: "" }], translation: translators },
    optional: {},
  });
  const needs = neededModels(m);
  assert.deepEqual(
    needs.map((n) => [n.entry.id, n.what]),
    [
      ["vad-x", ["vad"]],
      ["gate-x", ["gate"]],
      ["speech-x", ["es-ES"]],
      ["writer-x", ["translation"]],
    ],
  );
  assert.equal(totalGb(needs).toFixed(2), "7.89");
  assert.equal(optionalOffer(m), null);
});

test("the optional offer: summaries and questions alone once something translates, nothing once the writer is here", () => {
  const words = view();
  words.models[4] = { ...words.models[4], installed: true };
  assert.equal(optionalOffer(words).uses, "For summaries and questions");
  const writer = view();
  writer.models[3] = { ...writer.models[3], installed: true };
  assert.equal(optionalOffer(writer), null);
  // No model that writes fits this machine: the translator that does, for translations only.
  assert.deepEqual(
    optionalOffer(view({ llm: null, optional: { translation: [{ id: "words-x", why: "" }] } })),
    { entry: view().models[4], uses: "For translations" },
  );
  assert.equal(optionalOffer(view({ llm: null, optional: { translation: [] } })), null);
  // A server from before `optional`: nothing more is offered.
  assert.equal(optionalOffer(view({ optional: undefined, llm: undefined })), null);
});

// Keep, before the speech model is here: what keeping would download, and the one line that says so.
// The model views are copies of what the server returns (admin.py, models_view): a clean home, and
// one whose speech models and translators are installed (its detector and music filter live in the
// home's own folder, so they show as missing there; `home()` marks them installed).
const fixture = (name) =>
  JSON.parse(readFileSync(new URL(`./fixtures/${name}.json`, import.meta.url), "utf8"));
const CLEAN = () => fixture("models-clean");
const INSTALLED = () => fixture("models-installed");
const VAD = "silero-vad-v6",
  GATE = "yamnet",
  PARAKEET = "parakeet-tdt-0.6b-v3",
  TURBO = "whisper-large-v3-turbo",
  QWEN = "qwen3.5-9b";
/** The view with these models installed (and, as the server says it, a Whisper here detects). */
const having = (view, ids) => {
  for (const e of view.models)
    if (ids.includes(e.id)) {
      const detects = e.family === "whisper";
      Object.assign(e, { installed: true, left_bytes: 0, detects_languages: detects });
      e.tells_languages = detects;
    }
  return view;
};
const home = () => having(INSTALLED(), [VAD, GATE]);
const ids = (n) => n.missing.map((e) => e.id);
const GB = (line) => line.match(/\d+(\.\d)? GB/g) || [];

test("a model speaks a language as the server decides it: its tag, the tag's first part, or any", () => {
  assert.equal(speaks({ languages: ["pt"] }, "pt-PT"), true);
  assert.equal(speaks({ languages: ["PT-pt"] }, "pt-pt"), true);
  assert.equal(speaks({ languages: ["es"] }, "pt-PT"), false);
  assert.equal(speaks({ languages: ["*"] }, "he-IL"), true);
  assert.equal(speaks({}, "es"), false);
});

test("on a clean home, keeping a station to write down names the speech model it waits for, with its size", () => {
  const n = keepNeeds(CLEAN(), "es-ES", false);
  assert.deepEqual(ids(n), [VAD, GATE, PARAKEET], "the first in the order that speaks it");
  assert.equal(
    keepNeedsLine(n, "Spanish"),
    "Its words appear once the speech model has downloaded: 2.3 GB, started when you add it.",
  );
});

test("a speech model too big for this machine is passed over for the next that speaks the language", () => {
  const small = CLEAN();
  small.models.find((e) => e.id === PARAKEET).fit = { level: "too_big" };
  assert.deepEqual(ids(keepNeeds(small, "es", false)), [VAD, GATE, TURBO]);
});

test("translated too: the translator is named in the same line, the sizes added up", () => {
  const n = keepNeeds(CLEAN(), "es", true);
  assert.deepEqual(ids(n), [VAD, GATE, PARAKEET, QWEN]);
  assert.equal(
    keepNeedsLine(n, "Spanish"),
    "Its words appear once the speech model has downloaded, and their translation once the translator has: 7.9 GB in all, started when you add it.",
  );
  const spoken = having(CLEAN(), [VAD, GATE, PARAKEET]);
  assert.equal(
    keepNeedsLine(keepNeeds(spoken, "es", true), "Spanish"),
    "Its translation appears once the translator has downloaded: 5.5 GB, started when you add it.",
  );
});

test("nothing to say once what it needs is here", () => {
  const n = keepNeeds(home(), "he-IL", true);
  assert.deepEqual(n.missing, [], "Whisper speaks Hebrew, the translator is here");
  assert.equal(keepNeedsLine(n, "Hebrew"), null);
});

test("a home with every model but the detector says only that, with no size worth naming", () => {
  assert.deepEqual(ids(keepNeeds(INSTALLED(), "es", true)), [VAD, GATE]);
  assert.equal(
    keepNeedsLine(keepNeeds(INSTALLED(), "es", true), "Spanish"),
    "Its words appear once the speech detector has downloaded: started when you add it.",
  );
});

test("a language no model here speaks says so", () => {
  assert.equal(
    keepNeedsLine(keepNeeds(CLEAN(), "zu", false), "Zulu"),
    "No speech model here speaks Zulu yet: it plays without text until one is added under Settings → Languages.",
  );
});

// A size is only ever given for what the sentence counts: before the language spoken is given, no
// speech model can be counted, so none is named with a size (the translator keeps its own).
test("language not given, translated: the translator's own size, the speech model's once the language is given", () => {
  const n = keepNeeds(CLEAN(), "", true);
  assert.deepEqual(ids(n), [VAD, GATE, QWEN]);
  const line = keepNeedsLine(n, "its language");
  assert.equal(
    line,
    "Its words appear once the speech model for its language has downloaded, and their translation once the translator (5.5 GB) has: both start when you add it, and the speech model's size shows once you give the language spoken.",
  );
  assert.deepEqual(
    GB(line),
    ["5.5 GB"],
    "the translator's alone, not a total named for the speech model",
  );
});

test("language not given, not translated: the speech model is named, with no size", () => {
  const line = keepNeedsLine(keepNeeds(CLEAN(), "", false), "its language");
  assert.equal(
    line,
    "Its words appear once the speech model for its language has downloaded: it starts when you add it, and its size shows once you give the language spoken.",
  );
  assert.deepEqual(GB(line), []);
});

test("language not given, the home's languages known: with the translator here only the speech model waits; without it, both", () => {
  const translatorHere = keepNeeds(having(CLEAN(), [VAD, GATE, QWEN]), "", true);
  assert.deepEqual(translatorHere.missing, [], "nothing it can count yet");
  assert.equal(
    keepNeedsLine(translatorHere, "its language"),
    "Its words appear once the speech model for its language has downloaded: it starts when you add it, and its size shows once you give the language spoken.",
  );
  assert.deepEqual(
    GB(keepNeedsLine(keepNeeds(having(CLEAN(), [VAD, GATE]), "", true), "its language")),
    ["5.5 GB"],
  );
});

test("language not given but a speech model is here: only what is surely missing is said, with its size", () => {
  const noTranslator = home();
  for (const e of noTranslator.models)
    if (e.capability === "translate")
      Object.assign(e, { installed: false, left_bytes: e.size_gb * 1e9 });
  const n = keepNeeds(noTranslator, "", true);
  assert.equal(n.later, false);
  assert.equal(
    keepNeedsLine(n, "its language"),
    "Its translation appears once the translator has downloaded: 5.5 GB, started when you add it.",
  );
  assert.equal(keepNeedsLine(keepNeeds(home(), "", false), "its language"), null);
});

test("Detect it needs a speech model that tells languages apart: the first in the order, as the server's test finds it", () => {
  const n = keepNeeds(CLEAN(), "auto", false);
  assert.deepEqual(ids(n), [VAD, GATE, TURBO], "Whisper, not the first speech model");
  assert.equal(
    keepNeedsLine(n, "auto"),
    "Its words appear once the speech model has downloaded: 1.5 GB, started when you add it.",
  );
});

test("Detect it with a Whisper here that tells languages apart needs no speech model; one that can't doesn't count", () => {
  assert.deepEqual(ids(keepNeeds(home(), "auto", false)), [], "the server says Whisper detects");
  const englishOnly = home();
  for (const e of englishOnly.models) e.detects_languages = e.tells_languages = false;
  assert.equal(keepNeeds(englishOnly, "auto", false).unspoken, true);
});

test("whether a model not downloaded yet will tell languages apart is the server's word, not its id", () => {
  assert.equal(!!keepNeeds(CLEAN(), "auto", false).unspoken, false, "the server says Whisper will");
  const wont = CLEAN();
  for (const e of wont.models) e.tells_languages = false;
  assert.equal(keepNeeds(wont, "auto", false).unspoken, true, "the same Whisper, said it won't");
});

test("Detect it with no model that tells languages apart in the order says so", () => {
  const parakeetOnly = CLEAN();
  parakeetOnly.chains.asr = [PARAKEET];
  assert.equal(
    keepNeedsLine(keepNeeds(parakeetOnly, "auto", false), "auto"),
    "No speech model here tells languages apart yet: it plays without text until one is added under Settings → Languages.",
  );
});

test("once the language is given, the totals are as before", () => {
  assert.deepEqual(GB(keepNeedsLine(keepNeeds(CLEAN(), "es", true), "Spanish")), ["7.9 GB"]);
  assert.deepEqual(GB(keepNeedsLine(keepNeeds(CLEAN(), "es", false), "Spanish")), ["2.3 GB"]);
});

test("the first start's languages no station speaks get their speech model in Settings, so a skipped download isn't a dead end", () => {
  const e = (id, o = {}) => ({
    id,
    name: id,
    capability: "asr",
    installed: false,
    languages: ["es", "fr"],
    fit: { level: "fits" },
    ...o,
  });
  const m = {
    models: [
      e("big", { fit: { level: "too_big" } }),
      e("para"),
      e("whisper", { languages: ["es", "fr", "sw"] }),
      e("de-only", { languages: ["de"], installed: true }),
    ],
    chains: { asr: ["big", "para", "whisper", "de-only"] },
    recommended: { de: [{ id: "de-only" }] },
  };
  assert.deepEqual(
    onAirSpeech(m, ["es", "de", "sw", "auto", "es", "xx"]).map((a) => [
      a.lang,
      a.entry?.id ?? null,
    ]),
    [
      ["es", "para"],
      ["sw", "whisper"],
      ["xx", null],
    ],
    "the first that fits; a station's language and auto left out; none for a language no model speaks",
  );
  assert.equal(
    onAirSpeech(
      { ...m, models: m.models.map((x) => (x.id === "whisper" ? { ...x, installed: true } : x)) },
      ["es"],
    )[0].entry.id,
    "whisper",
    "one installed is the one it has",
  );
  assert.match(
    readFileSync(new URL("../src/manage/Models.tsx", import.meta.url), "utf8"),
    /onAirSpeech\(m, onAir\)/,
  );
});

test("the model hub is searched through /api/v1; words longer than it takes are said so, not cut or sent", () => {
  const src = readFileSync(new URL("../src/manage/Models.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(src, /maxLength=\{MODEL_SEARCH_MAX\}/);
  assert.match(
    src,
    /const long = modelSearchLong\(q\);\s+if \(long\) throw new Error\(long\);\s+const capability[^\n]*\n\s+const r = await v1\("GET", "\/api\/v1\/catalog\/models"/,
  );
  assert.match(src, /v1\("GET", "\/api\/v1\/catalog\/models", \{ query: \{ q, capability \} \}\)/);
  assert.match(src, /v1\("POST", "\/api\/v1\/catalog\/models", \{/);
});
