// Look around: where to look, a look's state at the head of the dial, what it found. The groups
// are keyed by id and named as the server names them; the words are the page's. Made-up names.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const L = await import("../src/radio/look.ts");
const { jobOf } = await import("../src/radio/words.ts");
const { K, rulesWith } = await import("./kindTable.mjs");
// the server's table by default: walkie-talkies quiet until listening to them is confirmed
const RULES = rulesWith();
const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
/** The found line as LookAround writes it: the lead, each group after its separator, a full
 * stop. */
const foundText = (f) => {
  const s = L.foundSeps(f);
  return `${s.lead}${f.parts.map((p, i) => s.before(i) + p.words).join("")}.`;
};

// as the radio view sends them, in its order (`open` and `asks_first` are retired: always true and
// false, kept by the server for pages made for an earlier version)
const GROUPS = [
  {
    id: "broadcast",
    name: "Radio stations",
    classes: ["broadcast"],
    open: true,
    asks_first: false,
  },
  { id: "aircraft", name: "Aircraft", classes: ["utility"], open: true, asks_first: false },
  { id: "ships", name: "Ships", classes: ["utility"], open: true, asks_first: false },
  { id: "amateur", name: "Amateur radio", classes: ["amateur"], open: true, asks_first: false },
  { id: "weather", name: "Weather", classes: ["utility"], open: true, asks_first: false },
  {
    id: "walkie-talkies",
    name: "Walkie-talkies and business radio",
    classes: ["private"],
    open: true,
    asks_first: false,
  },
  {
    id: "other",
    name: "Everything else",
    classes: ["private", "digital"],
    open: true,
    asks_first: false,
  },
];
const look = (o = {}) =>
  L.lookOf({
    phase: "looking",
    error: null,
    what: "Radio stations",
    looked: [],
    not_looked: [],
    started: 1700000000,
    seconds: 30,
    estimate_s: 240,
    swept: 0.2,
    runs_done: 1,
    runs_total: 3,
    runs: [],
    receivers: [],
    found: {},
    signals: [],
    spectra: [],
    gave_up: [],
    note: null,
    ...o,
  });

test("the found sentence for every group, weather included: names as sent, lower-cased where they read as words", () => {
  const say = (id, n) =>
    L.countWords(
      GROUPS.find((g) => g.id === id),
      n,
    );
  assert.equal(say("broadcast", 7), "7 radio stations");
  assert.equal(say("broadcast", 1), "1 radio station");
  assert.equal(say("aircraft", 2), "2 on Aircraft");
  assert.equal(say("ships", 3), "3 on Ships");
  assert.equal(say("amateur", 2), "2 on Amateur radio");
  assert.equal(say("weather", 1), "1 on Weather");
  assert.equal(say("walkie-talkies", 4), "4 on walkie-talkies and business radio");
  assert.equal(say("other", 5), "5 on everything else");
  // a renamed group is said with its new name
  assert.equal(L.countWords({ id: "ships", name: "Boats" }, 3), "3 on Boats");
});

test("Found N: the view's order, nothing for a group with none, null when the look found nothing", () => {
  const l = look({ phase: "done", found: { ships: 3, broadcast: 7, amateur: 2, aircraft: 0 } });
  assert.deepEqual(L.foundWords(l, GROUPS), {
    total: 12,
    parts: [
      { id: "broadcast", words: "7 radio stations" },
      { id: "ships", words: "3 on Ships" },
      { id: "amateur", words: "2 on Amateur radio" },
    ],
  });
  assert.equal(L.foundWords(look({ phase: "done", found: { broadcast: 0 } }), GROUPS), null);
  // one group found everything: the total would only repeat it
  assert.equal(
    foundText(L.foundWords(look({ phase: "done", found: { broadcast: 6 } }), GROUPS)),
    "Found 6 radio stations.",
  );
  assert.equal(
    foundText(L.foundWords(look({ phase: "done", found: { broadcast: 1 } }), GROUPS)),
    "Found 1 radio station.",
  );
  assert.equal(
    foundText(L.foundWords(look({ phase: "done", found: { ships: 3 } }), GROUPS)),
    "Found 3 on Ships.",
  );
  assert.equal(
    foundText(L.foundWords(look({ phase: "done", found: { broadcast: 7, ships: 3 } }), GROUPS)),
    "Found 10: 7 radio stations and 3 on Ships.",
  );
  assert.equal(
    foundText(L.foundWords(l, GROUPS)),
    "Found 12: 7 radio stations, 3 on Ships and 2 on Amateur radio.",
  );
  assert.equal(L.NOTHING_FOUND, "Found nothing this time.");
});

