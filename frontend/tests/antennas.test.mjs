// Antennas: the page's picture of antennas and receivers from the server's view and catalogue, the
// draft it sends (a magnetic whip with no length says none), the query for an antenna not saved
// yet, the three-level light, and the receivers one at a time. Made-up bands and antennas only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { reachQuery, refusal, setupFrom } from "../src/radio/setup/model.ts";
import { ALPHA, likelyNames, litStyle, sayLine, segments } from "../src/radio/setup/light.ts";
import {
  footWords,
  foldLine,
  ownOnly,
  roleLead,
  sameKind,
  sharesWith,
} from "../src/radio/setup/cardWords.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const row = (band, level) => ({ band, level, why: `why ${band}`, score: null, fit: null });
const BANDS = [
  { id: "x1", start_mhz: 50, stop_mhz: 60 },
  { id: "x2", start_mhz: 140, stop_mhz: 150 },
  { id: "x3", start_mhz: 400, stop_mhz: 420 },
];
const WHIP = {
  key: "whip",
  name: "Magnetic whip",
  group: null,
  picture: "whip",
  size: { min_cm: 5, max_cm: 150, step_cm: 1, default_cm: 50, label: "length", assumed: false },
  suits_mhz: null,
  weak_mhz: null,
  note: null,
};
const ROD = {
  ...WHIP,
  key: "rod",
  name: "Telescopic rod",
  size: { ...WHIP.size, default_cm: 75, assumed: true },
};
const LPDA = {
  ...WHIP,
  key: "lpda",
  name: "Log-periodic aerial",
  size: null,
  labelled_mhz: [[470, 790]],
};

test("the picture comes from the server: the catalogue's kinds once in, each receiver's reach and lines as given", () => {
  const radio = {
    antenna_kinds: [{ key: "rod", name: "Telescopic rod" }],
    bands: BANDS,
    antennas: [{ id: "p", kind: "rod", receivers: ["a"], reach: [row("x2", "likely")] }],
    receivers: [
      {
        id: "a",
        serial: "S1",
        antenna: "p",
        reach: [row("x2", "likely")],
        texts: { tuned: "Tuned for about 100 MHz." },
      },
      { id: "b", serial: "S2" },
    ],
  };
  const bare = setupFrom(radio);
  assert.deepEqual(
    bare.kinds.map((k) => k.key),
    ["rod"],
  );
  assert.equal(bare.texts, null);
  const cat = {
    version: "v1",
    region: "r",
    antenna_kinds: [ROD, WHIP],
    antenna_groups: [{ key: "g", name: "G", looks: "", kinds: [], reach: [] }],
    texts: { strong: "s", height: "h", note: "n", places: {}, coated: "c" },
  };
  const s = setupFrom(radio, cat);
  assert.deepEqual(
    s.kinds.map((k) => k.key),
    ["rod", "whip"],
  );
  assert.equal(s.groups.length, 1);
  assert.equal(s.texts.note, "n");
  assert.deepEqual(s.receivers[0].reach, [row("x2", "likely")]);
  assert.equal(s.receivers[0].texts.tuned, "Tuned for about 100 MHz.");
  assert.equal(s.receivers[1].reach, null, "no antenna: no light");
  assert.deepEqual(s.bands, BANDS);
});

test("a draft is refused as the server will; a magnetic whip may have no length said", () => {
  const d = { name: "", kind: "rod", size_cm: 75, place: null, chargers_near: false };
  const kinds = [ROD, WHIP, LPDA];
  assert.equal(refusal(d, kinds), null);
  assert.match(refusal({ ...d, kind: "nope" }, kinds), /which kind/);
  assert.match(refusal({ ...d, size_cm: 200 }, kinds), /5 to 150/);
  assert.equal(refusal({ ...d, kind: "whip", size_cm: null }, kinds), null);
  assert.match(refusal({ ...d, kind: "lpda", size_cm: 30 }, kinds), /no length/);
  assert.match(
    refusal({ ...d, kind: "lpda", size_cm: null, range_mhz: [800, 400] }, kinds),
    /lower number/,
  );
});

