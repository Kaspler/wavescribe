// Hear whoever talks and Watch this band, in a band's view: which channels, on which receiver,
// what is asked of the server and said while it runs, Skip and Stay, the bar's line, and where a
// band is watched for Caught. Stand-ins for the server and the player: nothing is ever played.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { earWith } from "./radioDrawn.mjs";
import { inside, page, render, text } from "./render.mjs";

const C = await import("../src/radio/scan.ts");
const { policiesOf } = await import("../src/radio/words.ts");
const { K, confirmationsWith, rulesWith } = await import("./kindTable.mjs");
const { EAR0, earActions, earClient, earOf, earStep } = await import("../src/radio/ear.ts");
const { barView, scanName } = await import("../src/components/playingBar.ts");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const PMR = {
  id: "pmr446",
  start_mhz: 446.0,
  stop_mhz: 446.2,
  mode: "nfm",
  privacy: "private",
  step_khz: 12.5,
  channel_khz: 12.5,
  channels_mhz: [
    446.00625, 446.01875, 446.03125, 446.04375, 446.05625, 446.06875, 446.08125, 446.09375,
  ],
};
const TWO = {
  id: "2m",
  start_mhz: 144.0,
  stop_mhz: 146.0,
  mode: "nfm",
  privacy: "amateur",
  step_khz: 12.5,
  channel_khz: null,
  channels_mhz: [],
};
const AIR = {
  id: "airband",
  start_mhz: 118.0,
  stop_mhz: 137.0,
  mode: "am",
  privacy: "utility",
  step_khz: 8.3333333,
  channel_khz: null,
  channels_mhz: [],
};
const FM = {
  id: "fm",
  start_mhz: 87.5,
  stop_mhz: 108,
  mode: "wfm",
  privacy: "broadcast",
  step_khz: 100,
  channel_khz: null,
  channels_mhz: [],
};

test("offered on bands whose channels talk now and then: never broadcast or digital", () => {
  assert.equal(C.talksSometimes(TWO), true);
  assert.equal(C.talksSometimes(PMR), true);
  assert.equal(C.talksSometimes(AIR), true);
  assert.equal(C.talksSometimes(FM), false);
  assert.equal(C.talksSometimes({ mode: null, privacy: "digital" }), false);
});

test("a band's channels: its own list, else its raster from its start", () => {
  assert.deepEqual(C.bandChannels(PMR), PMR.channels_mhz);
  const two = C.bandChannels(TWO);
  assert.equal(two.length, 161);
  assert.deepEqual([two[0], two[1], two.at(-1)], [144, 144.0125, 146]);
  const air = C.bandChannels(AIR);
  assert.deepEqual([air[0], air[1], air[3]], [118, 118.00833, 118.025]);
});

test("the receiver it listens on: the ear's own, else the one whose window holds most; a busy one only where no free one holds any", () => {
  const rxs = [
    { id: "b", span_mhz: [444.9, 447.3] },
    { id: "c", span_mhz: [119.1, 121.5] },
  ];
  const chs = C.bandChannels(PMR);
  // B is tuned to 446.1: the channel on its centre is left out, as the server leaves it out
  const on = C.scanOn(chs, rxs, "nfm", 12.5, null, () => null);
  assert.equal(on.rx, "b");
  assert.deepEqual(
    on.channels,
    chs.filter((f) => Math.abs(f - 446.1) >= 0.0125 - 1e-9),
  );
  assert.equal(
    C.scanOn(C.bandChannels(TWO), rxs, "nfm", null, null, () => null),
    null,
  );
  // busy: said, where nothing else holds any
  assert.equal(
    C.scanOn(chs, rxs, "nfm", 12.5, null, (rx) => (rx === "b" ? "looking around" : null)).busy,
    "looking around",
  );
  // the ear's own first
  const two = [
    { id: "a", span_mhz: [144.5, 146.9] },
    { id: "c", span_mhz: [143.9, 146.3] },
  ];
  assert.equal(C.scanOn(C.bandChannels(TWO), two, "nfm", null, null, () => null).rx, "c");
  assert.equal(C.scanOn(C.bandChannels(TWO), two, "nfm", null, "a", () => null).rx, "a");
});

test("what it says before it is pressed: what it does and where, or why not", () => {
  assert.equal(
    C.scanHint({ rx: "b", channels: [1, 2, 3, 4, 5, 6, 7] }, 7, null),
    "Plays whichever of its 7 channels someone talks on.",
  );
  assert.equal(
    C.scanHint({ rx: "c", channels: new Array(276).fill(0) }, 2281, null),
    "Plays whichever of the 276 channels in C's window someone talks on; 2005 more are outside it.",
  );
  assert.equal(
    C.scanHint(null, 161, null),
    "No receiver is on it now; you're asked before one goes there. Nothing is kept or written.",
  );
  assert.equal(
    C.scanHint({ rx: "b", channels: [1] }, 8, "Receiver B is looking around just now"),
    "Receiver B is looking around just now: Hear whoever talks once it's free.",
  );
});