test("the looking state: who looks, or plainly what it waits for; no time where the server can't tell", () => {
  assert.equal(L.lookingWords(look({ phase: "waiting" })), "Waiting for a receiver to come free.");
  assert.equal(
    L.lookingWords(look({ receivers: [{ id: "c" }, { id: "b" }, { id: "b" }] })),
    "Looking around with B and C.",
  );
  assert.equal(L.lookingWords(look({ phase: "starting" })), "Starting to look around.");
  // every receiver the look holds, as the radio view says, not only the one sweeping now
  assert.equal(
    L.lookingWords(look({ receivers: [{ id: "b" }] }), ["c", "b"]),
    "Looking around with B and C.",
  );
  assert.equal(
    L.lookingWords(look({ phase: "waiting" }), ["c"]),
    "Waiting for a receiver to come free.",
  );
  // one being let go is on its way out: not named, though the radio view still holds it
  const going = look({
    receivers: [
      { id: "b", phase: "sweep" },
      { id: "c", phase: "letting_go", lo_mhz: null, hi_mhz: null, bands: [] },
    ],
  });
  assert.equal(L.lookingWords(going, ["b", "c"]), "Looking around with B.");
  assert.equal(
    L.lookingWords(
      look({
        receivers: [{ id: "c", phase: "letting_go", lo_mhz: null, hi_mhz: null, bands: [] }],
      }),
      ["c"],
    ),
    "Starting to look around.",
  );
  // a lane still showing the stretch it finished: that receiver is named too, as done with it
  assert.equal(
    L.lookingWords(going, ["b", "c"], ["c"]),
    "Looking around with B. C is done with its stretch.",
  );
  assert.equal(
    L.lookingWords(look({ receivers: [{ id: "c" }] }), [], ["b", "d"]),
    "Looking around with C. B and D are done with their stretches.",
  );
  assert.equal(
    L.lookingWords(look({ receivers: [{ id: "b" }] }), [], ["b"]),
    "Looking around with B.",
    "one sweeping its next stretch is looking",
  );
  assert.equal(L.lookingWords(look({ receivers: [] }), [], ["b"]), "B is done with its stretch.");
  assert.equal(L.aboutWords(null), null);
  // on the scale a person says it, never seconds to a decimal
  assert.equal(L.aboutWords(8), "A few seconds.");
  assert.equal(L.aboutWords(25.6), "About half a minute.");
  assert.equal(L.aboutWords(65), "About a minute.");
  assert.equal(L.aboutWords(88.7, "at_most"), "Up to about 1½ minutes.");
  assert.equal(L.aboutWords(150), "About 2½ minutes.");
  assert.equal(L.aboutWords(200), "About 3 minutes.");
  assert.equal(L.aboutWords(7000), "About 2 hours.");
  assert.equal(L.aboutWords(5600), "About 1½ hours.");
  // an upper bound says so; a server that doesn't say reads as about
  assert.equal(L.aboutWords(360, "at_most"), "Up to about 6 minutes.");
  assert.equal(L.aboutWords(240, "about"), "About 4 minutes.");
  assert.equal(L.aboutWords(10, "at_most"), "Up to a few seconds.");
  assert.equal(look({ left_kind: "soon" }).left_kind, null);
  assert.equal(look({ estimate_kind: "soon" }).estimate_kind, null);
});

test("the line under Look around for me: a time only when there is one, which receivers keep writing what", () => {
  const la = (o) =>
    L.lookAroundOf({
      groups: null,
      default: ["broadcast"],
      confirmed: [],
      looked: [],
      not_looked: [],
      refused: null,
      free: ["b", "c"],
      estimate_s: 240,
      ...o,
    });
  const writing = [
    { rx: "a", names: ["Example FM", "Sample Talk"] },
    { rx: "b", names: [] },
  ];
  assert.equal(
    L.startWords(la(), writing),
    "About 4 minutes with B and C. A keeps writing Example FM and Sample Talk. Your stations always get a receiver back.",
  );
  const none = L.startWords(la({ estimate_s: null }), writing);
  assert.match(none, /^With B and C\./);
  assert.doesNotMatch(none, /\d+ minute|About/);
  assert.match(
    L.startWords(la({ free: [], estimate_s: 240 }), writing),
    /^No receiver is free just now: it waits for one\./,
  );
  assert.match(
    L.startWords(la({ estimate_s: 360, estimate_kind: "at_most" }), writing),
    /^Up to about 6 minutes with B and C\./,
  );
  assert.doesNotMatch(L.startWords(la({ free: [], estimate_s: 240 }), writing), /minute/);
});