test("an antenna not saved yet is asked with only what is said: no length for a whip with none", () => {
  assert.deepEqual(reachQuery({ kind: "whip", size_cm: null, place: "indoors" }), {
    kind: "whip",
    place: "indoors",
  });
  assert.deepEqual(reachQuery({ kind: "rod", size_cm: 52, place: null }, "b"), {
    kind: "rod",
    size_cm: 52,
    receiver: "b",
  });
  assert.deepEqual(
    reachQuery({
      kind: "lpda",
      size_cm: null,
      place: "roof",
      range_mhz: [470, 790],
      filtered: false,
      coated_glass: true,
    }),
    {
      kind: "lpda",
      place: "roof",
      filtered: false,
      range_mhz: "470-790",
      coated_glass: true,
    },
  );
});

test("the light: full where likely, half where possible, dark where unlikely; the bands likely named", () => {
  assert.deepEqual([ALPHA.likely, ALPHA.possible, ALPHA.unlikely], [1, 0.5, 0]);
  const rows = [row("x1", "unlikely"), row("x2", "likely"), row("x3", "possible")];
  assert.deepEqual(
    segments(rows, BANDS).map((x) => [x.band, x.alpha]),
    [
      ["x1", 0],
      ["x2", 1],
      ["x3", 0.5],
    ],
  );
  assert.deepEqual(segments(null, BANDS), []);
  assert.deepEqual(
    likelyNames(rows, BANDS, (b) => b.id.toUpperCase()),
    ["X2"],
  );
  assert.equal(
    sayLine("Tuned for about 145 MHz.", ["X2", "X3"]),
    "Tuned for about 145 MHz. Likely here: X2 and X3.",
  );
  // no band likely: only the server's own line, never a verdict the page composes
  assert.equal(
    sayLine("Strong stations are likely on any usual length.", []),
    "Strong stations are likely on any usual length.",
  );
  assert.equal(sayLine(null, []), "");
  assert.doesNotMatch(
    src("radio/setup/Column.tsx") + src("radio/setup/light.ts"),
    /Nothing is likely/,
  );
});

