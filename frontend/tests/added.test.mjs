// A new station's toast says, in the server's words, what didn't happen as asked.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { addedToast, keptToast } from "../src/manage/added.ts";

test("added and running as asked", () => {
  assert.deepEqual(
    addedToast({ name: "Rádio", listen_only: false, reason: null }, "Transcribing Rádio"),
    { text: "Transcribing Rádio", bad: false },
  );
});

test("added, but it couldn't start", () => {
  assert.deepEqual(
    addedToast({ name: "Rádio", start_error: "the receiver is unplugged" }, "Transcribing Rádio"),
    { text: "Rádio was added and didn't start: the receiver is unplugged", bad: true },
  );
});

test("added, but played without text for now", () => {
  const reason = "Plays without text until its speech model is downloaded: …";
  assert.deepEqual(addedToast({ name: "Rádio", listen_only: true, reason }, "Transcribing Rádio"), {
    text: `Rádio was added. ${reason}`,
    bad: true,
  });
  assert.equal(
    addedToast({ name: "Rádio", listen_only: true, reason: null }, "ok").bad,
    false,
    "no sentence, nothing to say",
  );
});

test("Keep's toast: the opener's sentence unless the server's fell short, with the station's note after either", () => {
  const note =
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled hiss, not words.";
  const ham = { name: "20 m", note };
  const ok = addedToast(ham, "Listening to 20 m");
  // its own sentence, the note after it
  assert.deepEqual(keptToast(ham, ok), { text: `Listening to 20 m. ${note}`, bad: false });
  // the Radio screen's sentence for a station it lists keeps the note too
  assert.deepEqual(keptToast(ham, ok, "20 m kept on receiver A, which stays where it is."), {
    text: `20 m kept on receiver A, which stays where it is. ${note}`,
    bad: false,
  });
  // fallen short: the server's sentence wins over the opener's, the note still after it
  const bad = addedToast({ ...ham, start_error: "the receiver is unplugged" }, "x");
  assert.deepEqual(keptToast({ ...ham, start_error: "x" }, bad, "theirs"), {
    text: `20 m was added and didn't start: the receiver is unplugged. ${note}`,
    bad: true,
  });
  // no note (null outside such bands, or blank): the toast as before
  for (const none of [null, undefined, " "])
    assert.deepEqual(keptToast({ name: "Rádio", note: none }, ok, "Kept"), {
      text: "Kept",
      bad: false,
    });
  assert.deepEqual(keptToast({ name: "Rádio" }, ok, undefined), ok);
  assert.deepEqual(keptToast({ name: "Rádio" }, ok, ""), ok);
  // Keep's dialog toasts through it, whichever way in
  const keep = readFileSync(new URL("../src/shell/KeepDialog.tsx", import.meta.url), "utf8");
  assert.match(
    keep,
    /const shown = keptToast\(made, said, theirs\);\s*toast\(shown\.text, shown\.bad\);/,
  );
});
