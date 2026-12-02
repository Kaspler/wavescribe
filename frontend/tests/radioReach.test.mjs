// The reach light on the Radio screen (radio/reach.ts): one receiver's reach at a time, in its
// colour, as the server rates each band; the others as thin marks; the line above the map that
// says whose antenna it is. The page picks and draws; the levels, whys and lines are the server's.
// Made-up bands, antennas and lines only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

// the page's modules import each other without an extension, as Vite resolves them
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
const { antennaLine, lightLabel, lightOf, nameLevel, reachSays } =
  await import("../src/radio/reach.ts");
const { reachRowsOf, textsOf } = await import("../src/radio/data.ts");
const { litStyle } = await import("../src/radio/setup/light.ts");
const { rxColours } = await import("../src/radio/words.ts");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const row = (band, level, why = `why ${band}`) => ({ band, level, why, score: null, fit: null });
const KINDS = [
  {
    key: "whip",
    name: "Magnetic whip",
    group: null,
    picture: "whip",
    size: null,
    suits_mhz: null,
    weak_mhz: null,
    note: null,
  },
  {
    key: "dipole",
    name: "Rabbit ears",
    group: null,
    picture: "dipole",
    size: { min_cm: 10, max_cm: 100, step_cm: 1, default_cm: 52, label: "per arm" },
    suits_mhz: null,
    weak_mhz: null,
    note: null,
  },
];
const whip = { id: "w1", name: "Window whip", kind: "whip", size_cm: null };
const ears = { id: "r1", name: "", kind: "dipole", size_cm: 52 };
const A = {
  id: "a",
  antenna: "w1",
  reach: [row("x1", "likely"), row("x2", "possible"), row("x3", "unlikely")],
  texts: { tuned: "Tuned for about 140 MHz.", place: null },
};
const B = {
  id: "b",
  antenna: "w1",
  reach: [row("x1", "likely"), row("x2", "possible"), row("x3", "unlikely")],
  texts: { tuned: "Tuned for about 140 MHz.", place: null },
};
const C = {
  id: "c",
  antenna: "r1",
  reach: [row("x1", "unlikely"), row("x2", "likely"), row("x3", "possible")],
  texts: { tuned: "Tuned for about 300 MHz.", place: null },
};
const D = { id: "d", antenna: null, reach: null, texts: null };

test("the reach is read as the server gives it: rows it can't read left out, null with no antenna", () => {
  assert.deepEqual(
    reachRowsOf([
      { band: "x1", level: "likely", why: "w", score: 9.5, fit: "tuned" },
      { band: "x2", level: "maybe" },
      { level: "likely" },
      null,
    ]),
    [{ band: "x1", level: "likely", why: "w", score: 9.5, fit: "tuned" }],
  );
  assert.deepEqual(
    reachRowsOf([{ band: "x3", level: "unlikely", why: "w", score: "a", fit: "odd" }]),
    [{ band: "x3", level: "unlikely", why: "w", score: null, fit: null }],
  );
  assert.equal(reachRowsOf(null), null);
  assert.deepEqual(textsOf({ tuned: "Tuned for 1090 MHz.", place: "" }), {
    tuned: "Tuned for 1090 MHz.",
    place: null,
  });
  assert.equal(textsOf(undefined), null);
  const data = src("radio/data.ts");
  assert.match(
    data,
    /\.\.\.\("reach" in r \? \{ reach: reachRowsOf\(r\.reach\), texts: textsOf\(r\.texts\) \} : \{\}\)/,
  );
});

test("one light at a time: the receiver chosen, else the first with an antenna; one antenna, one light", () => {
  const l = lightOf([D, A, B, C], null);
  assert.deepEqual(l.ids, ["a", "b"], "A and B on one antenna share one light");
  assert.equal(l.colour, "a");
  assert.equal(lightLabel(l.ids), "A · B");
  assert.equal(l.tuned, "Tuned for about 140 MHz.");
  assert.deepEqual(
    l.others.map((o) => [o.ids, o.colour]),
    [[["c"], "c"]],
    "the other antenna as one mark; no antenna, no mark",
  );
  // choosing B: the same light, in B's colour
  const b = lightOf([A, B, C], "b");
  assert.deepEqual([b.ids, b.colour], [["a", "b"], "b"]);
  // choosing C: its light, and A · B's antenna as one mark in A's colour
  const c = lightOf([A, B, C], "c");
  assert.deepEqual([c.ids, c.colour, c.rows], [["c"], "c", C.reach]);
  assert.deepEqual(
    c.others.map((o) => [o.ids, o.colour]),
    [[["a", "b"], "a"]],
  );
  // chosen with no antenna: its light dark, the others still marked
  const d = lightOf([A, D], "d");
  assert.deepEqual([d.ids, d.rows, d.others.length], [["d"], null, 1]);
  // no antenna anywhere: nothing to light
  assert.equal(lightOf([D], null), null);
  assert.equal(lightOf([], null), null);
});