test("the light is in the receiver's own colour, the neutral one only with no receiver named", () => {
  assert.deepEqual(litStyle("b"), { "--ant-lit": "var(--rx-b, var(--lit, #f1e6d2))" });
  assert.equal(litStyle(null), undefined);
  for (const f of ["Column.tsx", "Strip.tsx"])
    assert.match(src(`radio/setup/${f}`), /style=\{litStyle\(rx, colours\)\}/, f);
  // the chips' colours as Radio gives them (a fourth receiver included), in the light and on the chips
  for (const f of ["MySetup.tsx", "OneByOne.tsx", "Picker.tsx"])
    assert.match(src(`radio/setup/${f}`), /rxColours\(setup\.receivers\.map/, f);
  for (const f of ["MySetup.tsx", "OneByOne.tsx"])
    assert.match(
      src(`radio/setup/${f}`),
      /su-chip su-chip-\$\{[a-z.]+\}`\}\s+style=\{\{ background: colours\[/,
      f,
    );
  for (const f of ["MySetup.tsx", "OneByOne.tsx"])
    assert.match(src(`radio/setup/${f}`), /<LightSide[^>]*\brx=\{/, f);
});

test("the receivers one at a time: the roles' lead, the same kind, the splitter, the fold", () => {
  assert.match(roleLead(1), /only receiver/);
  const name = (id) => id.toUpperCase();
  assert.equal(footWords(0, ["a"], name), null, "one receiver: no inner Done");
  assert.equal(footWords(0, ["a", "b"], name), "Done: on to Receiver B");
  assert.equal(footWords(1, ["a", "b"], name), "Done with Receiver B");
  const A = { id: "p", kind: "rod", size_cm: 52, place: "window", receivers: ["a"] };
  assert.equal(sameKind(A, { ...A, id: "q", receivers: ["b"] }), true);
  assert.equal(sameKind(A, { ...A, id: "q", size_cm: 60, receivers: ["b"] }), false);
  assert.equal(sameKind(A, A), false, "one antenna on both is the splitter, not the same kind");
  assert.equal(sharesWith({ ...A, receivers: ["a", "b"] }, "b", "a"), true);
  assert.equal(ownOnly(A, "a"), true);
  assert.equal(
    ownOnly({ ...A, receivers: ["a", "b"] }, "a"),
    false,
    "a shared antenna is never changed in place",
  );
  assert.equal(
    foldLine("Telescopic rod, 52 cm, by a window", "stations", { state: "done", problem: false }),
    "Telescopic rod, 52 cm, by a window · writes your stations · checked, nothing wrong",
  );
});

test("the antenna pages draw the server's levels and work none out themselves", () => {
  for (const f of [
    "MySetup.tsx",
    "Picker.tsx",
    "Strip.tsx",
    "Column.tsx",
    "OneByOne.tsx",
    "Yours.tsx",
    "light.ts",
    "api.ts",
  ]) {
    const s = src(`radio/setup/${f}`);
    assert.doesNotMatch(s, /\b(lit|bestWords|rangesOf|bySize|reachOf)\(/, `${f} works out a light`);
    assert.doesNotMatch(s, /\bKINDS\b|localStorage/, `${f} keeps a model of its own`);
  }
  // a magnetic whip's length is a number left empty until known, never the slider's start
  assert.match(
    src("radio/setup/Picker.tsx"),
    /r\.assumed === false[\s\S]{0,400}onSize\(t \? Math\.min\(r\.max_cm, \+t\) : null\)/,
  );
  assert.match(src("radio/setup/api.ts"), /antenna_kinds/);
});

test("the setup's scale runs from the receiver's own bottom: 0.5 MHz with an upconverter, 24 without", async () => {
  const { SCALE, along, marksOn, scaleOf } = await import("../src/radio/setup/model.ts");
  assert.deepEqual(scaleOf([[0.5, 1766]]), [0.5, 1766]);
  assert.deepEqual(scaleOf([[24, 1766]]), [24, 1766]);
  assert.deepEqual(
    scaleOf([
      [24, 1100],
      [1250, 1766],
      [0.5, 1766],
    ]),
    [0.5, 1766],
    "every receiver's",
  );
  assert.deepEqual(scaleOf(null), SCALE, "nothing said: a tuner without an upconverter");
  assert.deepEqual(scaleOf([]), [24, 1766]);
  assert.equal(along(0.5, [0.5, 1766]), 0);
  assert.equal(along(1766, [0.5, 1766]), 1);
  assert.equal(along(6, [24, 1766]), 0, "below the scale sits at its bottom");
  assert.ok(along(6, [0.5, 1766]) > 0.25, "shortwave has room of its own");
  assert.deepEqual(marksOn([0.5, 1766]), [1, 10, 30, 100, 500, 1500]);
  assert.deepEqual(marksOn([24, 1766]), [30, 100, 500, 1500]);
  // each screen gives the strip and the column the scale of the receiver it shows
  const at = (f) => readFileSync(new URL(`../src/radio/setup/${f}`, import.meta.url), "utf8");
  assert.equal(at("OneByOne.tsx").split("scale={scaleOf(me.tunes_mhz)}").length - 1, 2);
  assert.match(at("Picker.tsx"), /const scale = scaleOf\(me\?\.tunes_mhz\);/);
  assert.equal(at("Picker.tsx").split("scale={scale}").length - 1, 2);
  assert.equal(at("MySetup.tsx").split("scale={scaleOf(cur?.tunes_mhz)}").length - 1, 2);
  assert.match(
    at("Yours.tsx"),
    /scale=\{scaleOf\(setup\.receivers\.flatMap\(\(r\) => r\.tunes_mhz\)\)\}/,
  );
  const col = at("Column.tsx");
  assert.match(col, /\{bottomNote\(scale\[0\]\)\}/);
  assert.doesNotMatch(col, /24 to 1766|bottomNote\(24\)/);
});

test("a receiver's tuner line says whether it reaches medium wave and shortwave, from the server's tuner_reach", async () => {
  const { tunerWords, setupFrom } = await import("../src/radio/setup/model.ts");
  const R820T = { tuner: "R820T", known: true, hf: false, paths_mhz: [[24, 1766]] };
  const V4 = {
    tuner: "R828D",
    known: true,
    hf: true,
    paths_mhz: [
      [0.5, 28.8],
      [28.8, 1766],
    ],
  };
  const rx = (tuner_reach, tunes_mhz = [[24, 1766]]) => ({ tuner_reach, tunes_mhz });
  assert.equal(
    tunerWords(rx(V4, [[0.5, 1766]])),
    "R828D tuner: 0.5–1766 MHz, medium wave and shortwave too",
  );
  assert.equal(tunerWords(rx(R820T)), "R820T tuner: 24–1766 MHz, not medium wave or shortwave");
  // hf is the server's word, whatever the span says
  assert.equal(
    tunerWords(rx({ ...V4, hf: false }, [[0.5, 1766]])),
    "R828D tuner: 0.5–1766 MHz, not medium wave or shortwave",
  );
  // not yet known (taken as an R820T until the stick has said), or unnamed
  assert.equal(
    tunerWords(rx({ ...R820T, known: false })),
    "Tunes about 24–1766 MHz; its tuner shows once it has run",
  );
  assert.equal(
    tunerWords(rx({ ...R820T, tuner: null })),
    "Tunes about 24–1766 MHz; its tuner shows once it has run",
  );
  assert.equal(
    tunerWords(
      rx({ tuner: "E4000", known: true, hf: false, paths_mhz: [] }, [
        [52, 1100],
        [1250, 2200],
      ]),
    ),
    "E4000 tuner: 52–1100 and 1250–2200 MHz, not medium wave or shortwave",
  );
  // the receiver's setup carries it as the server sends it
  assert.deepEqual(
    setupFrom({ receivers: [{ id: "a", serial: "1", tuner_reach: V4 }] }).receivers[0].tuner_reach,
    V4,
  );
  assert.match(
    readFileSync(new URL("../src/radio/setup/MySetup.tsx", import.meta.url), "utf8"),
    /\{tunerWords\(r\)\}/,
  );
});

test("for a receiver that reaches shortwave, the picker says the long wire is the one to have", async () => {
  const { hfAdvice, stripEnds } = await import("../src/radio/setup/model.ts");
  assert.equal(
    hfAdvice([0.5, 1766]),
    "For medium wave and shortwave, a long wire strung outside is the one to have: the short antennas made for FM and above hear only the strongest stations there.",
  );
  assert.equal(hfAdvice([24, 1766]), null, "a receiver that doesn't reach them: nothing to advise");
  assert.equal(stripEnds([0.5, 1766]), "from 0.5 MHz on the left to 1766 on the right");
  assert.equal(stripEnds([24, 1766]), "from 24 MHz on the left to 1766 on the right");
  const picker = readFileSync(new URL("../src/radio/setup/Picker.tsx", import.meta.url), "utf8");
  assert.match(picker, /The strip under it is what is likely\s+with it, \{stripEnds\(scale\)\}\./);
  assert.match(
    picker,
    /\{hfAdvice\(scale\) && <p className="m-hint ant-hf">\{hfAdvice\(scale\)\}<\/p>\}/,
  );
  assert.doesNotMatch(picker, /from 24 MHz on the left/);
});
