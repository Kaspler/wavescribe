// Hear it in the narrow list (a phone, or a narrow window on the Mac itself): the panel's own
// Hear, with the same tick, words and "Move C there", worked out in one place for both; a reader
// on another machine still gets no control. And on a phone, a receiver's row opens to its
// close-up.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { elements, page, render, text } from "./render.mjs";

const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
const list = src("List.tsx"),
  panel = src("Panel.tsx"),
  hear = src("Hear.tsx");
const part = (s, from, to) =>
  s.slice(s.indexOf(from), to ? s.indexOf(to, s.indexOf(from)) : undefined);

test("the panel and the list offer Hear it from one rule: a fact in its place, the tick where its kind or the server asks, any free receiver offered", () => {
  const rule = part(hear, "export function hearHere(", "\n}\n");
  assert.match(rule, /hearRule\(o\.cls, o\.policies\)/);
  assert.match(rule, /o\.ear\.m\.missing === false/);
  assert.match(
    rule,
    /r\?\.code === "acknowledge" && sameMhz\(r\.mhz, o\.mhz\) \?\s+\(?\s*r\.says \?\? null\s*\)?\s+: null/,
  );
  assert.match(
    rule,
    /const tick = on \?\s+\(?\s*theirs \? asked : \(rule\.tick \?\? asked\)\s*\)?\s+: null;/,
  );
  assert.match(rule, /jobs\[rx\.id\]\?\.free \|\| o\.jobs\[rx\.id\]\?\.movable/);
  for (const [name, s] of [
    ["panel", panel],
    ["list", list],
  ]) {
    assert.match(s, /hearHere\(\{/, name);
    assert.doesNotMatch(s, /\bhearRule\(/, `${name} has no rule of its own`);
    // never greyed out for the tick or a free receiver: pressed, it points at what it needs
    assert.match(
      s,
      /<HearButton\s+\{\.\.\.hp\}\s+view=\{hv\}\s+onBlocked=\{\(w\) => told\.tell\(w === "tick" \? "rd-[a-z]+-tick" : "rd-[a-z]+-free"\)\}\s+secondary=\{stay && offer\}\s+\/>/,
      name,
    );
    assert.match(s, /<HearLines \{\.\.\.hp\} view=\{hv\} onMove=/, name);
    // the same tick, the server's sentence as hearHere gives it, never the page's own, with the
    // kind's warning beside it; ticked only for that sentence
    assert.match(
      s,
      /<ListenTick\s+id="rd-[a-z]+-tick"\s+says=\{(asks|tick)\}\s+warning=\{warning\}\s+checked=\{ticked === \1\}\s+onChange=\{\(on\) => setTicked\(on \? \1 : null\)\}\s+told=\{told\}\s+\/>/,
      name,
    );
    // where a fact rules hearing and adding out, it is said in their place: no dead button
    assert.match(s, /<p className="rd-fact">\{fact\}<\/p>/, name);
    assert.doesNotMatch(s, /I may receive/, name);
  }
});

test("only the list on the Mac itself hears and moves: the ear's watcher once, the move's line in the move's own words; the reader's list has none of it", () => {
  const local = part(list, "function LocalList()", "\nfunction LocalRows("),
    remote = part(list, "function RemoteList()");
  assert.match(local, /const ear = useEar\(\);/);
  assert.equal(local.match(/\{ear\.watch\}/g)?.length, 1);
  assert.match(local, /moveReceiver\(rx, c\)/);
  assert.match(local, /barText\(movedBar\(r, \{ live: liveOf \}\)\)/);
  assert.match(local, /barText\(\s*refusedBar\(\s*rx,\s+c,\s+/);
  // its own move isn't told as a cover going back by itself
  assert.match(
    local,
    /useCoverReturns\(\s*v\?\.receivers,\s+\(id\) => Date\.now\(\) - \(own\.current\[id\] \?\? 0\) < OWN_MOVE_MS,?\s*\)/,
  );
  for (const word of ["useEar", "GoTo", "HearButton", "moveReceiver", "AtSection"])
    assert.doesNotMatch(remote, new RegExp(word), word);
  assert.doesNotMatch(part(list, "function RemoteRows("), /HearButton|moveReceiver|onMove/);
});

test("a frequency gone to has its own tick: the list's section is keyed by the frequency", () => {
  assert.match(list, /<AtSection\s+key=\{at\.mhz\}\s+/);
  assert.match(
    part(list, "function AtSection("),
    /const \[ticked, setTicked\] = useState<string \| null>\(null\);/,
  );
});

// A close-up on a phone: no waterfall and no scale, so a receiver's row opens to its band.
const B49 = {
  id: "sw-49m",
  name: "49 m",
  start_mhz: 5.9,
  stop_mhz: 6.2,
  tunable: true,
  mode: "am",
};
const B41 = {
  id: "sw-41m",
  name: "41 m",
  start_mhz: 7.2,
  stop_mhz: 7.45,
  tunable: true,
  mode: "am",
};
const RXA = { id: "a", span_mhz: [5.2, 7.6] };

test("on a phone a receiver's row opens to its band, or its whole window", async () => {
  const { phoneCloseup } = await import("../src/radio/phoneSignals.ts");
  const c = phoneCloseup(RXA, [B49, B41], "sw-49m");
  assert.deepEqual([c.rx, c.band, c.shown], ["a", "sw-49m", { lo: 5.9, hi: 6.2 }]);
  const whole = phoneCloseup(RXA, [B49, B41], null);
  assert.deepEqual(
    [whole.band, whole.shown, whole.asked],
    [null, { lo: 5.2, hi: 7.6 }, { lo: 5.2, hi: 7.6 }],
  );
  assert.equal(phoneCloseup({ ...RXA, state: "set_aside" }, [B49], null), null);
  // the row is a button that says whether it is open, its close-up under it once it is
  const { Rows } = await page("radio/listRows.tsx");
  const row = (on) => ({
    key: "a",
    title: "A · Shortwave 49 m · free",
    open: { on, toggle() {}, body: "BODY" },
  });
  const [shut] = elements(render(Rows, { rows: [row(false)], empty: "" }), "button");
  assert.equal(shut["aria-expanded"], "false");
  assert.doesNotMatch(render(Rows, { rows: [row(false)], empty: "" }), /BODY/);
  assert.match(render(Rows, { rows: [row(true)], empty: "" }), /BODY/);
});

test("a phone's close-up is headed by what it shows, with a chip for each band in the window", async () => {
  const { PhoneClose } = await page("radio/PhoneClose.tsx");
  const d = { receivers: [], bands: [B49, B41], policies: {}, kept: [] };
  const m = render(PhoneClose, { rx: RXA, d });
  assert.match(text(m), /A\s*Shortwave 49 m\s*5900–6200 kHz/);
  assert.deepEqual(
    elements(m, "button").map((b) => b["aria-pressed"]),
    ["false", "true", "false"],
  );
  assert.match(text(m), /Whole window\s*Shortwave 49 m\s*Shortwave 41 m/);
});

test("a phone's close-up draws its newest fine row as a strip, its steps in kHz under it", async () => {
  const { stripLine, stripTicks } = await import("../src/radio/phoneSignals.ts");
  const part = { lo: 5.9, hi: 6.2 };
  const row = { t: 1, centre: 6.05, lo: 5.9, hi: 6.2, level: Uint8Array.from([0, 200, 0, 100]) };
  // left to right from the quietest at the foot to the loudest near the top; no row, no line
  const d = stripLine(row, part, 8, 40);
  assert.match(d, /^M0 38(L\d+ [\d.]+)+$/);
  assert.ok(
    d.split("L").some((p) => / 4$/.test(p)),
    d,
  );
  assert.equal(stripLine(null, part, 8, 40), null);
  // the close-up's ticks laid across: a label at most every 48 px
  const ticks = [5.9, 5.925, 5.95, 5.975, 6.0].map((mhz, i) => ({
    mhz,
    y: 360 - i * 30,
    label: String(Math.round(mhz * 1000)),
    on: false,
  }));
  assert.deepEqual(
    stripTicks(ticks, 360).map((t) => [t.x, t.label]),
    [
      [0, "5900"],
      [30, null],
      [60, "5950"],
      [90, null],
      [120, "6000"],
    ],
  );
  const { PhoneStrip } = await page("radio/PhoneClose.tsx");
  const m = render(PhoneStrip, { row, part, ticks, ear: 5.95 });
  assert.equal(elements(m, "path").length, 1);
  assert.match(text(m), /5900\s*5950\s*6000/);
  // where you hear, marked over the strip
  assert.match(elements(m, "i").find((e) => e.class === "rd-pc-ear").style, /left:16.7%/);
});

test("a phone's close-up lists its signals in frequency order, each saying what it does", async () => {
  const { phoneSignals, PHONE_ROWS } = await import("../src/radio/phoneSignals.ts");
  const part = { lo: 5.9, hi: 6.2 };
  const marks = [
    { mhz: 6.07, words: "on the air now" },
    { mhz: 5.95, words: "on the air now" },
    { mhz: 5.905, words: "seen here before" },
    { mhz: 7.3, words: "on the air now" },
  ];
  const kept = [{ mhz: 5.95, name: "Harbour World", words: "kept · writing" }];
  const s = phoneSignals(part, marks, kept, 6.03);
  // the kept station stands for the mark under it; where you hear is a row of its own; outside
  // the part, nothing
  assert.deepEqual(
    s.map((x) => [x.mhz, x.name, x.words, x.playing]),
    [
      [5.905, null, "seen here before", false],
      [5.95, "Harbour World", "kept · writing", false],
      [6.03, null, "playing", true],
      [6.07, null, "on the air now", false],
    ],
  );
  assert.equal(phoneSignals(part, marks, kept, 6.07).at(-1).words, "playing");
  // the rows: its frequency as the band writes it, the kept name, its words; past seven, Show more
  const { PhoneSignals } = await page("radio/PhoneClose.tsx");
  const many = Array.from({ length: PHONE_ROWS + 3 }, (_, i) => ({
    mhz: 5.9 + i * 0.01,
    name: i === 1 ? "Harbour World" : null,
    words: i === 1 ? "kept · writing" : "",
    playing: false,
  }));
  const m = render(PhoneSignals, { signals: many });
  assert.equal(elements(m, "li").length, PHONE_ROWS);
  assert.match(text(m), /5900\s*5910\s*Harbour World\s*kept · writing\s*5920/);
  assert.match(text(m), /Show 3 more/);
  assert.equal(elements(render(PhoneSignals, { signals: many.slice(0, 2) }), "button").length, 0);
});

test("a tap on a signal hears it by Hear it's rules, or opens it in Go to where they ask first", async () => {
  const { phoneTap } = await page("radio/PhoneClose.tsx");
  const band = { ...B49, privacy: "broadcast" };
  const ear = { m: { missing: false, refusal: null, ear: null }, paused: false };
  const job = { words: "free", writing: [], showing: [], movable: true, free: true, hearing: null };
  const x = (rule) => ({
    ear,
    jobs: { a: job },
    receivers: [{ ...RXA, stations: [] }],
    bands: [band],
    policies: { broadcast: { offers: { hear: rule }, says: { listen: "I may receive this." } } },
  });
  const open = { now: true, after: null, fact: null },
    asks = { now: false, after: "listen", fact: null };
  const heard = phoneTap({ mhz: 6.03, name: "Harbour World" }, x(open));
  assert.deepEqual([heard.hear.mhz, heard.hear.mode, heard.hear.acknowledge], [6.03, "am", null]);
  assert.match(heard.hear.label, /^Harbour World · /);
  // its kind asks first: Go to there, its tick left for the person
  assert.deepEqual(phoneTap({ mhz: 6.03, name: null }, x(asks)), { go: "#/radio/at/6.03/am" });
  // listening paused, or nothing free to hear it on: Go to says why
  const paused = { ...x(open), ear: { ...ear, paused: true } };
  assert.deepEqual(phoneTap({ mhz: 6.03, name: null }, paused), { go: "#/radio/at/6.03/am" });
});

test("a phone's close-up past the window offers Move, and says an empty band or a refusal", async () => {
  const { PhoneClose, PhoneSaid } = await page("radio/PhoneClose.tsx");
  const d = { receivers: [], bands: [B49, B41], policies: {}, kept: [], onMove: async () => true };
  // the band runs past A's window: the part outside shaded, the same Move as on the Mac
  const edge = render(PhoneClose, { rx: { id: "a", span_mhz: [5.0, 6.1] }, d });
  assert.match(text(edge), /Outside A's window\s*Move A to take in all of Shortwave 49 m/);
  assert.equal(elements(edge, "rect").length, 1);
  // inside it: no Move; and nothing said of the band being empty until the marks are in
  const inside = render(PhoneClose, { rx: RXA, d });
  assert.doesNotMatch(text(inside), /Move/);
  assert.doesNotMatch(text(inside), /Nothing on the air/);
  // refused: the server's words in its place
  const view = { quiet: { line: "Nothing on the air in Shortwave 49 m just now.", busy: null } };
  const quiet = text(render(PhoneSaid, { view, refused: null }));
  assert.match(quiet, /Nothing on the air in Shortwave 49 m just now\./);
  const no = text(render(PhoneSaid, { view, refused: "Nothing runs on A." }));
  assert.match(no, /Nothing runs on A\./);
  assert.doesNotMatch(no, /Nothing on the air/);
});