test("the look as the server gives it: unknown phases and blank notes come to nothing", () => {
  assert.equal(L.lookOf({ phase: "spinning" }), null);
  assert.equal(L.lookOf(null), null);
  const l = look({
    note: "  Stopped waiting: no receiver came free. Not looked at: Ships.  ",
    swept: 1.4,
  });
  assert.equal(l.note, "Stopped waiting: no receiver came free. Not looked at: Ships.");
  assert.equal(l.swept, 1);
  assert.equal(look({ note: "  " }).note, null);
  assert.equal(L.isLooking(look({ phase: "waiting" })), true);
  assert.equal(L.isLooking(look({ phase: "done", swept: 0.6 })), false);
});

test("the scale lights what was swept and what is being swept, never what is left out", () => {
  const runs = [
    { lo_mhz: 87.5, hi_mhz: 108, bands: ["fm"], state: "done", receiver: null },
    { lo_mhz: 144, hi_mhz: 146, bands: ["2m"], state: "sweeping", receiver: "b" },
    { lo_mhz: 156, hi_mhz: 163, bands: ["marine"], state: "waiting", receiver: null },
    { lo_mhz: 1200, hi_mhz: 1300, bands: ["x"], state: "left_out", receiver: null },
  ];
  assert.deepEqual(
    L.sweepOf(look({ runs })).map((s) => s.state),
    ["done", "now", "wait"],
  );
  assert.deepEqual(L.sweepOf(look({ runs, phase: "done" })), []);
});

test("each stretch in plain words, unswept its own; no stretch is withdrawn any more", () => {
  const r = (state, receiver = null) => ({ lo_mhz: 1, hi_mhz: 2, bands: [], state, receiver });
  assert.doesNotMatch(src("look.ts"), /withdrawn/);
  assert.equal(L.stretchWords(r("unswept")), "Not looked at: no receiver came free");
  assert.equal(L.stretchWords(r("sweeping", "c")), "Being swept by C");
  assert.equal(L.stretchWords(r("left_out")), "Left out: no receiver here reaches it");
  assert.equal(L.stretchWords(r("done")), "Done");
});

test("a band's line: here now, later, what it found; a quiet kind (walkie-talkies before the tick) is seen", () => {
  const runs = [
    { lo_mhz: 87.5, hi_mhz: 108, bands: ["fm"], state: "sweeping", receiver: "b" },
    { lo_mhz: 446, hi_mhz: 446.2, bands: ["pmr"], state: "waiting", receiver: null },
  ];
  const signals = [
    { freq_hz: 92400000, mhz: 92.4, band: "fm", spur: false, privacy: "broadcast" },
    { freq_hz: 96000000, mhz: 96, band: "fm", spur: true, privacy: "broadcast" },
  ];
  const at = () => "14:10";
  assert.equal(
    L.bandLookLine(look({ runs, signals }), { id: "fm", privacy: "broadcast" }, at, RULES),
    "The look is here now: 1 found so far.",
  );
  assert.equal(
    L.bandLookLine(look({ runs, signals }), { id: "pmr", privacy: "private" }, at, RULES),
    "The look comes here later.",
  );
  assert.equal(
    L.bandLookLine(look({ runs, signals }), { id: "air", privacy: "utility" }, at, RULES),
    null,
  );
  const ended = look({
    phase: "done",
    runs: runs.map((r) => ({ ...r, state: "done" })),
    signals: [
      ...signals,
      { freq_hz: 446006250, mhz: 446.00625, band: "pmr", spur: false, privacy: "private" },
    ],
  });
  assert.equal(
    L.bandLookLine(ended, { id: "fm", privacy: "broadcast" }, at, RULES),
    "1 found by the look at 14:10.",
  );
  assert.equal(
    L.bandLookLine(ended, { id: "pmr", privacy: "private" }, at, RULES),
    "1 seen by the look at 14:10.",
  );
  assert.doesNotMatch(
    L.bandLookLine(ended, { id: "pmr", privacy: "private" }, at, RULES),
    /heard|found/,
  );
  // once listening to them is confirmed, they are found as any other, and digital finds always are
  assert.equal(
    L.bandLookLine(ended, { id: "pmr", privacy: "private" }, at, rulesWith(["private"])),
    "1 found by the look at 14:10.",
  );
  const dab = look({
    phase: "done",
    runs: [{ lo_mhz: 174, hi_mhz: 240, bands: ["dab"], state: "done", receiver: "b" }],
    signals: [{ freq_hz: 211648000, mhz: 211.648, band: "dab", spur: false, privacy: "digital" }],
  });
  assert.equal(
    L.bandLookLine(dab, { id: "dab", privacy: "digital" }, at, RULES),
    "1 found by the look at 14:10.",
  );
  // a stretch handed on to another receiver doesn't count: done there is done
  const handed = look({
    runs: [
      { ...runs[0], state: "handed_on" },
      { ...runs[0], state: "done", receiver: "a" },
    ],
    signals,
  });
  assert.equal(
    L.bandLookLine(handed, { id: "fm", privacy: "broadcast" }, at, RULES),
    "1 found by this look.",
  );
});

