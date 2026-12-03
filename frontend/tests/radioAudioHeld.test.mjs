// A browser that holds sound back (Safari, with an audio context made after a network call):
// an address added as a station goes on as that station on the sound already playing, and where
// a context still stays suspended the bar says so with one press to go on. No sound: a silent
// stand-in for the audio context, and a stream that never answers.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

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

// a context as Safari leaves one made outside a click: suspended until resumed inside one
let made = 0,
  startAs = "suspended";
const contexts = [];
class Node {
  connect() {}
  disconnect() {}
}
globalThis.AudioContext = class {
  constructor() {
    made++;
    contexts.push(this);
    this.state = startAs;
    this.currentTime = 0;
    this.destination = new Node();
    this.onstatechange = null;
    this.resumes = 0;
  }
  resume() {
    this.resumes++;
    return new Promise(() => {});
  } // what Safari does outside a click
  close() {
    this.state = "closed";
    return Promise.resolve();
  }
  createGain() {
    const g = new Node();
    g.gain = { value: 1 };
    return g;
  }
};
globalThis.fetch = () => new Promise(() => {}); // the stream never answers: nothing plays
const { A, goOn, playSource, stopAudio, switchSource } = await import("../src/lib/audio.ts");
const { barView, HELD_WORDS } = await import("../src/components/playingBar.ts");
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

test("a kept address goes on as its station on the same audio context, made in the click", async () => {
  startAs = "running";
  made = 0;
  await playSource("trial.0000beef", "Example FM");
  assert.equal(made, 1);
  await switchSource("example-fm", "Example FM");
  assert.equal(made, 1, "no new context after Keep's answer");
  assert.equal(A.playing, "example-fm");
  assert.equal(A.label, "Example FM");
  stopAudio();
  // with nothing playing, as before: a context of its own
  await switchSource("example-fm", "Example FM");
  assert.equal(made, 2);
  stopAudio();
});

test("a context the browser keeps suspended: the bar says so, and one press goes on", async () => {
  startAs = "suspended";
  await playSource("example-fm", "Example FM");
  await wait(900);
  assert.equal(A.held, true);
  const sound = {
    playing: A.playing,
    label: A.label,
    replay: false,
    muted: false,
    waiting: null,
    held: A.held,
  };
  const v = barView({
    sound,
    earSource: "ear",
    ear: null,
    lastTrial: null,
    trial: null,
    trialsKnown: true,
    fmt: (m) => String(m),
    bandName: () => "",
  });
  assert.equal(v.held, true);
  assert.equal(v.warn, HELD_WORDS);
  assert.match(v.say, /holding the sound back/);
  // the press: resumed inside it, and once running the bar no longer says it
  const ctx = contexts.at(-1),
    asked = ctx.resumes;
  goOn();
  assert.equal(ctx.resumes, asked + 1);
  ctx.state = "running";
  ctx.onstatechange();
  assert.equal(A.held, false);
  stopAudio();
  // nothing playing: nothing said
  const none = barView({
    sound: { ...sound, playing: null, held: true },
    earSource: "ear",
    ear: null,
    lastTrial: null,
    trial: null,
    trialsKnown: true,
    fmt: String,
    bandName: () => "",
  });
  assert.notEqual(none.held, true);
});

test("the bar's press and the words: Hear it, the one verb for sound", () => {
  const src = readFileSync(new URL("../src/components/NowPlaying.tsx", import.meta.url), "utf8");
  assert.match(
    src,
    /\{v\.held && \(\s*<div className="np-near">\s*<Button size="sm" icon="play" onClick=\{goOn\}>\s*Hear it\s*<\/Button>/,
  );
  assert.doesNotMatch(HELD_WORDS, /listen/i);
});