test("the light has the very colour its receiver's chip has, also for a receiver past C", () => {
  const ids = ["a", "b", "c", "d"],
    colours = rxColours(ids);
  for (const id of ids) assert.deepEqual(litStyle(id, colours), { "--ant-lit": colours[id] }, id);
  assert.equal(
    litStyle("d", colours)["--ant-lit"],
    "var(--rx-a, var(--band-ink))",
    "D repeats A's token, as its chip does",
  );
  // another kind of id takes the free token its chip takes
  const odd = rxColours(["a", "left"]);
  assert.equal(litStyle("left", odd)["--ant-lit"], "var(--rx-b, var(--band-ink-2))");
  // every place the Radio screen lights takes the chips' colours
  const map = src("radio/Map.tsx"),
    screen = src("radio/Screen.tsx"),
    panel = src("radio/Panel.tsx");
  assert.equal((map.match(/litStyle\((?:lt|o)\.colour, p\.colours\)/g) || []).length, 3);
  assert.doesNotMatch(map, /litStyle\([^,)]*\)/, "none without the chips' colours");
  assert.match(screen, /litStyle\(light\.colour, colours\)/);
  assert.match(screen, /const colours = rxColours\(v\.receivers\.map\(\(rx\) => rx\.id\)\);/);
  assert.match(panel, /litStyle\(p\.light!\.colour, p\.colours\)/);
});

test("a band's name fades as the server rates it, bright where something was heard or it is chosen", () => {
  const l = lightOf([A], null);
  assert.deepEqual(
    ["x1", "x2", "x3"].map((x) => nameLevel(l, x, false, false)),
    [1, 0.5, 0],
  );
  assert.equal(nameLevel(l, "x3", true, false), 1);
  assert.equal(nameLevel(l, "x3", false, true), 1);
  assert.equal(nameLevel(l, "nope", false, false), 1, "a band it rates nothing for doesn't fade");
  assert.equal(nameLevel(null, "x3", false, false), 1, "with nothing lit nothing fades");
  assert.equal(
    nameLevel(lightOf([A, D], "d"), "x3", false, false),
    1,
    "a dark light fades no names",
  );
});

test("a band's light, one word, for whose light it is; what it takes is in its guide's fold", () => {
  assert.equal(reachSays(["a", "b"], A.reach, "x2"), "Receiver A · B: possible.");
  assert.equal(reachSays(["c"], C.reach, "x9"), null);
  assert.equal(reachSays(["c"], null, "x1"), null);
});

test("the line names each receiver's antenna and what the lit one is tuned for, as the server says it", () => {
  const rx = [A, B, C, D];
  const l = antennaLine(
    rx,
    [whip, ears],
    KINDS,
    null,
    lightOf(rx, null),
    "An estimate, not a measurement.",
  );
  assert.equal(l.ask, false);
  assert.deepEqual(
    l.parts.map((p) => [p.rx.join(""), p.words]),
    [
      ["ab", "Window whip (magnetic whip)"],
      ["c", "Rabbit ears, 52 cm each"],
      ["d", null],
    ],
  );
  assert.equal(l.tail, "", "labels and states on the line; the rest on its hover");
  assert.equal(
    l.note,
    "Lit: A and B's antenna. Tuned for about 140 MHz. An estimate, not a measurement.",
    "whose, where the line names more than one antenna",
  );
  assert.equal(l.link.text, "Which one is on D?");
  assert.ok(l.link.label.startsWith(l.link.text), "the link's name starts with what it shows");
  // a receiver chosen: its antenna, with those it shares it with, and its line alone
  const c = antennaLine(rx, [whip, ears], KINDS, "c", lightOf(rx, "c"));
  assert.deepEqual(
    c.parts.map((p) => p.rx),
    [["c"]],
  );
  assert.equal(
    c.note,
    "Tuned for about 300 MHz.",
    "what the lit antenna is tuned for, on the hover; the catalogue's note when it is in",
  );
  assert.equal(c.link.text, "Change");
  const b = antennaLine(rx, [whip, ears], KINDS, "b", lightOf(rx, "b"));
  assert.deepEqual(
    b.parts.map((p) => p.rx),
    [["a", "b"]],
  );
});