/** A made-up ear hearing whoever talks on walkie-talkies, on B. */
const SCAN = {
  mhz: 446.03125,
  mode: "nfm",
  receiver: "b",
  kept: null,
  privacy: "private",
  band: "pmr446",
  stopped: null,
  skipped: 0,
  scan: {
    freqs_mhz: [446.00625, 446.03125, 446.08125],
    mode: "nfm",
    threshold_db: 10,
    hold_s: 2,
    holding_mhz: 446.03125,
    locked_out_mhz: [446.00625],
    hits: { 446.03125: 3, 446.08125: 1 },
    levels: { 446.03125: 22.5 },
    seconds: 40,
  },
};

test("its view read from the ear: the channels, who talks, those skipped; none where it doesn't run", () => {
  const e = earOf({ ear: SCAN });
  assert.deepEqual(e.scan, {
    freqs_mhz: [446.00625, 446.03125, 446.08125],
    mode: "nfm",
    holding_mhz: 446.03125,
    locked_out_mhz: [446.00625],
    hits: { 446.03125: 3, 446.08125: 1 },
    seconds: 40,
  });
  assert.equal(e.skipped, 0);
  assert.equal(earOf({ ear: { ...SCAN, scan: null, skipped: null } }).scan, null);
  assert.equal(earOf({ ear: { ...SCAN, scan: { freqs_mhz: [] } } }).scan, null);
  assert.equal(C.scanOfBand(e.scan, PMR), true);
  assert.equal(C.scanOfBand(e.scan, TWO), false);
});

test("while it runs: who talks where, the channels that talked or are skipped, each with Skip or Don't skip", () => {
  const e = earOf(SCAN),
    ch = (mhz) => C.channelWords(PMR, mhz, (x) => x.toFixed(5));
  assert.equal(
    C.scanState(e.scan, "b", ch),
    "Hearing the 3 channels in B's window: someone talks on 446.03125, channel 3.",
  );
  assert.equal(
    C.scanState({ ...e.scan, holding_mhz: null }, "b", ch),
    "Hearing the 3 channels in B's window: waiting for someone to talk.",
  );
  const rows = C.scanRows(e.scan);
  assert.deepEqual(
    rows.map((r) => [r.mhz, C.rowWords(r)]),
    [
      [446.00625, "skipped"],
      [446.03125, "talking now"],
      [446.08125, "talked once"],
    ],
  );
  assert.equal(C.channelNo(PMR, 446.08125), 7);
  assert.equal(C.channelNo(TWO, 145.5), null);
  assert.equal(C.skippedWords(3, "c"), "3 channels are outside what C hears now.");
  assert.equal(C.skippedWords(1, "c"), "One channel is outside what C hears now.");
  assert.equal(C.skippedWords(0, "c"), null);
  const v = src("radio/BandActs.tsx");
  assert.match(v, /\{r\.skipped \? "Don't skip" : "Skip"\}/);
  assert.match(v, /aria-label=\{`\$\{r\.skipped \? "Don't skip" : "Skip"\} \$\{ch\(r\.mhz\)\}`\}/);
  assert.match(v, /Stay on \{n \? `channel \$\{n\}` : fmt\(at\)\}/);
});

/** A stand-in player, as radioEar's: records each start once the request says yes; plays nothing. */
function stand(on = false) {
  const calls = [];
  return {
    calls,
    start: async (label, ask) => {
      if (!(await ask())) return false;
      calls.push(["start", label]);
      on = true;
      return true;
    },
    stop: () => {
      calls.push(["stop"]);
      on = false;
    },
    playing: () => on,
  };
}
const refused = (status, code, message, data = {}) =>
  Object.assign(new Error(message), {
    status,
    code,
    message,
    data: { error: message, code, ...data },
  });
const V1_SCAN = "/api/v1/radio/ear/scan";

async function acted(script, f, playing = false) {
  let m = { ...EAR0, missing: false };
  const asked = [];
  const call = async (method, path, body) => {
    asked.push([method, path, body]);
    const r = script[`${method} ${path}`];
    if (r instanceof Error) throw r;
    return r;
  };
  // Hear whoever talks as its own request, by its /api/v1 path
  const client = earClient(call, (body) => call("POST", V1_SCAN, body));
  const p = stand(playing);
  await f(
    earActions(client, p, (e) => {
      m = earStep(m, e);
    }),
  );
  return { m, asked, played: p.calls };
}

