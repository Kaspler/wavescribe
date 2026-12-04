// What the ear hears, in words: the server's hears (clear, weak, only noise) and, while only noise,
// the station nearest. What the Selected panel says beside "You hear it", what Now playing says
// and offers, that a station is offered only where the server's table lets the ear offer its kind
// (walkie-talkies once listening to them is confirmed, never digital radio, never a kind the table
// doesn't carry) whatever the server sent, and that a server without these fields changes nothing.
// Nothing is played.
import assert from "node:assert/strict";
import { test } from "node:test";
import { barView } from "../src/components/playingBar.ts";
import {
  EAR0,
  earOf,
  earStep,
  hearsWords,
  hearView,
  NOISE_WORDS,
  nearestOffer as offerOf,
  WEAK_WORDS,
} from "../src/radio/ear.ts";
import { rulesWith } from "./kindTable.mjs";

// the server's table by default, and once listening to walkie-talkies is confirmed
const R = rulesWith(),
  R_LISTEN = rulesWith(["private"]);
const nearestOffer = (e, classOf, fmt, nameAt, rules = R) =>
  offerOf(e, classOf, fmt, nameAt, rules);

/** A made-up ear: 98.0 MHz on receiver A, open broadcast radio. */
const EAR = {
  mhz: 98.0,
  mode: "wfm",
  squelch_db: null,
  receiver: "a",
  kept: null,
  privacy: "broadcast",
  band: "fm",
  retention: "not kept until you keep it",
  signal_db: -51.5,
  squelch_open: null,
  rds: null,
  started: 1000,
  stopped: null,
};
const ear = (over = {}) => earOf({ ear: { ...EAR, ...over } });
const NEAR = { freq_hz: 98_300_000, name: "Example FM" };
/** The band plan as the page knows it: FM broadcast, a stretch of amateur radio, walkie-talkies
 * (private), a digital service; nothing known elsewhere. */
const classOf = (mhz) =>
  mhz >= 87.5 && mhz <= 108
    ? "broadcast"
    : mhz >= 144 && mhz <= 146
      ? "amateur"
      : mhz >= 446 && mhz <= 446.2
        ? "private"
        : mhz >= 174 && mhz <= 240
          ? "digital"
          : null;
const fmt = (mhz) => String(+mhz.toFixed(3));
const playing = (e) =>
  earStep(earStep({ ...EAR0, missing: false }, { t: "answer", ear: e }), { t: "sound", on: true });

test("the server's hears, its level over the floor and the station nearest are read; anything else is nothing", () => {
  for (const h of ["clear", "weak", "noise"]) assert.equal(ear({ hears: h }).hears, h);
  for (const h of [undefined, null, "", "loud", 3])
    assert.equal(ear({ hears: h }).hears, null, String(h));
  assert.equal(ear({ over_floor_db: 15.2 }).over_floor_db, 15.2);
  assert.equal(ear().over_floor_db, null);
  // in MHz, while only noise; never otherwise, and never anything without a frequency
  assert.deepEqual(ear({ hears: "noise", nearest_mark: NEAR }).nearest_mark, {
    mhz: 98.3,
    name: "Example FM",
  });
  assert.deepEqual(
    ear({ hears: "noise", nearest_mark: { freq_hz: 98_300_000, name: null } }).nearest_mark,
    { mhz: 98.3, name: null },
  );
  assert.equal(ear({ hears: "weak", nearest_mark: NEAR }).nearest_mark, null);
  assert.equal(ear({ hears: "noise", nearest_mark: null }).nearest_mark, null);
  assert.equal(ear({ hears: "noise", nearest_mark: { name: "Example FM" } }).nearest_mark, null);
  assert.equal(ear({ hears: "noise", nearest_mark: "98.3" }).nearest_mark, null);
});

test("in words: nothing for clear or where the server doesn't say; weak; only noise", () => {
  assert.equal(hearsWords(ear({ hears: "clear" })), null);
  assert.equal(hearsWords(ear()), null);
  assert.equal(hearsWords(ear({ hears: "weak" })), WEAK_WORDS);
  assert.equal(WEAK_WORDS, "Weak signal");
  assert.equal(hearsWords(ear({ hears: "noise" })), NOISE_WORDS);
  assert.equal(NOISE_WORDS, "Only noise here: no station on this frequency.");
});

