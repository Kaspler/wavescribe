// Read's first screen: on the Wavescribe machine while there is no station at all, one question
// and two doors to a first station; gone once a station exists. The models banner asks for nothing
// until a station is to be written down.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { inside, page, render, text } from "./render.mjs";
import { asksForModels } from "../src/lib/models.ts";
import { isReading, parse } from "../src/lib/router.ts";
import { CHOICES, firstScreen, pluggedIn } from "../src/reading/firstChoices.ts";
import { T } from "../src/reading/strings.ts";

const station = (over = {}) => ({
  id: "a",
  name: "Radio A",
  language: "es-ES",
  translate_to: ["en"],
  transcribe: true,
  asr_model: null,
  kind: "stream",
  available: true,
  disabled: false,
  ...over,
});

test("with no station at all, the Wavescribe machine's page opens on the first screen", () => {
  assert.equal(firstScreen({ loaded: true, manage: true, stations: [] }), true);
});

test("not before the stations are loaded, not on another device, and not once a station exists", () => {
  assert.equal(firstScreen({ loaded: false, manage: true, stations: [] }), false);
  assert.equal(
    firstScreen({ loaded: true, manage: false, stations: [] }),
    false,
    "it can't add one",
  );
  assert.equal(firstScreen({ loaded: true, manage: true, stations: [station()] }), false);
  assert.equal(
    firstScreen({ loaded: true, manage: true, stations: [station({ disabled: true })] }),
    false,
    "a station switched off is a station",
  );
});

test("two doors, the most common first, each opening its place", () => {
  assert.deepEqual(
    CHOICES.map((c) => c.id),
    ["internet", "radio"],
  );
  const [internet, radio] = CHOICES;
  assert.deepEqual(parse(internet.href), { kind: "internet" });
  assert.deepEqual(parse(radio.href), { kind: "radio" });
  for (const c of CHOICES) assert.equal(isReading(c.href), false, c.href);
});

test("it asks one question and words every choice", () => {
  assert.equal(T.firstHear, "What do you want to hear?");
  for (const words of [
    T.firstInternet,
    T.firstInternetWhat,
    T.firstInternetGo,
    T.firstRadio,
    T.firstRadioWhat,
    T.firstRadioGo,
    T.firstRadioNone,
  ])
    assert.ok(words.trim().length > 0);
  assert.match(T.firstRadioWhat, /USB radio receiver/, "the radio choice says what it needs");
  assert.equal(T.firstRadioSet(["A"]), "Receiver A is set up");
  assert.equal(T.firstRadioSet(["A", "B", "C"]), "Receivers A, B and C are set up");
});

test("under the Radio door, a radio of your own: one line, a button that opens Radio's own form, no door of its own", async () => {
  assert.equal(T.firstRadioOwn, "No receiver? Plug in a radio you own.");
  const { FirstScreen } = await page("reading/FirstScreen.tsx");
  const html = render(FirstScreen);
  assert.equal(inside(html, "a", "first-door").length, CHOICES.length, "still two doors");
  assert.deepEqual(inside(html, "button").map(text), [T.firstRadioOwn]);
});

test("the models banner asks for nothing with no station, or with stations only listened to", () => {
  assert.equal(asksForModels([], true), false);
  assert.equal(asksForModels([station({ transcribe: false })], true), false);
  assert.equal(
    asksForModels([station({ asr_model: "speech-test" })], true),
    false,
    "its model is here",
  );
  assert.equal(
    asksForModels([station()], true),
    true,
    "a station to write down waits for its model",
  );
  assert.equal(asksForModels([station()], false), false, "only the Wavescribe machine downloads");
});

test("while the first screen asks, Read has no bar: nothing to read, so nothing for Aa to change", () => {
  const bar = readFileSync(new URL("../src/shell/ReadBar.tsx", import.meta.url), "utf8");
  assert.match(bar, /import \{ firstScreen \} from "\.\.\/reading\/firstChoices";/);
  assert.match(bar, /if \(firstScreen\(S\)\) return null;/);
});

test("with none set up, the radio door says how many receivers are plugged in and not in use, as Radio does, and leads to Radio", () => {
  assert.equal(T.firstRadioPlugged(1), "A USB receiver is plugged in, not in use yet");
  assert.equal(T.firstRadioPlugged(3), "3 USB receivers are plugged in, not in use yet");
  const first = readFileSync(new URL("../src/reading/FirstScreen.tsx", import.meta.url), "utf8");
  assert.match(first, /pluggedIn\(rx, \(\) => v1\("GET", "\/api\/v1\/radio"\)\)/);
  assert.doesNotMatch(first, /setInterval|setTimeout/, "never on a timer");
  assert.match(
    first,
    /const setUp = !!rx && !rx\.length && !plugged;/,
    "one plugged in: the door leads to Radio, where one press uses it",
  );
});

test("plugged-in receivers are looked for once with none set up, never with one set up, and a failure says nothing new", async () => {
  const calls = [];
  const radio = async () => {
    calls.push("radio");
    return { usb_seen: 2 };
  };
  assert.equal(await pluggedIn([], radio), 2);
  assert.deepEqual(calls, ["radio"], "none set up: one call");
  assert.equal(await pluggedIn(["A"], radio), 0);
  assert.deepEqual(calls, ["radio"], "one set up: no call");
  assert.equal(
    await pluggedIn([], async () => {
      throw new Error("401");
    }),
    0,
    "unreachable: as today",
  );
  assert.equal(await pluggedIn([], async () => ({ usb_seen: null })), 0, "unknown: as today");
});