test("asked of the server: the channels, how they are heard, the receiver; the sound starts once it says yes, or goes on as it is", async () => {
  const req = {
    band: "pmr446",
    label: "Walkie-talkies",
    freqs_mhz: [446.00625, 446.03125],
    mode: "nfm",
    channel_khz: 12.5,
    acknowledge: "private",
    receiver: "b",
  };
  const r = await acted({ [`POST ${V1_SCAN}`]: { ear: SCAN } }, (a) => a.scan(req));
  assert.deepEqual(r.asked, [
    [
      "POST",
      V1_SCAN,
      {
        freqs_mhz: [446.00625, 446.03125],
        mode: "nfm",
        acknowledge: "private",
        channel_khz: 12.5,
        receiver: "b",
      },
    ],
  ]);
  assert.deepEqual(r.played, [["start", "Walkie-talkies"]]);
  assert.equal(r.m.ear.scan.holding_mhz, 446.03125);
  assert.equal(r.m.scanning, null);
  // already playing here: no new start, the same sound goes on
  const again = await acted({ [`POST ${V1_SCAN}`]: { ear: SCAN } }, (a) => a.scan(req), true);
  assert.deepEqual(again.played, []);
  // no width or receiver given: none sent
  const bare = await acted({ [`POST ${V1_SCAN}`]: { ear: SCAN } }, (a) =>
    a.scan({ ...req, channel_khz: null, receiver: null }),
  );
  assert.deepEqual(bare.asked[0][2], {
    freqs_mhz: [446.00625, 446.03125],
    mode: "nfm",
    acknowledge: "private",
  });
});

test("a refusal is the band's: the tick asked for, or where a receiver could go; nothing plays", async () => {
  const req = {
    band: "2m",
    label: "Amateurs 2 m",
    freqs_mhz: [145.5],
    mode: "nfm",
    acknowledge: null,
    receiver: null,
  };
  const r = await acted(
    {
      [`POST ${V1_SCAN}`]: refused(
        409,
        "band",
        "None of those channels is in what receiver C hears now (119.100 to 121.500 MHz).",
        { nearest: { id: "c", center_mhz: 145.0 } },
      ),
    },
    (a) => a.scan(req),
  );
  assert.deepEqual(r.played, []);
  assert.equal(r.m.scanRefusal.band, "2m");
  assert.equal(r.m.scanRefusal.code, "band");
  assert.deepEqual(r.m.scanRefusal.nearest, { id: "c", center_mhz: 145.0 });
  // something else asked: forgotten
  assert.equal(earStep(r.m, { t: "ask", mhz: 145.5 }).scanRefusal, null);
  const ack = await acted(
    {
      [`POST ${V1_SCAN}`]: refused(409, "acknowledge", "Confirm first.", {
        privacy: "private",
        says: "I may.",
      }),
    },
    (a) => a.scan({ ...req, band: "pmr446" }),
  );
  assert.equal(ack.m.scanRefusal.code, "acknowledge");
  assert.equal(ack.m.scanRefusal.kind, "private"); // the kind its sentence is about
  // the band's tick: the rule's sentence for the band's kind, else the refusal's for its kind
  // refused for another kind while the band's own still asks: that kind's sentence, else the
  // page would ask again for the band's kind and be refused the same way every press
  assert.deepEqual(C.bandTick("Mine.", "amateur", ack.m.scanRefusal), {
    says: "I may.",
    kind: "private",
  });
  // refused for the band's own kind, or nothing refused: the rule's sentence for it
  const own = { ...ack.m.scanRefusal, says: "Theirs.", kind: "amateur" };
  assert.deepEqual(C.bandTick("Mine.", "amateur", own), { says: "Mine.", kind: "amateur" });
  assert.deepEqual(C.bandTick("Mine.", "amateur", null), { says: "Mine.", kind: "amateur" });
  // the person's tick stands only for the kind it was given for: shown another kind's sentence,
  // it is unticked; Watch goes by it only where the sentence is about the band's own kind
  const amateur = { says: "Mine.", kind: "amateur" },
    priv = { says: "I may.", kind: "private" };
  assert.deepEqual(C.tickedFor("amateur", amateur, "amateur"), { ok: true, acked: true });
  assert.deepEqual(C.tickedFor("amateur", priv, "amateur"), { ok: false, acked: undefined });
  assert.deepEqual(C.tickedFor("private", priv, "amateur"), { ok: true, acked: undefined });
  assert.deepEqual(C.tickedFor(null, amateur, "amateur"), { ok: false, acked: false });
  assert.deepEqual(C.tickedFor(null, { says: null, kind: null }, "amateur"), {
    ok: false,
    acked: undefined,
  });
  assert.deepEqual(C.bandTick(null, "amateur", ack.m.scanRefusal), {
    says: "I may.",
    kind: "private",
  });
  assert.deepEqual(C.bandTick(null, "amateur", r.m.scanRefusal), { says: null, kind: null });
});

