// The page's player on a live stream that doesn't play: a refusal (an answer with its reason) is
// asked for once and its reason said in plain words; only a dropped connection is asked again,
// each wait longer than the last, and said once the waits are spent. No sound: a silent stand-in
// for the audio context, and a stand-in server.
import assert from "node:assert/strict";
import { test } from "node:test";

class Node {
  connect() {}
  disconnect() {}
}
globalThis.AudioContext = class {
  constructor() {
    this.state = "running";
    this.currentTime = 0;
    this.destination = new Node();
    this.onstatechange = null;
  }
  resume() {
    return Promise.resolve();
  }
  close() {
    this.state = "closed";
    return Promise.resolve();
  }
  createGain() {
    const g = new Node();
    g.gain = { value: 1 };
    return g;
  }
  createBuffer(_ch, n, rate) {
    return { duration: n / rate, getChannelData: () => new Float32Array(n) };
  }
  createBufferSource() {
    const s = new Node();
    s.start = () => {};
    return s;
  }
};
// the stand-in server: each read of a stream answers the next of `answers` (the last again after)
let answers = [],
  asked = 0;
globalThis.fetch = (url, init) => {
  asked++;
  const a = answers[Math.min(asked - 1, answers.length - 1)];
  return typeof a === "function" ? a(init) : a;
};
const { A, DROP_WAITS_MS, DROPPED_WORDS, playSource, refusalWords, stopAudio, stoppedNotice } =
  await import("../src/lib/audio.ts");
const { S, setNotice } = await import("../src/lib/live.ts");

const refusal = (status, body) => () => Promise.resolve(new Response(body, { status }));
const dropped = () => Promise.reject(new TypeError("fetch failed"));
/** A stream that plays a little sound, then is cut off. */
const playsThenDrops = () =>
  Promise.resolve(
    new Response(
      new ReadableStream({
        start(c) {
          c.enqueue(new Uint8Array(3200));
          setTimeout(() => c.error(new TypeError("network error")), 5);
        },
      }),
      { status: 200 },
    ),
  );
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
async function ended() {
  for (let i = 0; i < 400 && A.playing; i++) await wait(5);
  assert.equal(A.playing, null, "the player stopped");
}
// as they are, then a few ms each, so the tests run in a moment
const REAL = [...DROP_WAITS_MS];
DROP_WAITS_MS.splice(0, DROP_WAITS_MS.length, ...REAL.map((_, i) => i + 1));
const start = (answer) => {
  answers = Array.isArray(answer) ? answer : [answer];
  asked = 0;
  setNotice("");
};

test("a refused stream is asked for once, and its reason is said as it is", async () => {
  const said = "Valley isn't playing: it waits. Receiver A is used by a look around.";
  start(refusal(409, said));
  assert.equal(await playSource("valley", "Valley", async () => true), true);
  await ended();
  await wait(50);
  assert.equal(asked, 1, "never asked again: nothing would change by asking");
  assert.equal(S.notice, said);
  // the same for whatever else refuses with a reason: too many listening, a token wanted
  start(
    refusal(
      503,
      "It is playing on too many pages already: close one of them, then play it here again.",
    ),
  );
  await playSource("valley", "Valley");
  await ended();
  assert.equal(asked, 1);
  assert.match(S.notice, /^It is playing on too many pages already/);
});

test("the reason in a refusal: its sentence, a JSON answer's error, or the status", () => {
  assert.equal(
    refusalWords(409, "Hill isn't on: start it to hear it.\n"),
    "Hill isn't on: start it to hear it.",
  );
  assert.equal(
    refusalWords(401, JSON.stringify({ error: "A read token is needed.", token_required: true })),
    "A read token is needed.",
  );
  assert.equal(refusalWords(502, ""), "the server answered 502");
  // an older server's words, not a sentence of their own: after "Audio stopped:", as before
  assert.equal(
    stoppedNotice("valley", "station is not running", []),
    "Audio stopped: station is not running",
  );
  assert.equal(
    stoppedNotice("valley", "Hill isn't on: start it to hear it.", []),
    "Hill isn't on: start it to hear it.",
  );
});

test("a dropped connection is asked for again, each wait longer, then the page says it stopped", async () => {
  // the waits as they really are: longer each time, a quarter of a minute in all at most
  assert.ok(REAL.every((ms, i) => i === 0 || ms > REAL[i - 1]));
  assert.ok(REAL.reduce((a, b) => a + b, 0) <= 20_000);
  start(dropped);
  await playSource("valley", "Valley", async () => true);
  await ended();
  assert.equal(asked, 1 + DROP_WAITS_MS.length);
  assert.equal(S.notice, DROPPED_WORDS);
  assert.doesNotMatch(DROPPED_WORDS, /wavescribe/i); // product words never name the program
});

test("a connection that drops after it played goes on as long as it comes back and plays", async () => {
  // more drops in all than there are waits, each after it played: it goes on, until a refusal
  const n = DROP_WAITS_MS.length + 3;
  start([
    ...Array.from({ length: n }, () => playsThenDrops),
    refusal(409, "Valley isn't on: start it to hear it."),
  ]);
  await playSource("valley", "Valley");
  await ended();
  assert.equal(asked, n + 1);
  assert.equal(S.notice, "Valley isn't on: start it to hear it.");
});

test("Stop while it waits to ask again ends it, with nothing said", async () => {
  const fast = DROP_WAITS_MS[0];
  DROP_WAITS_MS[0] = 200;
  try {
    start(dropped);
    await playSource("valley", "Valley");
    await wait(20);
    assert.equal(asked, 1);
    stopAudio();
    await wait(300);
    assert.equal(asked, 1, "not asked again once stopped");
    assert.equal(S.notice, "");
  } finally {
    DROP_WAITS_MS[0] = fast;
  }
});