test("choosing where to look asks nothing: no tick, no confirmation kept or taken back there", () => {
  // the groups as the page reads them: the retired fields left behind
  assert.deepEqual(
    L.groupsOf(GROUPS).find((g) => g.id === "other"),
    { id: "other", name: "Everything else", classes: ["private", "digital"] },
  );
  const la = L.lookAroundOf({
    groups: ["aircraft"],
    default: ["broadcast"],
    confirmed: [],
    looked: [],
    not_looked: [],
    refused: null,
    free: [],
  });
  assert.equal("confirmed" in la, false);
  for (const gone of ["askedClass", "ackLines", "withdrawnWords", "kindName", "ASKS_FIRST_NOTE"])
    assert.equal(gone in L, false, gone);
  const chooser = src("LookAround.tsx"),
    data = src("data.ts");
  assert.doesNotMatch(chooser, /asks first|asks_first|<Check |withdraw|Not now|acknowledge/i);
  // that a look asks nothing is said once, in Look around's note (help/notes.ts), not on the page too
  assert.equal("ASKS_NOTHING_NOTE" in L, false);
  assert.doesNotMatch(chooser, /rd-la-note/);
  // the look-around confirmation's route is gone from the server: nothing calls it
  assert.doesNotMatch(data, /look_around\/confirmed|withdrawLook|chooseLook/);
  // Look around for me with nothing chosen points at the groups; else it starts
  assert.match(chooser, /const press = \(\) => \(none \? told\.tell\(WHERE_ID\) : start\(\)\);/);
});

test("a receiver a look holds is looking around, and isn't moved", () => {
  const rx = {
    id: "b",
    busy_code: "scan",
    held_elsewhere: null,
    scanning: false,
    stations: [],
    looking: true,
  };
  const j = jobOf(rx, () => false);
  assert.equal(j.words, "looking around");
  assert.equal(j.movable, false);
  assert.equal(jobOf({ ...rx, looking: false }, () => false).words, "scanning");
});

test("the page: the server's note as it is, Stop beside the state, no tick given for the person, groups as sent", () => {
  const la = src("LookAround.tsx");
  assert.match(la, /const note = look\.note && look\.note !== words \? look\.note : null;/);
  assert.match(
    la,
    /<b>\{words\}<\/b>\s*\{counts &&\s+\(?\s*<>(?:\s+|\s*\{" "\}\s*)· <span className="rd-lh-n">\{counts\}<\/span>\s*<\/>\s*\)?\s*\}\s*\{left && <> · \{left\}<\/>\}\s*\{where && <> · \{where\}<\/>\}\s*\{note && <> · \{note\}<\/>\}/,
  );
  assert.match(
    la,
    /icon="stop"[\s\S]{0,300}?\}\}\s*>\s*Stop<span className="sr-only"> looking around<\/span>/,
  );
  assert.match(la, /groups\.map\(\(g\) =>/);
  assert.match(la, /<b>\{g\.name\}<\/b>/);
  assert.doesNotMatch(la, /spinner|%/);
  assert.doesNotMatch(la, /encrypt/i);
  // a look never opens anything by itself: the chooser opens from its link, finds from a press
  assert.doesNotMatch(src("Screen.tsx"), /go\(LOOK_HASH\)|location\.hash = LOOK_HASH/);
});

