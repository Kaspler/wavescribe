// Choosing a language by its name in English, in the language itself, or its tag.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  LANGS,
  canonicalTag,
  findLangs,
  originalBeside,
  pick,
  resolveLang,
  shownLang,
} from "../src/lib/lang.ts";

test("a name in English, in the language itself, or a tag finds it", () => {
  assert.equal(findLangs("ukr", LANGS)[0], "uk");
  assert.equal(findLangs("українська", LANGS)[0], "uk");
  assert.equal(findLangs("uk", LANGS)[0], "uk");
  assert.equal(findLangs("deutsch", LANGS)[0], "de");
  assert.equal(findLangs("francais", LANGS)[0], "fr", "accents are optional");
  assert.ok(findLangs("portug", LANGS).includes("pt-PT"));
});

test("a name that only has the words inside it is found after the ones that start with them", () => {
  const hits = findLangs("brazil", LANGS);
  assert.equal(hits[0], "pt-BR");
});

test("nothing typed lists the first languages; nonsense finds none", () => {
  assert.deepEqual(findLangs("", ["sw", "ko", "sw"], 5), ["sw", "ko"]);
  assert.deepEqual(findLangs("qqqq", LANGS), []);
});

test("typed text resolves to one tag, or to none", () => {
  assert.equal(resolveLang("Swahili", LANGS), "sw");
  assert.equal(resolveLang("한국어", LANGS), "ko");
  assert.equal(resolveLang("pt_br", LANGS), "pt-BR");
  assert.equal(resolveLang("es-MX", LANGS), "es-MX", "a valid tag needn't be in the list");
  assert.equal(resolveLang("Portuguese", LANGS), "pt", "the plainest tag of that name");
  assert.equal(resolveLang("Klingonese", LANGS), null);
  assert.equal(resolveLang("", LANGS), null);
});

test("tags are written as BCP-47 writes them", () => {
  assert.equal(canonicalTag("EN_gb"), "en-GB");
  assert.equal(canonicalTag("not a tag"), null);
});

test("a line is shown in the reader's language: translated, or as heard when it was said in it", () => {
  const line = (language, translations = {}) => ({
    language,
    text: `in ${language}`,
    translations,
    pending: [],
  });
  const auto = { language: "auto", translate_to: ["en"] };
  assert.deepEqual(pick(line("es", { en: "in English" }), auto, "en"), ["in English", "en", ""]);
  assert.deepEqual(
    pick(line("en"), auto, "en"),
    ["in en", "en", ""],
    "heard in English: nothing to translate",
  );
  assert.deepEqual(pick(line("pt"), auto, "en"), ["in pt", "pt", "untranslated"]);
  const spanish = { language: "es-ES", translate_to: ["en"] };
  assert.deepEqual(
    pick(line("es-ES"), spanish, "es-ES"),
    ["in es-ES", "es-ES", ""],
    "in its own language",
  );
  assert.deepEqual(pick(line("es-ES"), spanish, "en"), ["in es-ES", "es-ES", "untranslated"]);
});

test("each reader picks the language to read in, with or without the original beside it", () => {
  const st = { language: "es", translate_to: ["de", "fr"] };
  // reading in German: with the original asked for, every line's original is beside it
  const de = shownLang(st, "de");
  assert.equal(de, "de");
  assert.equal(originalBeside(true, de, st.language, null), "all");
  // without it, none; a line clicked shows its own original only
  assert.equal(originalBeside(false, de, st.language, null), null);
  assert.equal(originalBeside(false, de, st.language, "line-3"), "one");
  // another reader, in French, makes their own choice
  assert.equal(originalBeside(true, shownLang(st, "fr"), st.language, null), "all");
  // reading as heard: there is nothing beside the original, whatever is asked
  const heard = shownLang(st, "es");
  assert.equal(heard, "es");
  assert.equal(originalBeside(true, heard, st.language, null), null);
  assert.equal(originalBeside(false, heard, st.language, "line-3"), null);
  // a reader with no language of their own reads it as heard
  assert.equal(originalBeside(true, shownLang(st, null), st.language, null), null);
});
