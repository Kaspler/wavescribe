// What Stop Sound says once done.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { stoppedWords } from "../src/lib/stopWords.ts";

test("stop every sound names what stopped, or says nothing was playing", () => {
  assert.equal(stoppedWords(true, "Valley FM"), "Stopped Valley FM. Writing goes on.");
  assert.equal(stoppedWords(true, " "), "Stopped the sound. Writing goes on.");
  assert.equal(stoppedWords(false, ""), "Nothing is playing in this window.");
});

test("Stop Sound stops the ear through the page's one ear, and says what stopped", async () => {
  // the page's toast as a stand-in, and the ear Stop Sound is handed: what it asks of them is kept
  const said = [],
    stopped = [];
  globalThis.stopSoundSeen = { said };
  const stand = {
    "components/ui": "export const toast = (t) => globalThis.stopSoundSeen.said.push(t);",
  };
  const ear = {
    stop: async () => {
      stopped.push("ear");
    },
  };
  registerHooks({
    resolve(spec, ctx, next) {
      const k = Object.keys(stand).find((s) => spec.endsWith(s));
      if (k)
        return { url: `data:text/javascript,${encodeURIComponent(stand[k])}`, shortCircuit: true };
      return next(spec, ctx);
    },
  });
  const { stopEverySound } = await import("../src/lib/stopSound.ts");
  const { A } = await import("../src/lib/audio.ts");
  const { EAR_SOURCE } = await import("../src/radio/ear.ts");
  A.playing = EAR_SOURCE;
  A.label = "Walkie-talkies";
  assert.equal(stopEverySound(ear), "Stopped Walkie-talkies. Writing goes on.");
  await Promise.resolve();
  assert.deepEqual(stopped, ["ear"]);
  assert.deepEqual(said, ["Stopped Walkie-talkies. Writing goes on."]);
});
