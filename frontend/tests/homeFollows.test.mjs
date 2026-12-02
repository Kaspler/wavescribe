// A station follows the home's languages unless the person chose others for it: what each add
// form and the station editor send, in each of the home's states.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  alertField,
  editFields,
  editFollows,
  followSentence,
  homeFrom,
  keepFields,
  newStationFields,
  sameAsHome,
  shownMode,
} from "../src/lib/homeLanguage.ts";

const unset = homeFrom(200, { state: "unset", translate_to: [] });
const none = homeFrom(200, { state: "none", translate_to: [] });
const set = homeFrom(200, { state: "set", translate_to: ["fr", "de"] });
const C = (langs, n = false) => ({ langs, none: n });

test("the same as the home: its languages in order, None as transcribing, listening always", () => {
  assert.equal(sameAsHome(set, "translate", ["fr", "de"]), true);
  assert.equal(
    sameAsHome(set, "translate", ["de", "fr"]),
    false,
    "another main language is its own",
  );
  assert.equal(sameAsHome(set, "translate", ["fr"]), false);
  assert.equal(sameAsHome(set, "transcribe", []), false, "not translated, while the home is");
  assert.equal(sameAsHome(none, "transcribe", []), true);
  assert.equal(
    sameAsHome(none, "translate", []),
    true,
    "translated into nothing is the original words",
  );
  assert.equal(sameAsHome(none, "translate", ["fr"]), false);
  assert.equal(sameAsHome(set, "listen", []), true);
  assert.equal(sameAsHome(unset, "transcribe", []), false, "nothing chosen to follow");
  assert.equal(sameAsHome(null, "translate", ["fr"]), false, "a server without the route");
});

test("add, the home set: its languages follow (no translate_to); others, or not translating, are its own", () => {
  assert.deepEqual(newStationFields(set, "translate", C(["fr", "de"])), {});
  assert.deepEqual(newStationFields(set, "translate", C(["it"])), { translate_to: ["it"] });
  assert.deepEqual(
    newStationFields(set, "translate", C([])),
    { translate_to: [] },
    "translated into nothing, by its own choice",
  );
  assert.deepEqual(newStationFields(set, "transcribe", C(["fr", "de"])), {
    translate: false,
    translate_to: [],
  });
  assert.deepEqual(newStationFields(set, "listen", C(["it"])), { transcribe: false });
});

test("add, the home's None: transcribed follows and is never pinned untranslated; languages are its own", () => {
  assert.deepEqual(newStationFields(none, "transcribe", C([])), {});
  assert.deepEqual(newStationFields(none, "translate", C([])), {});
  assert.deepEqual(newStationFields(none, "translate", C(["fr"])), { translate_to: ["fr"] });
  assert.deepEqual(newStationFields(none, "listen", C([])), { transcribe: false });
});

test("the first add, which answers the home's question: the station follows its own answer", () => {
  assert.deepEqual(
    newStationFields(unset, "translate", C(["fr"])),
    {},
    "French for the home, and so for it",
  );
  assert.deepEqual(
    newStationFields(unset, "transcribe", C([], true)),
    {},
    "None, then French later: it will translate",
  );
  assert.deepEqual(newStationFields(unset, "listen", C([], true)), { transcribe: false });
  assert.deepEqual(
    newStationFields(unset, "transcribe", C(["fr"])),
    { translate: false, translate_to: [] },
    "French for the home, not for it",
  );
  assert.deepEqual(
    newStationFields(unset, "transcribe", C([])),
    { translate: false, translate_to: [] },
    "no answer: nothing to follow",
  );
});

test("a server without the route: languages are sent as before", () => {
  assert.deepEqual(newStationFields(null, "translate", C(["fr"])), { translate_to: ["fr"] });
  assert.deepEqual(newStationFields(null, "transcribe", C(["fr"])), {
    translate: false,
    translate_to: [],
  });
  assert.deepEqual(newStationFields(null, "listen", C([])), {
    transcribe: false,
    translate_to: [],
  });
});

test("Listen's Keep says the mode: following the home's None it is sent as translating, without languages", () => {
  assert.deepEqual(keepFields(none, "transcribe", C([])), { does: "translate" });
  assert.deepEqual(keepFields(set, "translate", C(["fr", "de"])), { does: "translate" });
  assert.deepEqual(keepFields(set, "transcribe", C([])), { does: "transcribe", translate_to: [] });
  assert.deepEqual(keepFields(none, "translate", C(["sw"])), {
    does: "translate",
    translate_to: ["sw"],
  });
  assert.deepEqual(keepFields(unset, "translate", C(["sw"])), { does: "translate" });
  assert.deepEqual(keepFields(none, "listen", C([])), { does: "listen" });
});

test("the editor shows a station following the home's None as transcribed", () => {
  assert.equal(shownMode(none, true, {}), "transcribe");
  assert.equal(shownMode(none, false, {}), "translate");
  assert.equal(shownMode(set, true, {}), "translate");
  assert.equal(shownMode(set, true, { translate: false }), "transcribe");
  assert.equal(shownMode(set, true, { transcribe: false }), "listen");
});

