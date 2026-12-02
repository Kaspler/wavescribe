// An internet address heard before it is kept stops by itself: the page says why in the trial's
// own words (Check's sentence) and never calls it a station, which the stream's refusal does.
// Made-up addresses and words only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

// lib/audio reads its neighbours without an extension, as the page's build does
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});
const { stoppedNotice } = await import("../src/lib/audio.ts");
const { barView, trialNow } = await import("../src/components/playingBar.ts");

const CHECK = "That address answers with a web page, not sound.";
const trial = (state, stopped = null, error = null) => ({
  id: "trial.0000beef",
  url: "https://example.org/live",
  name: "Example FM",
  from: "address",
  written: false,
  audio_url: "/audio/trial.0000beef.pcm",
  state,
  stopped,
  error,
  started: 0,
  listeners: 0,
});
const REFUSED = "station is not running"; // the stream's own words, for any source

test("a station's sound stopping says the server's reason, as before", () => {
  assert.equal(stoppedNotice("example-fm", REFUSED, []), `Audio stopped: ${REFUSED}`);
  assert.equal(stoppedNotice("example-fm", REFUSED, null), `Audio stopped: ${REFUSED}`);
});

test("an address that failed: nothing under the header, Now playing gives Check's sentence", () => {
  const failed = trial("stopped", "failed", CHECK);
  assert.equal(stoppedNotice(failed.id, REFUSED, [failed]), null);
  // the bar, once its sound has gone: the trial's own words, never "station"
  const v = barView({
    sound: { playing: null, label: "Example FM", replay: false, muted: false, waiting: null },
    earSource: "ear",
    ear: null,
    lastTrial: failed.id,
    trial: trialNow([failed], failed.id, true),
    trialsKnown: true,
  });
  assert.equal(v.kind, "stopped");
  assert.equal(v.warn, CHECK);
  assert.doesNotMatch(JSON.stringify(v), /station/i);
});

test("an address forgotten by the server ended; one still listed as playing says its own words or plain ones", () => {
  assert.equal(stoppedNotice("trial.0000beef", REFUSED, []), null);
  assert.equal(
    stoppedNotice("trial.0000beef", REFUSED, [trial("playing")]),
    "The address stopped playing.",
  );
  assert.equal(
    stoppedNotice("trial.0000beef", REFUSED, [
      trial("playing", null, "The address stopped answering."),
    ]),
    "The address stopped answering.",
  );
  assert.equal(
    stoppedNotice("trial.0000beef", REFUSED, [
      trial("playing", null, "The address stopped answering"),
    ]),
    "The address stopped answering.",
  );
  // a server that lists no trials: still never the stream's word for it
  assert.equal(stoppedNotice("trial.0000beef", REFUSED, null), "The address stopped playing.");
  for (const t of [[], [trial("playing")], null])
    assert.doesNotMatch(stoppedNotice("trial.0000beef", REFUSED, t) ?? "", /station/i);
});

test("no waiting for an address's sound once its stream is refused: its trial's words say why", () => {
  const src = readFileSync(new URL("../src/lib/audio.ts", import.meta.url), "utf8");
  assert.match(
    src,
    /if \(!r\.ok \|\| !r\.body\) throw new Error\(refusalWords\(r\.status, await r\.text\(\)\)\);/,
  );
  assert.doesNotMatch(src, /JOIN_TRIES/);
  assert.match(
    src,
    /const said = stoppedNotice\(a\.id, e\.message, S\.trials\);\s*if \(said\) setNotice\(said\);/,
  );
});
