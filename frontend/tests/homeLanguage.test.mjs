// The home's language: the route's answer in its three states, a server without the route, what a
// new station starts with, what is sent, and the order languages are offered in.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  answered,
  asks,
  followLine,
  changes,
  choiceAfter,
  choiceOf,
  firstThen,
  homeBody,
  homeFrom,
  homeOnAdd,
  modeAfter,
  startMode,
  startTargets,
  systemLanguages,
  waits,
} from "../src/lib/homeLanguage.ts";

const unset = homeFrom(200, { state: "unset", translate_to: [], source: null });
const none = homeFrom(200, { state: "none", translate_to: [], source: "page" });
const set = homeFrom(200, { state: "set", translate_to: ["fr", "de"], source: "file" });

test("the three states are read as the server says them", () => {
  assert.deepEqual(unset, { state: "unset", translate_to: [], source: null, following: [] });
  assert.deepEqual(none, { state: "none", translate_to: [], source: "page", following: [] });
  assert.deepEqual(set, {
    state: "set",
    translate_to: ["fr", "de"],
    source: "file",
    following: [],
  });
});

test("a server without the route, or an answer that can't be read, leaves the page as it was", () => {
  assert.equal(homeFrom(404, { error: "not found" }), null);
  assert.equal(homeFrom(500, null), null);
  assert.equal(homeFrom(200, null), null);
  assert.equal(homeFrom(200, "<html>"), null);
  assert.equal(homeFrom(200, { state: "maybe", translate_to: [] }), null);
  assert.equal(
    homeFrom(200, { state: "set", translate_to: [] }),
    null,
    "set with no language isn't set",
  );
  assert.equal(homeFrom(200, { state: "set", translate_to: "fr" }), null);
  assert.deepEqual(
    homeFrom(200, { state: "set", translate_to: ["fr", " fr ", "", 3, "de"] })?.translate_to,
    ["fr", "de"],
  );
});

test("only a home never asked asks: None is an answer", () => {
  assert.equal(asks(unset), true);
  assert.equal(asks(none), false);
  assert.equal(asks(set), false);
  assert.equal(asks(null), false, "without the route nothing new is asked");
});

test("a form starts from what was chosen, and from nothing when nothing was", () => {
  assert.deepEqual(choiceOf(unset), { langs: [], none: false });
  assert.deepEqual(choiceOf(none), { langs: [], none: true });
  assert.deepEqual(choiceOf(set), { langs: ["fr", "de"], none: false });
  assert.equal(answered(choiceOf(unset)), false);
  assert.equal(answered(choiceOf(none)), true);
  assert.equal(answered(choiceOf(set)), true);
});

test("None is sent as no languages; languages keep their order, the first the main one", () => {
  assert.deepEqual(homeBody({ langs: ["de", "fr"], none: false }), { translate_to: ["de", "fr"] });
  assert.deepEqual(homeBody({ langs: ["de"], none: true }), { translate_to: [] });
  assert.deepEqual(homeBody({ langs: ["de", "de"], none: false }), { translate_to: ["de"] });
});

test("saving changes something only when the answer differs", () => {
  assert.equal(
    changes(unset, { langs: [], none: false }),
    false,
    "nothing answered, nothing to save",
  );
  assert.equal(changes(unset, { langs: [], none: true }), true);
  assert.equal(changes(none, { langs: [], none: true }), false);
  assert.equal(changes(none, { langs: ["fr"], none: false }), true);
  assert.equal(changes(set, { langs: ["fr", "de"], none: false }), false);
  assert.equal(changes(set, { langs: ["de", "fr"], none: false }), true, "a new main language");
  assert.equal(changes(set, { langs: [], none: true }), true);
});

test("a new station starts with the home's languages, and with none while it wasn't chosen", () => {
  assert.deepEqual(startTargets(set, ["it"]), ["fr", "de"]);
  assert.deepEqual(startTargets(none, ["it"]), []);
  assert.deepEqual(startTargets(unset, ["it"]), []);
  assert.deepEqual(startTargets(null, ["it"]), ["it"], "a server without the route: as before");
});

