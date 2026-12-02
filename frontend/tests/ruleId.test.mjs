// A new rule's id comes from its first words, so the form can open on what to listen for.
import assert from "node:assert/strict";
import { test } from "node:test";
import { ruleId } from "../src/manage/ruleId.ts";

test("first words, lowercased, accents gone, joined by dashes", () => {
  assert.equal(ruleId("Corte de água, apagão", "keyword", []), "corte-de-agua-apagao");
  assert.equal(
    ruleId("Évacuation immédiate du quartier nord", "keyword", []),
    "evacuation-immediate-du-quartier",
  );
});

test("long words stop before 32 characters", () => {
  assert.equal(ruleId("Donaudampfschifffahrtsgesellschaft kapitän", "keyword", []), "words");
  assert.equal(
    ruleId("road closed because of flooding near the bridge", "keyword", []),
    "road-closed-because-of",
  );
});

test("a script without Latin letters, or nothing typed yet, falls back to the kind", () => {
  assert.equal(ruleId("повінь", "keyword", []), "words");
  assert.equal(ruleId("", "llm", []), "described");
  assert.equal(ruleId("", "silence", []), "silence");
});

test("never the id of a rule already there", () => {
  assert.equal(ruleId("storm", "keyword", ["storm"]), "storm-2");
  assert.equal(ruleId("storm", "keyword", ["storm", "storm-2"]), "storm-3");
});

test("always a valid id", () => {
  for (const t of ["Água!", "  -- 42 --", "a_b c", "ÆØÅ"])
    assert.match(ruleId(t, "keyword", []), /^[a-z0-9][a-z0-9_-]{0,40}$/);
});