test("what Find's scan said, now the look's: each finished stretch's spectrum, what it found, the advice and the region", () => {
  const sp = { start_mhz: 87.5, stop_mhz: 108, db: [-40, -20, -38], warnings: [] };
  const runs = [
    { lo_mhz: 87.5, hi_mhz: 108, bands: ["fm"], state: "done", receiver: "c" },
    { lo_mhz: 446, hi_mhz: 446.2, bands: ["pmr446"], state: "done", receiver: "b" },
    { lo_mhz: 156, hi_mhz: 162, bands: ["marine"], state: "sweeping", receiver: "b" },
  ];
  const signals = [
    {
      freq_hz: 95e6,
      mhz: 95,
      snr_db: 30,
      band: "fm",
      label: "FM broadcast",
      mode: "wfm",
      privacy: "broadcast",
      spur: false,
    },
    {
      freq_hz: 96e6,
      mhz: 96,
      snr_db: 9,
      band: "fm",
      label: "FM broadcast",
      mode: "wfm",
      privacy: "broadcast",
      spur: true,
    },
    {
      freq_hz: 446.05e6,
      mhz: 446.05,
      snr_db: 12,
      band: "pmr446",
      label: "PMR446, channel 4",
      mode: "nfm",
      privacy: "private",
      spur: false,
    },
  ];
  const l = look({ phase: "done", runs, signals, spectra: [sp, { start_mhz: 446 }, null] });
  // aligned with the runs; one that isn't a whole spectrum comes to nothing
  assert.deepEqual(
    l.spectra.map((s) => s && s.db.length),
    [3, null, null],
  );
  assert.equal(look({ spectra: undefined }).spectra.length, 0);
  // its own spurs left out; a quiet kind seen, never found; nothing said of a stretch not done
  assert.equal(L.stretchFound(l, runs[0], RULES), "1 found");
  assert.equal(L.stretchFound(l, runs[1], RULES), "1 seen");
  assert.equal(L.stretchFound(l, runs[2], RULES), null);
  assert.equal(
    L.stretchFound(look({ phase: "done", runs, signals: [] }), runs[0], RULES),
    "nothing found",
  );
  assert.deepEqual(L.sweptWith(l), ["b", "c"]);
  // nothing on radio stations points at the antenna; quiet bands are only quiet
  assert.equal(L.nothingAdvice(["c"], ["broadcast"]), "Check C's antenna and cable.");
  assert.equal(
    L.nothingAdvice(["b", "c"], ["broadcast", "amateur"]),
    "Check each receiver's antenna and cable.",
  );
  assert.equal(
    L.nothingAdvice(["b"], ["amateur"]),
    null,
    "quiet bands are quiet: Look around's note says so",
  );
  assert.equal(
    L.regionWords("cept", "locale"),
    "band plan for Europe (CEPT), from this Mac's region.",
  );
  assert.equal(L.regionWords("2", "page"), "band plan for the Americas (Region 2).");
  assert.equal(L.regionWords("", "page"), null);
});

test("the head: advice only when a look that swept found nothing, never after Stop; the spectrum behind each stretch's own fold", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../src/radio/LookAround.tsx", import.meta.url), "utf8");
  assert.match(src, /const after = ended \? endedAdvice\(ended, !!found\) : null;/);
  assert.deepEqual(
    L.endedAdvice(
      look({ phase: "error", error: "cancelled", runs_done: 2, looked: ["broadcast"] }),
      false,
    ),
    { advice: null, setup: false },
  );
  assert.deepEqual(
    L.endedAdvice(look({ phase: "done", runs_done: 0, looked: ["broadcast"] }), false),
    { advice: null, setup: false },
  );
  // as soon as it is swept, done or not (the server's spectrum is provisional until then)
  assert.match(src, /const sp = look\.spectra\[i\] \?\? null/);
  assert.match(src, /<details className="rd-lh-spec">/);
  const sp = readFileSync(new URL("../src/radio/Spectrum.tsx", import.meta.url), "utf8");
  // drawn again only when what it shows changes; tokens, never colours of its own
  assert.match(sp, /\}, \[a, b, db, lo, hi, shown, at\]\);/);
  assert.doesNotMatch(sp, /#[0-9a-f]{3,6}\b(?!")/i);
  assert.doesNotMatch(sp, /setInterval|requestAnimationFrame/);
});