test("the station nearest is offered only while only noise, only where the table lets the ear offer its kind, never where the ear is", () => {
  const noise = (near) => ear({ hears: "noise", nearest_mark: near });
  assert.deepEqual(nearestOffer(noise(NEAR), classOf, fmt), {
    mhz: 98.3,
    name: "Example FM",
    words: "Nearest station: Example FM",
  });
  // no name: its frequency
  assert.deepEqual(nearestOffer(noise({ freq_hz: 98_300_000, name: null }), classOf, fmt), {
    mhz: 98.3,
    name: null,
    words: "Nearest station: 98.3",
  });
  assert.equal(
    nearestOffer(
      ear({ mhz: 145.2, hears: "noise", nearest_mark: { freq_hz: 145_500_000, name: null } }),
      classOf,
      fmt,
    ).words,
    "Nearest station: 145.5",
  );
  // below 30 MHz, unnamed, it is a signal until listened to; a name still makes it a station
  const hf = (name) =>
    nearestOffer(
      ear({ mhz: 6.06, hears: "noise", nearest_mark: { freq_hz: 6_070_000, name } }),
      () => "broadcast",
      (mhz) => `${mhz * 1000} kHz`,
    ).words;
  assert.equal(hf(null), "Nearest signal: 6070 kHz");
  assert.equal(hf("Coast Radio"), "Nearest station: Coast Radio");
  // no name from the server: the one the page knows there (a kept station's); the server's first
  const kept = (mhz) => (Math.abs(mhz - 98.3) < 0.006 ? "Sample Talk" : null);
  assert.deepEqual(nearestOffer(noise({ freq_hz: 98_300_000, name: null }), classOf, fmt, kept), {
    mhz: 98.3,
    name: "Sample Talk",
    words: "Nearest station: Sample Talk",
  });
  assert.equal(nearestOffer(noise(NEAR), classOf, fmt, kept).words, "Nearest station: Example FM");
  assert.equal(
    nearestOffer(noise({ freq_hz: 98_300_000, name: null }), classOf, fmt, () => "  ").words,
    "Nearest station: 98.3",
  );
  // a name known there never makes a private one offered
  assert.equal(
    nearestOffer(
      ear({ mhz: 446.1, hears: "noise", nearest_mark: { freq_hz: 446_006_250, name: null } }),
      classOf,
      fmt,
      () => "Channel 1",
    ),
    null,
  );
  // whatever the server sent: never walkie-talkies before listening to them is confirmed, never
  // digital radio, never a class the table doesn't carry, nothing without the table
  assert.equal(
    nearestOffer(
      ear({
        mhz: 446.1,
        hears: "noise",
        nearest_mark: { freq_hz: 446_006_250, name: "Channel 1" },
      }),
      classOf,
      fmt,
    ),
    null,
  );
  assert.equal(
    nearestOffer(
      ear({ mhz: 211, hears: "noise", nearest_mark: { freq_hz: 211_648_000, name: "Sample Mux" } }),
      classOf,
      fmt,
    ),
    null,
  );
  assert.equal(
    nearestOffer(
      ear({ mhz: 300, hears: "noise", nearest_mark: { freq_hz: 300_500_000, name: null } }),
      classOf,
      fmt,
    ),
    null,
  );
  assert.equal(
    nearestOffer(noise(NEAR), () => undefined, fmt),
    null,
  );
  assert.equal(nearestOffer(noise(NEAR), classOf, fmt, undefined, null), null);
  // listening to walkie-talkies confirmed (the person's own act): theirs are offered as any other
  assert.deepEqual(
    nearestOffer(
      ear({
        mhz: 446.1,
        hears: "noise",
        nearest_mark: { freq_hz: 446_006_250, name: "Channel 1" },
      }),
      classOf,
      fmt,
      undefined,
      R_LISTEN,
    ),
    { mhz: 446.00625, name: "Channel 1", words: "Nearest station: Channel 1" },
  );
  assert.equal(
    nearestOffer(
      ear({ mhz: 211, hears: "noise", nearest_mark: { freq_hz: 211_648_000, name: "Sample Mux" } }),
      classOf,
      fmt,
      undefined,
      R_LISTEN,
    ),
    null,
  );
  // not while weak or clear, not without one, not where the ear already is
  assert.equal(nearestOffer(ear({ hears: "weak", nearest_mark: NEAR }), classOf, fmt), null);
  assert.equal(nearestOffer(noise(null), classOf, fmt), null);
  assert.equal(nearestOffer(noise({ freq_hz: 98_002_000, name: null }), classOf, fmt), null);
});