test("Stay ends the going round on the channel it is on; Skip and Don't skip ask for one channel", async () => {
  const single = { ...SCAN, scan: null, skipped: null };
  const r = await acted(
    { "DELETE /ear/scan": { ear: single }, "POST /ear/scan/lockout": { ear: SCAN } },
    async (a) => {
      await a.skip(446.08125, true);
      await a.skip(446.08125, false);
      await a.stay();
    },
  );
  assert.deepEqual(r.asked, [
    ["POST", "/ear/scan/lockout", { mhz: 446.08125, on: true }],
    ["POST", "/ear/scan/lockout", { mhz: 446.08125, on: false }],
    ["DELETE", "/ear/scan", undefined],
  ]);
  assert.equal(r.m.ear.scan, null);
  assert.equal(r.m.ear.mhz, 446.03125);
});

test("the bar: Hearing whoever talks on the band, the channel someone talks on, held, and Stop; no step or Keep", () => {
  const input = (ear, playing = "ear") => ({
    sound: { playing, label: "Walkie-talkies", replay: false, muted: false, waiting: null },
    earSource: "ear",
    ear,
    stationName: () => null,
    bandName: (id) => ({ pmr446: "Walkie-talkies", "2m": "Amateurs 2 m" })[id] ?? null,
    fmt: (mhz) => mhz.toFixed(3),
    open: false,
    kept: null,
    refusal: null,
    here: true,
    steps: { down: 1, up: 2 },
  });
  const two = earOf({
    ...SCAN,
    mhz: 145.5,
    band: "2m",
    privacy: "amateur",
    scan: { ...SCAN.scan, freqs_mhz: [145.5, 145.525], holding_mhz: 145.5, locked_out_mhz: [] },
  });
  const v = barView(input(two));
  assert.equal(`${v.name} · ${v.freq}`, "Hearing whoever talks on Amateurs 2 m · 145.500, held");
  assert.equal(v.sub, "2 channels · on B");
  assert.deepEqual([v.can.stop, v.can.step, v.can.keep, v.can.mute], [true, false, false, true]);
  assert.equal(v.say, "Hearing whoever talks on Amateurs 2 m: someone talks on 145.500 MHz.");
  const quiet = barView(input(earOf({ ...SCAN, scan: { ...SCAN.scan, holding_mhz: null } })));
  assert.equal(quiet.name, "Hearing whoever talks on Walkie-talkies");
  assert.equal(quiet.freq, null);
  assert.equal(quiet.sub, "3 channels · on B · waiting for someone to talk");
  // not in this window: Play here and Stop
  const away = barView(input(earOf(SCAN), null));
  assert.equal(away.kind, "elsewhere");
  assert.deepEqual([away.can.play, away.can.stop], [true, true]);
  assert.match(away.sub, /not playing in this window$/);
  assert.equal(scanName(null), "Hearing whoever talks");
});

test("a band to watch, and who watches what, for Caught", () => {
  const R = rulesWith();
  const bands = [
    AIR,
    TWO,
    PMR,
    FM,
    { ...TWO, id: "marine", start_mhz: 156, stop_mhz: 162.025, privacy: "utility" },
  ];
  // only a band a receiver's window holds whole where it is now: never one no receiver is on
  assert.equal(
    C.firstWatch(
      bands,
      [
        [119.1, 121.5],
        [444.9, 447.3],
      ],
      R,
    ),
    null,
  );
  assert.equal(
    C.firstWatch(bands, [[88.0, 90.4]], R),
    null,
    "in broadcast FM: nothing to watch there",
  );
  assert.equal(C.firstWatch(bands, [[143.9, 146.3]], R).id, "2m");
  assert.equal(
    C.firstWatch(
      bands,
      [
        [88.0, 90.4],
        [143.9, 146.3],
      ],
      R,
    ).id,
    "2m",
  );
  const tower = { ...AIR, id: "tower", start_mhz: 120, stop_mhz: 121 };
  assert.equal(C.firstWatch([tower, TWO], [[119.1, 121.5]], R).id, "tower");
  // never suggested: walkie-talkies, whose catches Caught holds back (even once listening to
  // them is confirmed), and digital radio, which can't be watched; nothing without the table
  assert.equal(C.firstWatch([PMR, FM], [[444.9, 447.3]], R), null);
  assert.equal(C.firstWatch([PMR, FM], [[444.9, 447.3]], rulesWith(["private"])), null);
  assert.equal(C.firstWatch(bands, [[143.9, 146.3]], null), null);
  const w = {
    id: "watch-air",
    name: "Aircraft 119.1–121.5",
    device: "c",
    watch: [119.1, 121.5],
    privacy: "utility",
    running: true,
  };
  assert.equal(C.watchOfBand(w, AIR), true);
  assert.equal(C.watchOfBand({ watch: "2m" }, TWO), true);
  assert.equal(C.bandOfWatch(w, bands).id, "airband");
  assert.equal(C.watchingWords([{ rx: "c", band: "Aircraft" }]), "C is watching Aircraft");
  assert.equal(
    C.watchingWords([
      { rx: "c", band: "Aircraft" },
      { rx: "b", band: "Ships" },
    ]),
    "C is watching Aircraft and B is watching Ships",
  );
  assert.equal(C.watchingWords([]), null);
  const p = src("radio/BandActs.tsx");
  // started and stopped in the band's view, with the panel Find had
  assert.match(p, /<WatchBand\s+band=\{b\}/);
  assert.match(p, /post\(`\/stations\/\$\{encodeURIComponent\(watched\.id\)\}\/stop`\)/);
});

