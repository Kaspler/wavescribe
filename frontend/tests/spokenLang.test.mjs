// What a new station's request says of the language spoken there.
import assert from "node:assert/strict";
import { test } from "node:test";
import { autoNoteAt, DETECT, detectHint, spokenFields } from "../src/manage/spokenLang.ts";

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

test("Detect it: what detecting takes, then the band's auto_note", () => {
  const auto =
    "With the language left to be detected, noise can come out as words that weren't said.";
  const shown = detectHint(auto);
  assert.ok(shown.includes(DETECT) && shown.includes(auto), shown);
  assert.ok(shown.indexOf(DETECT) < shown.indexOf(auto));
  assert.equal(detectHint(null), DETECT);
  assert.equal(detectHint(undefined), DETECT);
  assert.equal(detectHint("  "), DETECT);
  // a kept station's note: its band's, at its first frequency, from the server's bands
  const band = (id, start_mhz, stop_mhz, auto_note = null) => ({
    id,
    start_mhz,
    stop_mhz,
    mode: "am",
    privacy: "broadcast",
    tunable: true,
    auto_note,
  });
  const bands = [band("sw-49m", 5.9, 6.2, auto), band("fm", 87.5, 108)];
  assert.equal(autoNoteAt(bands, { mhz: [6.123] }), auto);
  assert.equal(autoNoteAt(bands, { fm_mhz: [98.3] }), null);
  assert.equal(autoNoteAt(bands, {}), null, "a stream has no band");
  assert.equal(autoNoteAt(null, { mhz: [6.123] }), null, "bands not here yet");
  assert.equal(autoNoteAt(bands, { mhz: [7.3] }), null, "off every band");
});
