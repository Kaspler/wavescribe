// A find's identification ladder on the Radio page (docs/RADIO.md#how-far-a-find-is-identified):
// the server's `ladder` read as it comes, the lane label from its few words, the other finds lately,
// and the find's panel (beside the map and on a phone) drawing only the server's words: its status,
// what to try, four rungs (a waiting one greyed), Add first and Stay here after a
// sweep, Ignore and its way back; the look's and the plan's rows in the server's few words.
// Frequencies and names are made up.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { laneNames } from "../src/radio/laneNames.ts";
import { findLabel, ladderOf, LATELY, lately, parseMarks } from "../src/radio/marks.ts";
import { stayLabel, stayTitle, stayWords } from "../src/radio/words.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const rung = (n, name, says, reason = null, words = null) => ({
  n,
  name,
  says,
  waits: says ? null : { reason, words },
});
const LAD = {
  status: { id: "seen", words: "Seen; not heard yet", try: null },
  rungs: [
    rung(1, "Where", "FM broadcast"),
    rung(2, "Shape", "Wide, as one pass saw it"),
    rung(3, "Sound", null, "needs_receiver", "Needs a receiver to stay here"),
    rung(4, "What it is", null, "not_yet", "Not yet"),
  ],
  rung: 2,
  name_from: null,
  swept: true,
  ignored: false,
  short: null,
};
const mark = (id, mhz, extra = {}, ladder = LAD) => ({
  id,
  freq_hz: Math.round(mhz * 1e6),
  kind: "wide",
  privacy: "broadcast",
  band: "fm",
  state: "here",
  rung: ladder?.rung,
  ladder,
  ignored: false,
  held_by: [],
  new: false,
  last_seen: 100,
  ...extra,
});

test("the ladder is read as the server sends it; what can't be read is left out", () => {
  const l = ladderOf(LAD);
  assert.deepEqual(l.status, { id: "seen", words: "Seen; not heard yet", try: null });
  assert.deepEqual(
    l.rungs.map((r) => [r.n, r.name, r.says, r.waits?.reason ?? null, r.waits?.words ?? null]),
    [
      [1, "Where", "FM broadcast", null, null],
      [2, "Shape", "Wide, as one pass saw it", null, null],
      [3, "Sound", null, "needs_receiver", "Needs a receiver to stay here"],
      [4, "What it is", null, "not_yet", "Not yet"],
    ],
  );
  assert.deepEqual(
    [l.rung, l.name_from, l.swept, l.ignored, l.short],
    [2, null, true, false, null],
  );
  // unknown: what to try comes with it; an unknown reason keeps its words
  const u = ladderOf({
    ...LAD,
    status: { id: "unknown", words: "Unknown, so far", try: "Stay longer." },
    rungs: [rung(4, "What it is", null, "later", "Not yet"), rung(1, "Where", "Somewhere")],
  });
  assert.equal(u.status.try, "Stay longer.");
  assert.deepEqual(
    u.rungs.map((r) => r.n),
    [1, 4],
    "in order",
  );
  assert.equal(u.rungs[1].waits.reason, null);
  // a rung with no words of its own, or a status without words, can't be shown
  assert.equal(
    ladderOf({ ...LAD, rungs: [{ n: 1, name: "Where", says: null, waits: null }] }).rungs.length,
    0,
  );
  assert.equal(ladderOf({ ...LAD, status: { id: "seen" } }), null);
  assert.equal(ladderOf(null), null);
  assert.equal(ladderOf({ ...LAD, name_from: "someone" }).name_from, null);
  // each mark carries its ladder and whether it is ignored
  const m = parseMarks({ marks: [mark(1, 98.3, { ignored: true })] }).marks[0];
  assert.equal(m.ladder.status.words, "Seen; not heard yet");
  assert.equal(m.ignored, true);
  assert.equal(
    parseMarks({ marks: [mark(2, 98.3, {}, null)] }).marks[0].ladder,
    null,
    "from a server that sends none",
  );
});