// What each kind of radio keeps as the server ships it; the person can change every one.
const POLICIES = {
  broadcast: { needs_ack: false, text_days: null, audio: true },
  amateur: { needs_ack: false, text_days: 7, audio: false },
  utility: { needs_ack: true, text_days: 3, audio: false },
  private: { needs_ack: true, text_days: 0, audio: false },
  digital: { needs_ack: true, text_days: 0, audio: false },
};
const RECORDS = { recording: true, audio_days: 30, text_days: 0 };

test("what a watch says it keeps: private radio, shown live and never written down", () => {
  const k = C.watchKeeps("private", POLICIES);
  assert.equal(k.live, true);
  assert.equal(k.idle, "Shown live in Read; nothing kept.");
  assert.equal(k.running, "what's said shows live in Read and isn't kept.");
  // with no policy to go by, only open radio is said to be written down
  assert.equal(C.watchKeeps("private", {}).live, true);
  assert.equal(C.watchKeeps(null, {}).live, true);
});

test("what a watch says it keeps: radio amateurs, for their days", () => {
  const k = C.watchKeeps("amateur", POLICIES, RECORDS);
  assert.equal(k.live, false);
  assert.equal(
    k.idle,
    "Writes down whatever is said on its channels, each line with its channel. Kept 7 days on this Mac.",
  );
  assert.equal(
    k.running,
    "whatever is said on its channels is written down, with its channel, and kept 7 days.",
  );
});

test("what a watch says it keeps: utility radio, for its days", () => {
  const k = C.watchKeeps("utility", POLICIES, RECORDS);
  assert.equal(
    k.idle,
    "Writes down whatever is said on its channels, each line with its channel. Kept 3 days on this Mac.",
  );
  assert.equal(
    k.running,
    "whatever is said on its channels is written down, with its channel, and kept 3 days.",
  );
});

test("what a watch says it keeps: broadcast, as long as everything else, with its sound where it is recorded", () => {
  const k = C.watchKeeps("broadcast", POLICIES, RECORDS);
  assert.equal(
    k.idle,
    "Writes down whatever is said on its channels, each line with its channel and its sound. Kept as long as everything else.",
  );
  assert.equal(
    k.running,
    "whatever is said on its channels is written down, with its channel and its sound, and kept as long as everything else.",
  );
  // the store records nothing: no sound, whatever the kind allows
  assert.equal(
    C.watchKeeps("broadcast", POLICIES, { recording: false, audio_days: 0, text_days: 0 }).idle,
    "Writes down whatever is said on its channels, each line with its channel. Kept as long as everything else.",
  );
  // a state, not a reassurance: nothing says "Nothing plays" any more
  for (const cls of Object.keys(POLICIES))
    assert.doesNotMatch(C.watchKeeps(cls, POLICIES, RECORDS).idle, /Nothing plays/);
});

test("what a watch says it keeps follows the policy the person set, never the defaults", () => {
  // radio amateurs shown live only
  const live = C.watchKeeps("amateur", {
    ...POLICIES,
    amateur: { needs_ack: false, text_days: 0, audio: false },
  });
  assert.equal(live.live, true);
  assert.equal(live.idle, "Shown live in Read; nothing kept.");
  // private radio written down for 2 days, its sound kept as long as the store's recordings
  const kept = C.watchKeeps(
    "private",
    { ...POLICIES, private: { needs_ack: true, text_days: 2, audio: true } },
    RECORDS,
  );
  assert.equal(kept.live, false);
  assert.equal(
    kept.idle,
    "Writes down whatever is said on its channels, each line with its channel and its sound. Words kept 2 days on this Mac, sound 30 days.",
  );
  assert.equal(
    kept.running,
    "whatever is said on its channels is written down, with its channel and its sound; words kept 2 days, sound 30 days.",
  );
  const p = src("radio/BandActs.tsx");
  assert.match(p, /watchKeeps\(b\.privacy, p\.policies, p\.retention\)\.idle/);
  assert.match(p, /watchKeeps\(watched\.privacy \?\? b\.privacy, p\.policies, p\.retention\)/);
});