test("with no antenna chosen, the line says so as a state and asks which one, once", () => {
  const l = antennaLine([D], [whip], KINDS, null, lightOf([D], null));
  assert.equal(l.ask, true);
  assert.equal(l.link.text, "Which one?");
  assert.ok(l.link.label.startsWith(l.link.text));
  assert.equal(`${l.lead} D${l.end}`, "Antenna on D: not chosen");
  const many = antennaLine([D, { ...D, id: "e" }], [], KINDS, null, null);
  assert.equal(many.link.text, "Which ones?");
  assert.equal(`${many.lead} D, E${many.end}`, "Antennas on D, E: not chosen");
  assert.equal(antennaLine([], [whip], KINDS, null, null), null);
});

test("the dial draws the light the server rates, in the receiver's colour as My setup does, and works none out", () => {
  const map = src("radio/Map.tsx"),
    reach = src("radio/reach.ts"),
    css = src("radio/radio.css"),
    screen = src("radio/Screen.tsx");
  // the levels and the colour are My setup's, by import
  assert.match(reach, /import \{ ALPHA, rowOf \} from "\.\/setup\/light";/);
  assert.match(map, /import \{ litStyle, rowOf, segments \} from "\.\/setup\/light";/);
  assert.match(map, /<span className="rd-rl" style=\{litStyle\(lt\.colour, p\.colours\)\}>/);
  assert.match(
    map,
    /className="rd-rl rd-rl-o"\s+style=\{\{ \.\.\.litStyle\(o\.colour, p\.colours\), "--k": k \}/,
  );
  assert.match(map, /style=\{\{ top: \(t \+ bt\) \/ 2 - h \/ 2, height: h, opacity: s\.alpha \}\}/);
  assert.match(
    css,
    /\.rd-rl i \{[^}]*linear-gradient\(\s*to bottom,\s+transparent,\s+var\(--ant-lit\) 30%,\s+var\(--ant-lit\) 70%,\s+transparent\s*\)/,
    "soft edges",
  );
  // a click on a band's light only shows the band
  assert.match(map, /onClick=\{\(\) => p\.onSel\(\{ t: "band", id: s\.band \}\)\}/);
  // no model of its own any more: no gradient, no estimate, no warm token
  for (const f of [map, reach, screen])
    assert.doesNotMatch(
      f,
      /\b(lit|litAt|bandLight|lightWords|lightGradient|bestWords|rangesOf|bySize)\(/,
    );
  assert.doesNotMatch(css, /--rd-lit|\.rd-light\b/);
  assert.match(
    reach,
    /import \{\s+type Antenna,\s+type AntennaKind,\s+type ReachRow,\s+type Texts,\s+antennaWords,\s+lengthUnsaid,?\s+\} from "\.\/setup\/model";/,
    "only types, the antenna's name and whether its length is said",
  );
  // whose light: the receiver chosen above; its why also in a band's view
  assert.match(screen, /const light = lightOf\(setup\.receivers, focusRx\);/);
  assert.match(
    screen,
    /antennaLine\(\s*setup\.receivers,\s+setup\.antennas,\s+setup\.kinds,\s+focusRx,\s+light,\s+cat\?\.texts\.note \?\? null,?\s*\)/,
  );
  assert.match(
    src("radio/Panel.tsx"),
    /\{reach &&\s+\(?\s*<p className="rd-reach-why" style=\{litStyle\(p\.light!\.colour, p\.colours\)\}>\s*\{reach\}\s*<\/p>\s*\)?\s*\}/,
  );
  assert.match(screen, /href=\{SETUP_HASH\}/);
});