test("a lane says the frequency, then its few words; a name as it is", () => {
  assert.deepEqual(findLabel("98.3", { ...LAD, short: null }, null), {
    label: "98.3",
    named: false,
  });
  assert.deepEqual(findLabel("103.4", { ...LAD, short: "talk, French" }, null), {
    label: "103.4 · talk, French",
    named: false,
  });
  assert.deepEqual(findLabel("92.4", { ...LAD, short: "listening…" }, null), {
    label: "92.4 · listening…",
    named: false,
  });
  assert.deepEqual(findLabel("97.5", { ...LAD, short: "RIVER", name_from: "station" }, null), {
    label: "RIVER",
    named: true,
  });
  assert.deepEqual(findLabel("99.1", { ...LAD, short: "Kitchen", name_from: "you" }, null), {
    label: "Kitchen",
    named: true,
  });
  // the ladder's words win over a name the page had; without a ladder, as before
  assert.deepEqual(findLabel("98.3", LAD, "Old name"), { label: "98.3", named: false });
  assert.deepEqual(findLabel("98.3", null, "Old name"), { label: "Old name", named: true });
  const marks = parseMarks({
    marks: [
      mark(1, 97.5, {}, { ...LAD, short: "RIVER", name_from: "station" }),
      mark(2, 98.3, {}, { ...LAD, short: "voice" }),
    ],
  }).marks;
  const looks = Object.fromEntries(
    marks.map((m) => [
      m.id,
      {
        shape: "here",
        isNew: false,
        seenOnly: false,
        after: "",
        words: "",
        dot: "fill",
        fade: 1,
        dismiss: false,
        keep: true,
      },
    ]),
  );
  const names = laneNames(
    97,
    99,
    [
      {
        mhz: 98.7,
        band: "fm",
        privacy: "broadcast",
        name: null,
        ladder: { ...LAD, short: "music" },
      },
    ],
    [],
    marks,
    looks,
    { mhz: null, mark: null },
    (f) => f.toFixed(1),
  );
  assert.deepEqual(
    names.map((n) => [n.label, n.dim]),
    [
      ["RIVER", false],
      ["98.3 · voice", true],
      ["98.7 · music", true],
    ],
  );
});

test("the other finds lately: the latest seen, never this one, a ghost or one ignored; in the server's words", () => {
  const ms = parseMarks({
    marks: [
      mark(1, 97.5, { last_seen: 50 }, { ...LAD, short: "RIVER", name_from: "station" }),
      mark(2, 98.3, { last_seen: 90 }),
      mark(3, 99.0, { last_seen: 95, state: "ghost" }),
      mark(4, 100.2, { last_seen: 99, ignored: true }),
      mark(5, 101.1, { last_seen: 80 }, { ...LAD, short: "talk" }),
      mark(6, 102.0, { last_seen: 99 }, null),
    ],
  }).marks;
  const got = lately(ms, 2, (m) => m.mhz.toFixed(1));
  assert.deepEqual(
    got.map((x) => [x.id, x.f, x.words]),
    [
      [5, "101.1", "talk"],
      [1, "97.5", "RIVER"],
    ],
  );
  // its words: the ladder's few words, else where it is (its first rung)
  assert.equal(lately(ms, 1, (m) => String(m.mhz))[0].words, "FM broadcast");
  assert.equal(LATELY, 5);
  assert.equal(
    lately(
      Array.from({ length: 9 }, (_, i) => ms[1] && { ...ms[1], id: 10 + i }),
      null,
      () => "x",
    ).length,
    LATELY,
  );
});