test("where the kind of radio asks first, Watch waits for the same tick as Hear whoever talks", () => {
  const p = src("radio/BandActs.tsx"),
    w = src("radio/WatchPanel.tsx");
  // one tick, above both; each, pressed without it, points at it and never ticks it
  assert.equal((p.match(/<ListenTick\s/g) || []).length, 1);
  assert.match(
    p,
    /\{tick &&\s+\(?\s*<ListenTick\s+id=\{TICK_ID\}\s+says=\{tick\}\s+warning=\{warning\}\s+checked=\{ok\}\s+onChange=\{setOk\}\s+told=\{told\}\s+\/>\s*\)?\s*\}/,
  );
  assert.match(p, /const warning = p\.policies\[tickKind \?\? b\.privacy\]\?\.warning \?\? null;/);
  // the server's sentence, while listening to the band's kind isn't confirmed, or as it asks
  assert.match(
    p,
    /const \{ says: tick, kind: tickKind \} = bandTick\(\s*hearRule\(b\.privacy, p\.policies\)\.tick,\s*b\.privacy,\s*refused,?\s*\);/,
  );
  // the watch goes by the tick only where it is about the band's own kind
  assert.match(p, /needsAck=\{!!tick\}\s+acked=\{p\.acked\}/);
  assert.match(
    p,
    /\{scans && \(?\s*<WhoeverTalks \{\.\.\.p\} tick=\{tick\} tickKind=\{tickKind\} ok=\{ok\} acked=\{acked\} told=\{told\} \/>\s*\)?\}/,
  );
  assert.match(
    p,
    /\{watches && rx && \(?\s*<WatchIt\s+\{\.\.\.p\}\s+rx=\{rx\}\s+tick=\{tick\}\s+tickKind=\{tickKind\}\s+ok=\{ok\}\s+acked=\{acked\}\s+told=\{told\}\s*\/>\s*\)?\}/,
  );
  assert.match(
    p,
    /id="rd-watch-open"\s+variant="secondary"\s+icon="antenna"\s+data-act="watch"\s*onClick=\{\(\) =>\s+\(?tick && !ok \? p\.told\.tell\(TICK_ID\) : noFree \? p\.told\.tell\(FREE_ID\) : setAsking\(true\)\)?\s*\}\s*>/,
  );
  assert.doesNotMatch(p, /setOk\(true\)/);
  // the panel goes by it and doesn't ask again; another kind the server names is asked there
  assert.match(p, /acked=\{p\.acked\}/);
  assert.match(
    w,
    /const outside = acked !== undefined && ackFor === band\.privacy,\s+ticked = outside \? acked : ack;/,
  );
  assert.match(w, /\{ackFor && !outside && says && \(/);
  assert.match(w, /acknowledge: ackFor/);
  // shown again for another band, the tick is asked again
  assert.match(src("radio/Panel.tsx"), /<BandActs\s+key=\{b\.id\}/);
});

test("who watches what, for Caught's empty sentence, by what each kind keeps", () => {
  // the policies with the server's table folded in, as the radio view gives them
  const POLICIES = policiesOf(K.policies, confirmationsWith());
  const air = { rx: "c", band: "Aircraft", cls: "utility" },
    pmr = { rx: "b", band: "Walkie-talkies", cls: "private" };
  assert.deepEqual(C.watchingSay([air], POLICIES), {
    listed: "C is watching Aircraft",
    many: false,
    apart: null,
  });
  assert.deepEqual(C.watchingSay([pmr], POLICIES), {
    listed: null,
    many: false,
    apart:
      "B is watching Walkie-talkies: it shows live in Read; nothing is kept, so nothing is listed here.",
  });
  const both = C.watchingSay([air, pmr], POLICIES);
  assert.equal(both.listed, "C is watching Aircraft");
  assert.match(both.apart, /^B is watching Walkie-talkies: it shows live in Read/);
  // the person set aircraft to be shown live only: nothing of it is listed either
  const off = C.watchingSay([air], {
    ...POLICIES,
    utility: { needs_ack: true, text_days: 0, audio: false },
  });
  assert.deepEqual(off, {
    listed: null,
    many: false,
    apart:
      "C is watching Aircraft: it shows live in Read; nothing is kept, so nothing is listed here.",
  });
  // private radio written down: in Read, and never listed in Caught
  const kept = C.watchingSay([pmr], {
    ...POLICIES,
    private: { needs_ack: true, text_days: 2, audio: false },
  });
  assert.equal(
    kept.apart,
    "B is watching Walkie-talkies: what it writes down is in Read, not listed here.",
  );
  assert.equal(C.watchingSay([], POLICIES).listed, null);
});

test("the watch panel lives under radio, so it outlives the old page", () => {
  const w = src("radio/WatchPanel.tsx");
  for (const x of [
    "export function WatchBand(",
    "export function useWatchesHere(",
    "export const bandNamer",
  ])
    assert.ok(w.includes(x), x);
  assert.match(src("radio/BandActs.tsx"), /from "\.\/WatchPanel"/);
  // the old page is gone, and nothing it left under manage/ defines them again
  for (const f of readdirSync(new URL("../src/manage/", import.meta.url)).filter((f) =>
    /\.tsx?$/.test(f),
  )) {
    assert.doesNotMatch(
      src(`manage/${f}`),
      /function WatchBand|function useWatchesHere|const bandNamer/,
      f,
    );
  }
});

test("a receiver the ear rides doesn't read free: its lane, chip and row say what it hears", async () => {
  const { jobOf, jobsOf } = await import("../src/radio/words.ts");
  const ear = {
    receiver: "b",
    mhz: 446.03125,
    mode: "nfm",
    band: "pmr446",
    stopped: null,
    scan: null,
  };
  const one = C.earRides(ear, [PMR]);
  assert.deepEqual(one, { rx: "b", words: "you hear 446.03125 on it" });
  const going = C.earRides(
    {
      ...ear,
      scan: {
        freqs_mhz: PMR.channels_mhz,
        mode: "nfm",
        holding_mhz: null,
        locked_out_mhz: [],
        hits: {},
        seconds: 4,
      },
    },
    [AIR, PMR],
  );
  assert.equal(going.words, "hearing whoever talks on Walkie-talkies");
  assert.equal(C.earRides({ ...ear, stopped: "moved" }, [PMR]), null);
  assert.equal(C.earRides(null, [PMR]), null);
  const rx = (id, stations = []) => ({
    id,
    busy_code: null,
    held_elsewhere: null,
    scanning: false,
    stations,
    span_mhz: [444.9, 447.3],
  });
  const jobs = jobsOf(
    [rx("a"), rx("b")],
    [],
    () => null,
    () => false,
    one,
  );
  assert.equal(jobs.a.words, "free");
  assert.equal(jobs.b.words, "you hear 446.03125 on it");
  assert.equal(jobs.b.hearing, "you hear 446.03125 on it");
  // still free to move and to keep with: the ear goes on where its window still holds it
  assert.deepEqual([jobs.b.free, jobs.b.movable], [true, true]);
  const busy = jobOf(
    rx("b", [{ id: "s1", name: "Example FM", mhz: 92.4, running: true }]),
    () => false,
    null,
    false,
    false,
    one.words,
  );
  assert.equal(busy.words, "writing Example FM · you hear 446.03125 on it");
  assert.equal(busy.free, false);
  assert.match(src("radio/Screen.tsx"), /job\.free && !job\.hearing\s+\? "off"\s+: "on"/);
  assert.match(src("radio/Lane.tsx"), /p\.job\.hearing \?\? ""/);
  assert.match(src("radio/List.tsx"), /rides=\{earRides\(ear\.m\.ear, v\.bands\)\}/);
});

test("a running watch in the narrow list is under Watching, with Stop watching, not among kept channels", () => {
  const pmr = {
    id: "w1",
    name: "Walkie-talkies",
    device: "b",
    watch: "pmr446",
    privacy: "private",
    running: true,
  };
  assert.deepEqual(C.watchRowWords(pmr, [PMR], POLICIES), {
    title: "Walkie-talkies",
    line: "B is watching it",
    sub: "What's said shows live in Read and isn't kept.",
  });
  const air = {
    id: "w2",
    name: "Aircraft 126.366–128.625",
    device: "c",
    watch: [126.366, 128.625],
    privacy: "utility",
    running: true,
  };
  assert.deepEqual(C.watchRowWords(air, [AIR], POLICIES), {
    title: "Aircraft 126.366–128.625 MHz",
    line: "C is watching it",
    sub: "Whatever is said on its channels is written down, with its channel, and kept 3 days.",
  });
  const l = src("radio/List.tsx");
  assert.match(l, /kept\s*\.filter\(\(k\) => k\.watch == null\)/);
  assert.match(l, /<Section title="Watching" id="rd-sv-watching">/);
  assert.match(l, /act: \{ text: "Stop watching", label: `Stop watching \$\{r\.title\}`/);
  assert.match(l, /watches=\{watches\.filter\(\(w\) => w\.running\)\}/);
  assert.match(l, /<Section title="Your channels" count=\{keptRows\.length\}>/);
});

test("the narrow list says once, at its end, what only a wider window has", () => {
  const l = src("radio/List.tsx");
  assert.match(
    l,
    /const WIDER = "In a wider window: the map, Hear whoever talks and Watch a band\.";/,
  );
  assert.equal((l.match(/\{WIDER\}/g) || []).length, 1);
  // after the last section
  assert.ok(l.indexOf("{WIDER}") > l.indexOf('<Section title="Heard lately">'));
});

test("nothing on the Radio page leads to the old pages", () => {
  for (const f of [
    "radio/Panel.tsx",
    "radio/List.tsx",
    "radio/CaughtList.tsx",
    "radio/caught.ts",
    "radio/BandActs.tsx",
    "radio/WatchPanel.tsx",
    "radio/scan.ts",
    "radio/Hear.tsx",
    "radio/Screen.tsx",
    "components/NowPlaying.tsx",
    "components/playingBar.ts",
  ])
    assert.doesNotMatch(src(f), /#\/listen|#\/add\b|#\/add\//, f);
});

test("the page's ears ask /api/v1 for the whole airband in one request; the person's tick confirms the kind the refusal names, once, by its own call", async () => {
  const { ear } = await import("../src/radio/data.ts");
  const chs = C.bandChannels(AIR);
  assert.equal(chs.length, 2281);
  const req = {
    band: "airband",
    label: "Airband",
    freqs_mhz: chs,
    mode: "am",
    channel_khz: null,
    acknowledge: "utility",
    receiver: "c",
  };
  const ask = { freqs_mhz: chs, mode: "am", receiver: "c" };
  assert.ok(JSON.stringify(ask).length > 16_384); // more than a request's usual 16 KB
  const asked = [],
    was = globalThis.fetch;
  const answer = (status, body) => Response.json(body, { status });
  const serve = (script) => {
    asked.length = 0;
    globalThis.fetch = async (url, init) => {
      asked.push([init.method, String(url), init.body ? JSON.parse(init.body) : undefined]);
      return script.shift() ?? answer(500, {});
    };
  };
  const unconfirmed = () =>
    answer(409, {
      code: "acknowledge",
      error: "Confirm first.",
      privacy: "utility",
      says: "I may.",
    });
  try {
    serve([
      unconfirmed(),
      answer(200, { kind: "utility" }),
      answer(200, { ear: { ...SCAN, receiver: "c" } }),
    ]);
    assert.equal((await ear.scan(req)).receiver, "c");
    assert.deepEqual(asked, [
      ["POST", "/api/v1/radio/ear/scan", ask],
      ["POST", "/api/v1/radio/confirmations/utility/listen", undefined],
      ["POST", "/api/v1/radio/ear/scan", ask],
    ]);
    // without the tick, nothing is confirmed: the refusal is the band's, its sentence to tick
    serve([unconfirmed()]);
    await assert.rejects(ear.scan({ ...req, acknowledge: null }), (e) => e.code === "acknowledge");
    assert.equal(asked.length, 1);
    // confirmed, and still refused for that kind: no second confirmation, the refusal shows
    serve([unconfirmed(), answer(200, {}), unconfirmed()]);
    await assert.rejects(ear.scan(req), (e) => e.code === "acknowledge" && e.status === 409);
    assert.equal(asked.length, 3);
    // refused for another kind than the one ticked: thrown with that kind's own sentence, and
    // nothing confirmed (a tick confirms only the kind it was shown for)
    serve([
      answer(409, {
        code: "acknowledge",
        error: "Confirm first.",
        privacy: "private",
        says: "Mine.",
      }),
    ]);
    await assert.rejects(
      ear.scan(req),
      (e) => e.code === "acknowledge" && e.data.privacy === "private",
    );
    assert.deepEqual(asked, [["POST", "/api/v1/radio/ear/scan", ask]]);
  } finally {
    globalThis.fetch = was;
  }
});

test("hearing whoever talks says how many digital radio channels it left out", async () => {
  // the page names no kind of its own
  const two = "2 channels are left out: they would only sound like noise.";
  assert.equal(C.skippedDigitalWords(2), two);
  assert.equal(
    C.skippedDigitalWords(1),
    "One channel is left out: it would only sound like noise.",
  );
  assert.equal(C.skippedDigitalWords(0), null);
  assert.equal(C.skippedDigitalWords(null), null);
  assert.equal(earOf({ mhz: 446.00625, skipped_digital: 2 }).skipped_digital, 2);
  assert.equal(earOf({ mhz: 446.00625 }).skipped_digital, null);
  // drawn under the line of what it hears
  const { BandActs } = await page("radio/BandActs.tsx");
  const scan = { freqs_mhz: PMR.channels_mhz, mode: "nfm", holding_mhz: null };
  const e = earOf({
    mhz: 446.00625,
    mode: "nfm",
    receiver: "a",
    band: "pmr446",
    privacy: "private",
    skipped: 0,
    skipped_digital: 2,
    scan: { ...scan, locked_out_mhz: [], hits: {} },
  });
  const m = render(BandActs, {
    band: PMR,
    bands: [PMR],
    ear: earWith(e),
    receivers: [],
    jobs: {},
    policies: policiesOf(K.policies, confirmationsWith(["private"])),
    retention: null,
    onMove: async () => false,
    onSel: () => {},
    onChanged: () => {},
  });
  assert.ok(inside(m, "p", "rd-hint").map(text).includes(two));
});