test("a stretch or receiver without edges breaks nothing: not listed, lit or counted", () => {
  const l = L.lookOf({
    phase: "looking",
    runs: [
      { lo_mhz: null, hi_mhz: null, bands: [], state: "done", receiver: "c" },
      { lo_mhz: 88, hi_mhz: 90, bands: ["fm"], state: "sweeping", receiver: "b" },
    ],
    receivers: [{ id: "c", phase: "letting_go", lo_mhz: null, hi_mhz: null, bands: null }],
    signals: [
      { freq_hz: 89e6, mhz: 89, snr_db: 20, privacy: "broadcast", band: "fm", spur: false },
    ],
  });
  assert.equal(l.runs[0].lo_mhz, null);
  assert.equal(L.hasEdges(l.runs[0]), false);
  assert.equal(L.hasEdges(l.runs[1]), true);
  assert.equal(L.stretchFound(l, l.runs[0]), null);
  assert.deepEqual(L.sweepOf(l), [{ lo: 88, hi: 90, state: "now" }]);
  assert.deepEqual(l.receivers[0].bands, []);
});

// ---- a receiver that heard nothing on radio stations (heard_nothing) ----

const FM_B = { lo_mhz: 87.4, hi_mhz: 108.1, bands: ["fm"], state: "done", receiver: "b" };
const FM_A = { lo_mhz: 87.4, hi_mhz: 108.1, bands: ["fm"], state: "done", receiver: "a" };
const NOTE_B =
  "Receiver B heard nothing on FM radio, where stations are always on: check its antenna. A looked there instead.";

test("heard_nothing is read like the other lists: absent, none; sorted, once each", () => {
  assert.deepEqual(look().heard_nothing, []);
  assert.deepEqual(look({ heard_nothing: null }).heard_nothing, []);
  assert.deepEqual(look({ heard_nothing: ["c", "b", 3, "b"] }).heard_nothing, ["b", "c"]);
});

test("found nothing, a receiver heard nothing: the note alone, no advice of the page's own, and the way to My setup", () => {
  const l = look({
    phase: "done",
    looked: ["broadcast"],
    runs: [FM_B, FM_A],
    runs_done: 2,
    heard_nothing: ["b"],
    note: NOTE_B,
  });
  assert.deepEqual(L.endedAdvice(l, false), { advice: null, setup: true });
  // every receiver empty: the same
  const all = look({
    phase: "done",
    looked: ["broadcast"],
    runs: [FM_B],
    runs_done: 1,
    heard_nothing: ["a", "b"],
    note: "No receiver heard anything on FM radio: check the antennas.",
  });
  assert.deepEqual(L.endedAdvice(all, false), { advice: null, setup: true });
  // stopped by the person: no advice, the way to My setup still where a receiver heard nothing
  assert.deepEqual(
    L.endedAdvice(
      look({ phase: "error", error: "cancelled", runs_done: 1, heard_nothing: ["b"] }),
      false,
    ),
    { advice: null, setup: true },
  );
});

test("found nothing, no receiver named: the page's own advice, as before", () => {
  const l = look({
    phase: "done",
    looked: ["broadcast"],
    runs: [FM_B],
    runs_done: 1,
    heard_nothing: [],
  });
  assert.deepEqual(L.endedAdvice(l, false), {
    advice: L.nothingAdvice(["b"], ["broadcast"]),
    setup: true,
  });
  const quiet = look({
    phase: "done",
    looked: ["amateur"],
    runs: [{ ...FM_B, bands: ["2m"] }],
    runs_done: 1,
  });
  assert.deepEqual(L.endedAdvice(quiet, false), {
    advice: L.nothingAdvice(["b"], ["amateur"]),
    setup: false,
  });
  assert.deepEqual(
    L.endedAdvice(look({ phase: "error", error: "cancelled", runs_done: 1 }), false),
    { advice: null, setup: false },
  );
  assert.deepEqual(
    L.endedAdvice(
      look({
        phase: "error",
        error: "The receiver went away.",
        runs_done: 1,
        heard_nothing: ["b"],
      }),
      false,
    ),
    { advice: null, setup: false },
  );
});