test("the find's panel draws only the server's words, the same for every kind of radio", () => {
  const fl = src("radio/FindLadder.tsx"),
    panel = src("radio/Panel.tsx"),
    list = src("radio/List.tsx");
  // the chip, what to try, the four rungs, a waiting one greyed in its own words
  assert.match(fl, /<span className="rd-idst">\{lad\.status\.words\}<\/span>/);
  assert.match(
    fl,
    /\{lad\.status\.try && <p className="rd-hint rd-idtry">\{lad\.status\.try\}<\/p>\}/,
  );
  assert.match(
    fl,
    /<li key=\{r\.n\} className=\{r\.waits \? "waits" : undefined\} data-n=\{r\.n\}>\s*<b>\{r\.name\}<\/b>\s*<span>\{r\.says \?\? r\.waits\?\.words\}<\/span>/,
  );
  // no sentence of the page's own about a signal, and nothing set apart by its kind of radio
  for (const [f, s] of [
    ["FindLadder.tsx", fl],
    [
      "marks.ts ladder",
      src("radio/marks.ts").split("export function ladderOf")[1].split("function markOf")[0],
    ],
  ]) {
    assert.doesNotMatch(
      s,
      /Seen; not heard|still learning|Confirmed|Looks like|Unknown, so far|Listening…|Needs a receiver|Waits for your tick|broadcast station/,
      f,
    );
  }
  assert.doesNotMatch(fl, /privacy|seenOnly|digital|private/);
  // beside the map: the heading is the name only once the ladder says what it is; the ladder in
  // place of the page's own line about the signal
  assert.match(panel, /const lad = m\?\.ladder \?\? h\?\.ladder \?\? null;/);
  assert.match(
    panel,
    /const named =\s+!!lad && \(lad\.status\.id === "confirmed" \|\| lad\.status\.id === "looks_like"\) && !!name;/,
  );
  assert.match(
    panel,
    /const title =\s+k\?\.name \|\|\s+\(lad\s+\?\s+\(?named\s+\?\s+name!\s+:\s+"Found here"\)?\s+:/,
  );
  assert.match(
    panel,
    /\{lad \? <LadderRows lad=\{lad\} \/> : <p className="rd-what">\{what\}<\/p>\}/,
  );
  // Stay here: only after a sweep, not covered, below rung 4; a free receiver moves, nothing plays.
  // Staying shows only the shape: Keep is the main button where it is offered, Hear it beside it
  // (secondary), Stay here a quiet link under them; the one button only where neither is offered
  for (const [f, s] of [
    ["Panel", panel],
    ["List", list],
  ]) {
    assert.match(
      s,
      /const stay = !!lad\?\.swept && !cover && !k && (?:!look\?\.dismiss && )?\(lad\.rung \?\? 0\) < 4;/,
      f,
    );
    assert.match(s, /const shapeLink = stay && \(!!hv \|\| offer\);/, f);
    assert.match(
      s,
      /secondary=\{stay && offer\}\s+\/>\s*\)?\s*;/,
      `${f}: Hear it is secondary beside Keep after a sweep`,
    );
    assert.match(
      s,
      /<Button\s+variant=\{hv && !stay \? "secondary" : "primary"\}\s+icon="plus"/,
      `${f}: Keep is the main button after a sweep`,
    );
    assert.match(
      s,
      /\{stay && offer \?\s+\(?\s*<>\s*\{keepBtn\}\s*\{hearBtn\}\s*<\/>\s*\)?\s+:\s+\(?\s*<>\s*\{hearBtn\}\s*\{keepBtn\}\s*<\/>\s*\)?\s*\}/,
      `${f}: the main button first`,
    );
    assert.match(
      s,
      /\{stay && !shapeLink && \(\s*<Button\s+variant="secondary"\s+icon="pin"\s+data-act="stay"\s+busy=\{staying\}\s+onClick=\{stayHere\}\s+title=\{stayTitle\(lad!\.stay_teaches\)\}\s*>\s*\{stayLabel\(lad!\.stay_teaches\)\}\s*<\/Button>/,
      `${f}: the one button where neither is offered, its words from stay_teaches`,
    );
    assert.match(
      s,
      /\{shapeLink \? \(\s*<p className="rd-hint rd-stay">\s*<button\s+type="button"\s+className="rd-link"\s+data-act="stay"\s+aria-busy=\{staying \|\| undefined\}\s+onClick=\{\(\) => void \(staying \|\| stayHere\(\)\)\}\s+title=\{stayTitle\(lad!\.stay_teaches\)\}\s*>\s*\{stayLabel\(lad!\.stay_teaches\)\}\s*<\/button>\s*\{(?:facts\.)?free && <> · \{stayWords\((?:facts\.)?free\)\}<\/>\}/,
      `${f}: a quiet link with its line`,
    );
    assert.doesNotMatch(
      s,
      /Stay here to (?:learn more|see its shape)<|stay \? null : hv/,
      `${f}: Stay here's words are words.ts's`,
    );
    assert.match(s, /\{hv && tick && \(|\{asks &&\s+\(?\s*<ListenTick/, f);
    // staying only moves a receiver there (hooks.ts useStayHere): it plays nothing
    assert.match(s, /useStayHere\([^;]*\.onMove,/, `${f}: staying plays nothing`);
  }
  assert.match(
    panel,
    /useStayHere\(facts\.free, p\.mhz, p\.onMove, \(\) =>\s*told\.tell\("rd-freq-free"\)/,
  );
  assert.match(list, /useStayHere\(free, mhz, at\.onMove, \(\) => told\.tell\("rd-at-free"\)\)/);
  // Ignore: a quiet link to the route, with the way back; never for a kept station or a ghost
  assert.match(panel, /\{m && !k && !look\?\.dismiss && \(/);
  assert.match(
    panel,
    /data-act="ignore"\s+title="It stays on the scale, just not announced"\s+onClick=\{\(\) => void ignore\(true\)\}\s*>\s*Ignore\s*<\/button>/,
  );
  assert.match(panel, /<>\s*Ignored ·(?:\s+|\s*\{" "\}\s*)<button/);
  assert.match(
    panel,
    /data-act="unignore"\s+onClick=\{\(\) => void ignore\(false\)\}\s*>\s*Stop ignoring it\s*<\/button>/,
  );
  // the other finds lately, never a kept station's place; a click only shows
  assert.match(panel, /\{lad && !k && \(/);
  assert.match(panel, /onShow=\{\(id, mhz\) => p\.onSel\(\{ t: "mark", id, mhz \}\)\}/);
  // lanes and the heard list carry the ladder
  assert.match(src("radio/Screen.tsx"), /name: heardName\(h\),\s+ladder: h\.ladder,?\s+\}\)\);/);
});

test("Stay here says what it does; a heading the page focuses shows no ring; the band's rows take the ladder's words", () => {
  const panel = src("radio/Panel.tsx"),
    list = src("radio/List.tsx"),
    css = src("radio/radio.css");
  // nothing is written until a station is kept: Stay here says only that the receiver goes and stays
  assert.equal(stayWords("b"), "B goes there and stays.");
  // while it plays, the note that says it isn't kept moves to Add as a station's hover
  assert.match(
    panel,
    /\{offer && mark && mark\.note !== KEEP_PLAYING && <p className="rd-hint">\{mark\.note\}<\/p>\}\s*\{shapeLink \? \(/,
  );
  assert.match(
    panel,
    /\) :\s+\(?\s*stay && facts\.free && <p className="rd-hint">\{stayWords\(facts\.free\)\}<\/p>\s*\)?\s*\}/,
  );
  assert.match(
    list,
    /\{offer && mark && <p className="rd-hint">\{mark\.note\}<\/p>\}\s*\{shapeLink \? \(/,
  );
  assert.match(
    list,
    /\) :\s+\(?\s*stay && free && <p className="rd-hint">\{stayWords\(free\)\}<\/p>\s*\)?\s*\}/,
  );
  assert.match(
    src("radio/Hear.tsx"),
    /<Button\s+variant=\{p\.secondary \? "secondary" : "primary"\}\s+icon="speaker"\s+data-act="hear"/,
  );
  // the focus moves to the heading for a screen reader; no ring is drawn there
  assert.match(
    css,
    /\.rd-bhead h2\[tabindex="-1"\]:focus-visible,\s+\.rd-none-h\[tabindex="-1"\]:focus-visible,\s+\.rd-la-h\[tabindex="-1"\]:focus-visible,\s+\.rd-found-g h3\[tabindex="-1"\]:focus-visible \{\s+outline: none;\s+\}/,
  );
  assert.match(
    panel,
    /requestAnimationFrame\(\(\) =>\s+document\.querySelector<HTMLElement>\("\.rd-panel \.rd-bhead h2"\)\?\.focus\(\),?\s*\)/,
  );
  // What's here: a name, else the ladder's few words, else the frequency alone (its own column)
  assert.match(panel, /short: \(mark\?\.ladder \?\? h\.ladder\)\?\.short \?\? null/);
  assert.match(panel, /short: m\.ladder\?\.short \?\? null/);
  assert.match(
    panel,
    /\{\(nm \|\| h\.short\) &&\s+\(?\s*<span className=\{nm \? "rd-nm" : "rd-nm un"\}>\{nm \|\| h\.short\}<\/span>\s*\)?\s*\}/,
  );
  assert.doesNotMatch(panel, /"Unnamed station"\)?<\/span>|kindTitle\(h\.mark/);
});

test("a reason the page doesn't know keeps its words; the look's and the plan's rows take the server's few words", async () => {
  // needs_keeping, and any reason still to come: the words are shown, the reason only read
  const l = ladderOf({
    ...LAD,
    rungs: [
      rung(
        3,
        "Sound",
        null,
        "needs_keeping",
        "The receiver here can't listen to it by itself now: press Hear it to listen yourself, or free a receiver",
      ),
      rung(2, "Shape", null, "some_new_reason", "Later"),
    ],
  });
  assert.deepEqual(
    l.rungs.map((r) => [r.waits.reason, r.waits.words]),
    [
      [null, "Later"],
      [
        "needs_keeping",
        "The receiver here can't listen to it by itself now: press Hear it to listen yourself, or free a receiver",
      ],
    ],
  );
  for (const f of ["radio/Panel.tsx", "radio/List.tsx", "radio/FindLadder.tsx"])
    assert.doesNotMatch(src(f), /waits\??\.reason/, `${f} draws every reason's words alike`);
  // the look's finds and the plan's: a name, else the few words, else the frequency alone
  const { lookOf } = await import("../src/radio/look.ts");
  const look = lookOf({
    phase: "done",
    signals: [
      { freq_hz: 98300000, mhz: 98.3, snr_db: 20, privacy: "broadcast", short: "talk" },
      { freq_hz: 98500000, mhz: 98.5, snr_db: 20, privacy: "utility", short: null },
      { freq_hz: 98700000, mhz: 98.7, snr_db: 20, privacy: "broadcast", short: " " },
    ],
  });
  assert.deepEqual(
    look.signals.map((x) => x.short),
    ["talk", null, null],
  );
  const { planOf } = await import("../src/radio/plan.ts");
  const a = planOf({
    from: "look",
    found: {
      finds: [
        { id: "a1", mhz: 98.3, class: "broadcast", short: "music" },
        { id: "a2", mhz: 98.5, class: "broadcast" },
      ],
    },
    plan: { id: "p", words: "x", windows: [], choose: [], not: [], more: [] },
    capacity: {},
    words: "y",
  });
  assert.deepEqual(
    a.found.finds.map((x) => x.short),
    ["music", null],
  );
  assert.match(
    src("radio/LookAround.tsx"),
    /\{\(nm \|\| s\.short\) &&\s+\(?\s*<span className=\{nm \? "rd-nm" : "rd-nm un"\}>\{nm \?\? s\.short\}<\/span>\s*\)?\s*\}/,
  );
  assert.match(
    src("radio/PlanSheet.tsx"),
    /\{\(f\.name \|\| f\.short\) &&\s+\(?\s*<span className=\{f\.name \? "rd-plan-n" : "rd-plan-n un"\}>\{f\.name \?\? f\.short\}<\/span>\s*\)?\s*\}/,
  );
  for (const f of ["radio/LookAround.tsx", "radio/PlanSheet.tsx", "radio/Panel.tsx"])
    assert.doesNotMatch(src(f), /\?\? "Unnamed station"\}|kindTitle\(h\.mark/, f);
});

test("Stay here says what staying would learn, from the ladder's stay_teaches; rung 3's new reasons come as they are", () => {
  assert.equal(ladderOf({ ...LAD, stay_teaches: "name" }).stay_teaches, "name");
  assert.equal(ladderOf({ ...LAD, stay_teaches: "voice" }).stay_teaches, "voice");
  assert.equal(ladderOf(LAD).stay_teaches, "shape", "an older server: only its shape");
  assert.equal(ladderOf({ ...LAD, stay_teaches: "smell" }).stay_teaches, "shape");
  for (const t of ["name", "sound", "voice"]) {
    assert.equal(stayLabel(t), "Stay here to learn more");
    assert.match(stayTitle(t), /listens for a moment, nothing plays$/);
  }
  assert.equal(stayLabel("shape"), "Stay here to see its shape");
  assert.match(stayTitle("shape"), /it shows the shape, nothing plays$/);
  assert.equal(stayWords("b"), "B goes there and stays.", "its line stays");
  // probing, next and quiet: their reason and the server's words, nothing branches on them
  const said = [
    ["probing", "Listening for a moment…"],
    ["next", "A receiver here listens to it for a moment soon"],
    [
      "quiet",
      "Nothing heard while a receiver listened for a moment; it listens again now and then",
    ],
  ];
  for (const [reason, words] of said) {
    const l = ladderOf({ ...LAD, rungs: [rung(3, "Sound", null, reason, words)] });
    assert.deepEqual(l.rungs[0].waits, { reason, words });
  }
});

const SAYS_FR = "Sounds like French. Add it as a station in French?";
const ASKS = "Speech heard. Which language is spoken?";
const speaking = (offer) => ({
  ...LAD,
  status: { id: "learning", words: "Heard; still learning", try: null },
  offer,
});

test("a find that speaks offers itself in the server's words, never added by itself", async () => {
  assert.deepEqual(ladderOf(speaking({ language: "fr", words: SAYS_FR })).offer, {
    language: "fr",
    words: SAYS_FR,
  });
  assert.deepEqual(ladderOf(speaking({ language: null, words: ASKS })).offer, {
    language: null,
    words: ASKS,
  });
  assert.equal(ladderOf(speaking({ language: "fr" })).offer, null, "no words: nothing to say");
  assert.equal(ladderOf(LAD).offer, null, "an older server: no offer");
  const { buttons, selected, inside, text } = await import("./radioDrawn.mjs");
  const lad = speaking({ language: "fr", words: SAYS_FR });
  const [m] = parseMarks({
    marks: [mark(1, 6.1, { band: "sw-49m", kind: "narrow", width_hz: 9000 }, lad)],
  }).marks;
  const at = selected({ t: "mark", id: 1, mhz: 6.1 }, [], undefined, { marks: [m], looks: {} });
  assert.deepEqual(inside(at, "p", "rd-offer").map(text), [SAYS_FR]);
  assert.ok(buttons(at).includes("Add as a station…"), "Add is the one act it offers");
  assert.ok(buttons(at).includes("Listen for a moment"));
  // added already: no offer, and nothing to listen for
  const kept = selected({ t: "mark", id: 1, mhz: 6.1 }, [], undefined, {
    marks: [m],
    looks: {},
    kept: [{ id: "six", name: "Six", kind: "sdr", running: true, privacy: "broadcast" }],
    keptMhz: { six: 6.1 },
  });
  assert.deepEqual(inside(kept, "p", "rd-offer"), []);
  assert.ok(!buttons(kept).includes("Listen for a moment"));
});

test("Add from an offer goes through Keep with its language, or asks which", async () => {
  const { asOffered } = await import("../src/radio/keepMark.ts");
  const mk = { mhz: 6.1, mode: "am", privacy: "broadcast", band: "49 m" };
  assert.equal(asOffered(mk, { language: "fr", words: SAYS_FR }).language, "fr");
  assert.equal(asOffered(mk, { language: null, words: ASKS }).language, "", "asked in Keep");
  assert.equal(asOffered(mk, null), mk, "no offer: Keep as it was");
});