test("the person's own languages are offered first, each once, and never chosen", () => {
  assert.deepEqual(systemLanguages(["en-GB", "en", "fr-CA"], null), ["en", "fr"]);
  assert.deepEqual(systemLanguages(["de-AT"], "uk"), ["uk", "de"]);
  assert.deepEqual(systemLanguages(["pt-PT", "pt"], "pt-PT"), ["pt-PT"]);
  assert.deepEqual(systemLanguages([], null), []);
  assert.deepEqual(firstThen(["de"], ["ar", "de", "en", "es"]), ["de", "ar", "en", "es"]);
  assert.deepEqual(firstThen(["pt-PT"], ["pl", "pt", "ro"]), ["pt-PT", "pl", "ro"]);
  assert.deepEqual(firstThen([], ["ar", "en"]), ["ar", "en"]);
  assert.deepEqual(
    firstThen([], ["fr-CA", "fr"]),
    ["fr-CA", "fr"],
    "Canadian French, sorted first, doesn't hide French",
  );
  assert.deepEqual(firstThen(["de"], ["fr-CA", "fr", "de"]), ["de", "fr-CA", "fr"]);
});

test("a new station's form starts on the original words with None, else translated", () => {
  assert.equal(startMode(none), "transcribe");
  assert.equal(startMode(set), "translate");
  assert.equal(startMode(unset), "translate");
  assert.equal(startMode(null), "translate", "a server without the route: as before");
});

test("answering None stops a translated station at its original words, and languages translate it again", () => {
  const nothing = { langs: [], none: false },
    noneC = { langs: [], none: true },
    fr = { langs: ["fr"], none: false };
  assert.equal(modeAfter("translate", nothing, noneC), "transcribe");
  assert.equal(modeAfter("transcribe", noneC, fr), "translate");
  assert.equal(
    modeAfter("listen", nothing, noneC),
    "listen",
    "a station only listened to stays so",
  );
  assert.equal(
    modeAfter("transcribe", nothing, fr),
    "transcribe",
    "a mode the person picked stays",
  );
  assert.deepEqual(choiceAfter(noneC, "translate"), nothing, "translating again takes None back");
  assert.deepEqual(choiceAfter(noneC, "listen"), noneC);
  assert.deepEqual(choiceAfter(fr, "translate"), fr);
});

test("only a station to be translated waits for the answer, and only while it was never asked", () => {
  const nothing = { langs: [], none: false };
  assert.equal(waits(unset, "translate", nothing), true);
  assert.equal(waits(unset, "transcribe", nothing), false);
  assert.equal(waits(unset, "listen", nothing), false);
  assert.equal(waits(unset, "translate", { langs: ["fr"], none: false }), false);
  assert.equal(waits(none, "translate", nothing), false);
  assert.equal(waits(set, "translate", nothing), false);
  assert.equal(waits(null, "translate", nothing), false);
});

test("the answer given while adding becomes the home's, once, and None is an answer", () => {
  assert.deepEqual(homeOnAdd(unset, { langs: [], none: true }), { langs: [], none: true });
  assert.deepEqual(homeOnAdd(unset, { langs: ["de"], none: false }), {
    langs: ["de"],
    none: false,
  });
  assert.equal(homeOnAdd(unset, { langs: [], none: false }), null, "no answer, nothing saved");
  assert.equal(homeOnAdd(none, { langs: ["de"], none: false }), null, "asked already");
  assert.equal(homeOnAdd(set, { langs: ["it"], none: false }), null);
  assert.equal(homeOnAdd(null, { langs: ["it"], none: false }), null, "a server without the route");
});

test("who a change takes along: read from the route, said by count, nothing from an older server", () => {
  assert.deepEqual(
    homeFrom(200, { state: "set", translate_to: ["fr"], following: ["Uno", "", 3, "Dos"] })
      ?.following,
    ["Uno", "Dos"],
  );
  assert.deepEqual(
    homeFrom(200, { state: "none", translate_to: [], following: "Uno" })?.following,
    [],
  );
  assert.deepEqual(set.following, [], "a server that doesn't say");
  assert.equal(followLine([]), null);
  assert.equal(followLine(["Uno"]), "Uno follows this.");
  assert.equal(followLine(["Uno", "Dos"]), "Uno and Dos follow this.");
  assert.equal(followLine(["Uno", "Dos", "Tres"]), "Uno, Dos and 1 more follow this.");
  assert.equal(
    followLine(["Uno", "Dos", "Tres", "Cuatro", "Cinco"]),
    "Uno, Dos and 3 more follow this.",
  );
});