const ed = (o) =>
  editFields({
    home: set,
    was: true,
    own: false,
    mode: "translate",
    saved: "translate",
    targets: ["fr", "de"],
    savedTargets: ["fr", "de"],
    ...o,
  });

test("edit: saved unchanged, a following station stays so; made its own, it sends its languages", () => {
  assert.deepEqual(ed({}), {});
  assert.deepEqual(
    ed({ own: true }),
    {},
    "'its own' with the home's languages is still the home's",
  );
  assert.deepEqual(ed({ own: true, targets: ["it"] }), { translate_to: ["it"] });
  assert.deepEqual(
    ed({ mode: "transcribe" }),
    { transcribe: null, translate: false, translate_to: [] },
    "not translated is its own",
  );
  assert.deepEqual(
    ed({ mode: "listen" }),
    { transcribe: false, translate: null },
    "listening keeps it following",
  );
});

test("edit: its own languages, put back to the home's: translate_to null, and never left untranslated", () => {
  assert.deepEqual(ed({ was: false, own: false, savedTargets: ["it"], targets: ["it"] }), {
    translate_to: null,
    translate: null,
  });
  assert.deepEqual(ed({ was: false, own: true, targets: ["it", "es"], savedTargets: ["it"] }), {
    translate_to: ["it", "es"],
  });
  assert.deepEqual(
    ed({ was: false, own: true, targets: ["it"], savedTargets: ["it"] }),
    {},
    "nothing changed",
  );
  assert.deepEqual(
    ed({
      was: false,
      own: false,
      mode: "translate",
      saved: "transcribe",
      targets: [],
      savedTargets: [],
    }),
    { transcribe: null, translate: null, translate_to: null },
    "not translated of its own, now the home's",
  );
});

test("edit, the home's None: following it is transcribing; translating needs languages of its own", () => {
  const n = (o) =>
    ed({
      home: none,
      mode: "transcribe",
      saved: "transcribe",
      targets: [],
      savedTargets: [],
      ...o,
    });
  assert.deepEqual(n({}), {});
  assert.deepEqual(n({ mode: "translate", own: true, targets: ["fr"] }), {
    transcribe: null,
    translate: null,
    translate_to: ["fr"],
  });
  assert.deepEqual(
    n({ mode: "translate" }),
    { transcribe: null, translate: null },
    "into nothing: still the home's",
  );
  assert.deepEqual(
    n({ was: false, saved: "transcribe", own: false }),
    { translate_to: null, translate: null },
    "its own 'not translated', back to following",
  );
  assert.deepEqual(
    n({ was: false, own: true }),
    {},
    "its own 'not translated', saved unchanged, stays its own",
  );
});

test("edit, a server that doesn't say whether it follows: the languages when they changed, as before", () => {
  assert.deepEqual(ed({ was: null, targets: ["it"] }), { translate_to: ["it"] });
  assert.deepEqual(ed({ was: null }), {});
  assert.deepEqual(ed({ home: null, targets: ["it"] }), { translate_to: ["it"] });
});

test("alert languages that are the home's follow too, for a station that follows", () => {
  assert.equal(alertField(set, true, ["fr", "de"]), null);
  assert.deepEqual(alertField(set, false, ["fr", "de"]), ["fr", "de"]);
  assert.deepEqual(alertField(set, true, ["it"]), ["it"]);
  assert.deepEqual(alertField(none, true, []), []);
});

test("the editor's word: following, made its own, put back", () => {
  assert.equal(editFollows(set, true, false, "translate", []), true);
  assert.equal(
    editFollows(set, true, true, "translate", ["fr", "de"]),
    true,
    "its own, the home's languages: still following",
  );
  assert.equal(editFollows(set, true, true, "translate", ["it"]), false);
  assert.equal(
    editFollows(set, false, true, "translate", ["fr", "de"]),
    false,
    "its own stays its own till put back",
  );
  assert.equal(editFollows(set, false, false, "translate", ["it"]), true, "put back");
  assert.equal(editFollows(set, true, false, "transcribe", []), false);
  assert.equal(editFollows(none, true, false, "transcribe", []), true);
  assert.equal(editFollows(null, true, false, "translate", []), false);
  assert.equal(editFollows(set, null, false, "translate", []), false);
});

test("the line by Translate into: following your languages, your None, or its own", () => {
  assert.equal(
    followSentence(set, true, "French and German"),
    "Follows your languages (French and German). Change them under Settings → Languages.",
  );
  assert.equal(
    followSentence(none, true, ""),
    "Follows your choice (none, so the original words). Change it under Settings → Languages.",
  );
  assert.equal(
    followSentence(set, false, "French"),
    "Its own languages: changing yours (French) leaves this station as it is.",
  );
  assert.equal(
    followSentence(none, false, ""),
    "Its own languages: changing yours (none, so the original words) leaves this station as it is.",
  );
});