test("something found, a receiver heard nothing: the found line and the note, nothing more", () => {
  const l = look({
    phase: "done",
    looked: ["broadcast"],
    runs: [FM_B, FM_A],
    runs_done: 2,
    heard_nothing: ["b"],
    note: NOTE_B,
  });
  assert.deepEqual(L.endedAdvice(l, true), { advice: null, setup: false });
  const head = readFileSync(new URL("../src/radio/LookAround.tsx", import.meta.url), "utf8");
  // the note once, the advice only where the page has one, never both with heard_nothing
  assert.match(head, /\{ended\.note && <> \{ended\.note\}<\/>\}/);
  assert.match(head, /\{after\?\.advice && <> \{after\.advice\}<\/>\}/);
  assert.match(
    head,
    /\{after\?\.setup &&\s+\(?\s*<>(?:\s+|\s*\{" "\}\s*)<a className="rd-lh-a" href=\{SETUP_HASH\}>\s*Open My setup\s*<\/a>\s*<\/>\s*\)?\s*\}/,
  );
});

test("a stretch a receiver swept empty and another took again is listed as it ended", () => {
  const l = look({
    phase: "done",
    runs: [FM_B, { lo_mhz: 144, hi_mhz: 146, bands: ["2m"], state: "done", receiver: "c" }, FM_A],
    heard_nothing: ["b"],
  });
  assert.deepEqual(
    L.finalRuns(l).map(({ r, i }) => [r.receiver, i]),
    [
      ["c", 1],
      ["a", 2],
    ],
  );
  // nobody named: every stretch
  assert.equal(L.finalRuns({ ...l, heard_nothing: [] }).length, 3);
  // not taken again: B's own stays
  assert.deepEqual(
    L.finalRuns({ runs: [FM_B], heard_nothing: ["b"] }).map(({ i }) => i),
    [0],
  );
  // handed on with nobody named (the same little everywhere): only the kept one, the later
  const kept = { ...FM_B, receiver: "a", state: "done" };
  assert.deepEqual(
    L.finalRuns({ runs: [{ ...FM_B, state: "handed_on" }, kept], heard_nothing: [] }).map(
      ({ r, i }) => [r.receiver, i],
    ),
    [["a", 1]],
  );
  assert.equal(
    L.stretchWords({ ...FM_B, state: "handed_on" }),
    "Given to another receiver: B heard too little here",
  );
  assert.match(
    readFileSync(new URL("../src/radio/LookAround.tsx", import.meta.url), "utf8"),
    /\{finalRuns\(look\)\.map\(\(\{ r, i \}\) =>/,
  );
});

test("the look's heard nothing is said with the look's line only, not again under the lane", async () => {
  const W = await import("../src/radio/words.ts");
  assert.equal(W.heardNothingSentence, undefined);
  const lane = readFileSync(new URL("../src/radio/Lane.tsx", import.meta.url), "utf8"),
    screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(lane, /p\.heardNothing/);
  assert.doesNotMatch(screen, /heard_nothing/);
});

test("a finished scan says what the server warns of what it swept, in its words, and medium wave's guide its finds_note: scans offer no stations there yet", async () => {
  // bandplan.MW_FINDS, as a scan over medium wave gives it in its spectrum's warnings and the
  // band gives it as finds_note
  const said =
    "Scans don't offer stations on medium wave yet: go to one by its kHz and press Add as a station.";
  const line = "Medium wave: 4 signals in 31 s";
  assert.equal(L.scanDone(line, { spectrum: { warnings: [said] } }), `${line}. ${said}`);
  // no warnings, or none said: the line as it was
  assert.equal(L.scanDone(line, { spectrum: { warnings: [] } }), line);
  assert.equal(L.scanDone(line, { spectrum: null }), line);
  assert.equal(L.scanDone(line, {}), line);
  // the page keeps no sentence of its own for it, nor a list of where a look offers nothing
  const B = await import("../src/manage/bands.ts");
  assert.equal(B.MW_FINDS, undefined);
  assert.equal(B.MW_IDS, undefined);
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  for (const f of [
    "radio/guide.ts",
    "radio/look.ts",
    "radio/LookAround.tsx",
    "radio/BandGuide.tsx",
  ])
    assert.doesNotMatch(src(f), /doesn't offer stations/, f);
  assert.match(src("manage/Radio.tsx"), /text = scanDone\(text, job\);/);
  // the guide says the band's own finds_note, before any scan; null elsewhere
  const G = await import("../src/radio/guide.ts");
  const mw = { id: "mw", start_mhz: 0.531, stop_mhz: 1.602, privacy: "broadcast", tunable: true };
  assert.equal(G.guideOf({ ...mw, finds_note: said }, {}, null, []).finds, said);
  const sw = { ...mw, id: "sw-49m", start_mhz: 5.9, stop_mhz: 6.2, finds_note: null };
  assert.equal(G.guideOf(sw, {}, null, []).finds, null);
});

test("the walk: one receiver window by window after the quick pass, its window gliding there, its picture live, each find's rungs, what is left", () => {
  // as dev 6's server says it (made-up places)
  const walk = {
    windows_done: 1,
    windows_total: 10,
    expected_s: 53,
    left_s: 45.2,
    at: [
      {
        receiver: "c",
        center_mhz: 90.505,
        span_mhz: 2.28,
        since: 1796004280.5,
        finds: [{ mhz: 91.3, rung: 2, waits: "probing", last_seen: 1796004282.4 }, { mhz: "x" }],
      },
    ],
  };
  const l = look({
    phase: "walking",
    chosen: ["c"],
    walk,
    runs: [{ lo_mhz: 87.4, hi_mhz: 108.1, bands: ["fm"], state: "done", receiver: "c" }],
  });
  assert.ok(l, "a walking look is read, not dropped");
  assert.equal(L.isLooking(l), true);
  assert.deepEqual(l.chosen, ["c"]);
  assert.deepEqual(l.walk.at[0].finds, [
    { mhz: 91.3, rung: 2, waits: "probing", last_seen: 1796004282.4 },
  ]);
  assert.deepEqual(L.walkingAt(l), {
    c: { center_mhz: 90.505, n: 2, of: 10, finds: l.walk.at[0].finds },
  });
  assert.deepEqual(L.walkingAt(look()), {});
  assert.equal(look({ walk: null }).walk, null);
  assert.equal(look().chosen, null);
  // the page: every look walks; Look around with A alone is a look given A
  const data = src("data.ts");
  assert.match(
    data,
    /\{\s+groups,\s+rds: true,\s+walk: true,\s+\.\.\.\(receivers \? \{ receivers \} : \{\}\),?\s+\}/,
  );
  assert.match(
    data,
    /export async function lookAlone\(device: string, groups: string\[\]\): Promise<void> \{\s*await startLook\(groups, \[device\]\);/,
  );
  assert.doesNotMatch(data, /band: "look_around"/);
  // the walked receiver: its window where the walk has it, its own picture, not the quiet card
  const screen = src("Screen.tsx"),
    lane = src("Lane.tsx");
  assert.match(
    screen,
    /centres\[rx\.id\] = moves\[rx\.id\]\?\.c \?\? walks\[rx\.id\]\?\.center_mhz \?\? lc \?\? nowCentre\(rx\);/,
  );
  assert.match(
    screen,
    /if \(job\.words === "looking around"\)\s+return f\.looking === "walking" && !idle \? null : \{ title: "Looking around" \};/,
  );
  assert.match(lane, /· window \{p\.walk\.n\} of \{p\.walk\.of\}/);
  // its line, labels only: "Looking around with C · about 1 min left · Radio stations"
  assert.equal(L.leftLabel(l), "about 1 min left");
  assert.equal(
    L.leftLabel(look({ phase: "walking", walk: { ...walk, left_s: null } })),
    "takes about 1 min",
  );
  assert.equal(
    L.leftLabel(look({ phase: "walking", walk: { ...walk, left_s: 9 } })),
    "a few seconds left",
  );
  assert.equal(L.leftLabel(look({ left_s: 150, left_kind: "about" })), "about 3 min left");
  assert.equal(L.leftLabel(look({ left_s: 150, left_kind: "at_most" })), "up to 3 min left");
  assert.match(
    src("LookAround.tsx"),
    /lookingWords\(look, held, done\)\.replace\(\/\\\.\$\/, ""\)\.replace\(\/\\\. \/g, " · "\)/,
  );
  assert.match(
    lane,
    /\{\[1, 2, 3, 4\]\.map\(\(k\) =>\s+\(?\s*<i\s+key=\{k\}\s+className=\{k <= f\.rung \? "on" : k === f\.rung \+ 1 \? "next" : undefined\}\s+\/>\s*\)?\s*\)\}/,
  );
  // a stretch's spectrum folds out as soon as it is swept
  assert.match(src("LookAround.tsx"), /const sp = look\.spectra\[i\] \?\? null,\s+got/);
});
