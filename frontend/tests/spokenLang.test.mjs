// What a new station's request says of the language spoken there.
import assert from "node:assert/strict";
import { test } from "node:test";
import { spokenFields } from "../src/manage/spokenLang.ts";

test("a request names one language, or asks to detect it among the few given", () => {
  assert.deepEqual(spokenFields("pt-PT"), { language: "pt-PT" });
  assert.deepEqual(
    spokenFields("auto"),
    { language: "auto" },
    "any language the model tells apart",
  );
  assert.deepEqual(spokenFields("auto", []), { language: "auto" });
  assert.deepEqual(spokenFields("auto", ["es", "en"]), {
    language: "auto",
    languages: ["es", "en"],
  });
  assert.deepEqual(
    spokenFields("es", ["es", "en"]),
    { language: "es" },
    "a list beside one language would be refused",
  );
  assert.deepEqual(spokenFields(" de "), { language: "de" });
});