test("Selected: beside 'You hear it', nothing for clear, a weak signal, or only noise with the station nearest", () => {
  const view = (over) => hearView(playing(ear(over)), 98.0, "98.0", { classOf, fmt, rules: R });
  const clear = view({ hears: "clear" });
  assert.deepEqual(
    [clear.words, clear.hears, clear.nearest, clear.kept],
    ["You hear it on A", null, null, "· not kept"],
  );
  assert.equal(view({ hears: "weak" }).hears, "Weak signal.");
  const noise = view({ hears: "noise", nearest_mark: NEAR });
  assert.deepEqual(
    [noise.state, noise.words, noise.hears, noise.nearest],
    [
      "playing",
      "You hear it on A",
      NOISE_WORDS,
      { mhz: 98.3, name: "Example FM", words: "Nearest station: Example FM" },
    ],
  );
  // only noise and nothing near (or nothing that may be offered): the words alone
  assert.equal(view({ hears: "noise", nearest_mark: null }).nearest, null);
  assert.equal(
    view({ hears: "noise", nearest_mark: { freq_hz: 446_006_250, name: "Channel 1" } }).nearest,
    null,
  );
  // a server without hears: as before
  const old = view({});
  assert.deepEqual([old.hears, old.nearest], [null, null]);
  // only while it plays here: not while tuning in, not once its receiver went
  assert.equal(
    hearView(earStep({ ...EAR0, missing: false }, { t: "ask", mhz: 98.0 }), 98.0, "98.0", {
      classOf,
      fmt,
      rules: R,
    }).hears,
    null,
  );
  const gone = hearView(
    playing(ear({ hears: "noise", nearest_mark: NEAR, stopped: "moved" })),
    98.0,
    "98.0",
    { classOf, fmt, rules: R },
  );
  assert.deepEqual([gone.state, gone.hears, gone.nearest], ["away", null, null]);
});

/** The bar's input, as NowPlaying.tsx gives it: the ear playing here. */
const QUIET = { playing: null, label: "", replay: false, muted: false, waiting: null };
const SOUND = { ...QUIET, playing: "ear", label: "98.0 MHz" };
const bar = (e, over = {}) =>
  barView({
    sound: SOUND,
    earSource: "ear",
    ear: e,
    stationName: () => null,
    bandName: (id) => (id === "fm" ? "FM radio" : null),
    fmt: (mhz) => String(+mhz.toFixed(1)),
    open: true,
    kept: null,
    refusal: null,
    here: true,
    steps: { down: 97.9, up: 98.1 },
    hears: hearsWords(e),
    nearest: nearestOffer(e, classOf, fmt),
    ...over,
  });

test("Now playing: nothing for clear; a weak signal; only noise, with the station nearest as one button", () => {
  const clear = bar(ear({ hears: "clear" }));
  assert.deepEqual(
    [clear.kind, clear.sub, clear.hears, clear.nearest, clear.say],
    ["ear", "FM radio · on A", null, null, "Playing 98 MHz on receiver A."],
  );
  const weak = bar(ear({ hears: "weak" }));
  assert.deepEqual(
    [weak.hears, weak.nearest, weak.say],
    ["Weak signal", null, "Playing 98 MHz on receiver A. Weak signal."],
  );
  const noise = bar(ear({ hears: "noise", nearest_mark: NEAR }));
  assert.deepEqual(
    [noise.hears, noise.nearest?.words, noise.say],
    [NOISE_WORDS, "Nearest station: Example FM", `Playing 98 MHz on receiver A. ${NOISE_WORDS}`],
  );
  // the step, Keep, Mute and Stop stay as they were
  assert.deepEqual(
    Object.entries(noise.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
    Object.entries(clear.can)
      .filter(([, on]) => on)
      .map(([k]) => k),
  );
  // a walkie-talkie (before listening to them is confirmed) sent by the server is never offered
  assert.equal(
    bar(ear({ hears: "noise", nearest_mark: { freq_hz: 446_006_250, name: "Channel 1" } })).nearest,
    null,
  );
  // until the band plan is known, nothing is offered (NowPlaying passes none)
  assert.equal(bar(ear({ hears: "noise", nearest_mark: NEAR }), { nearest: null }).nearest, null);
});

test("Now playing: a server without hears, another machine, another window, a stopped ear: as before", () => {
  const old = bar(ear());
  assert.deepEqual(
    [old.hears, old.nearest, old.say],
    [null, null, "Playing 98 MHz on receiver A."],
  );
  // an older page's input without the fields at all
  const bare = bar(ear({ hears: "noise", nearest_mark: NEAR }), {
    hears: undefined,
    nearest: undefined,
  });
  assert.deepEqual([bare.hears, bare.nearest], [null, null]);
  // another machine can't move the ear: the words, never the button
  const there = bar(ear({ hears: "noise", nearest_mark: NEAR }), { here: false });
  assert.deepEqual([there.hears, there.nearest], [NOISE_WORDS, null]);
  // playing on the server but not in this window, or stopped: no words of what it hears
  const elsewhere = bar(ear({ hears: "noise", nearest_mark: NEAR }), { sound: QUIET });
  assert.deepEqual([elsewhere.kind, elsewhere.hears, elsewhere.nearest], ["elsewhere", null, null]);
  const stopped = bar(ear({ hears: "noise", nearest_mark: NEAR, stopped: "unplugged" }));
  assert.deepEqual([stopped.kind, stopped.hears, stopped.nearest], ["stopped", null, null]);
});
