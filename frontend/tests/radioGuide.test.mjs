// A band explained (radio/guide.ts, radio/BandGuide.tsx): every band on the dial has its words,
// the same shape for each; what Wavescribe does comes from the class's rules; private radio and
// digital services get information only.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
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

const G = await import("../src/radio/guide.ts");
const { policiesOf } = await import("../src/radio/words.ts");
const { K, confirmationsWith } = await import("./kindTable.mjs");
const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");

// the band plan as the server reads it: each band's id, edges and class
const PLAN = readFileSync(new URL("../../src/wavescribe/radio/bands.toml", import.meta.url), "utf8")
  .split("[[band]]")
  .slice(1)
  .map((t) => ({
    id: /^id = "([^"]+)"/m.exec(t)[1],
    start_mhz: +/^start = ([\d.]+)/m.exec(t)[1],
    stop_mhz: +/^stop = ([\d.]+)/m.exec(t)[1],
    privacy: /^privacy = "([^"]+)"/m.exec(t)[1],
    tunable: true,
  }));
const DIAL = PLAN.filter((b) => b.start_mhz >= 24 && b.stop_mhz <= 1766);
const band = (id) => DIAL.find((b) => b.id === id);
// the policies as the radio view gives them, the server's table folded in (words.ts policiesOf)
const POLICIES = policiesOf(K.policies, confirmationsWith());
const RET = { recording: true, audio_days: 7, text_days: null };
const texts = Object.values(G.GUIDE).flatMap((g) => [g.on, g.busy, g.tip, g.does].filter(Boolean));

test("where voice is mostly single sideband, the guide says the band's note in the server's words", () => {
  const fm = band("fm");
  // the server's note for 20 m (bandplan.SSB_NOTE), as the band carries it
  const note =
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled hiss, not words.";
  const ham = { ...fm, id: "20m", voice: "ssb", note };
  assert.equal(G.guideOf(ham, POLICIES, RET, []).voice, note);
  // the server's null outside such bands, or none at all: no line, whatever `voice` says
  assert.equal(G.guideOf(fm, POLICIES, RET, []).voice, null);
  assert.equal(G.guideOf({ ...fm, note: null }, POLICIES, RET, []).voice, null);
  assert.equal(G.guideOf({ ...ham, note: null }, POLICIES, RET, []).voice, null);
  // the page keeps no words of its own for it
  assert.doesNotMatch(src("guide.ts"), /SSB_WORDS|isn't demodulated yet/);
  // said beside what Wavescribe does, wherever the guide is
  assert.match(
    src("BandGuide.tsx"),
    /\{g\.asks && <> \{g\.asks\}<\/>\}\s*\{g\.voice && <> \{g\.voice\}<\/>\}/,
  );
});

test("shortwave and HF bands are named by family, and on the dial by their metres or MHz", async () => {
  const B = await import("../src/manage/bands.ts");
  const named = (id) => [B.bandName({ id, name: "plan" }), B.bandLabel({ id, name: "plan" })];
  assert.deepEqual(named("sw-49m"), ["Shortwave radio", "Shortwave 49 m"]);
  assert.deepEqual(named("sw-41m-americas"), ["Shortwave radio", "Shortwave 41 m"]);
  assert.deepEqual(named("160m-wide"), ["Radio amateurs", "Amateurs 160 m"]);
  assert.deepEqual(named("marine-hf-8"), ["Ships at sea", "Ships 8 MHz"]);
  assert.deepEqual(named("air-hf-3-4"), ["Aircraft over the ocean", "Aircraft 3–4 MHz"]);
  // every one of them is a band of the plan, with the guide's words
  for (const id of [...B.SW_IDS, ...B.HAM_HF_IDS, ...B.SHIPS_HF_IDS, ...B.AIR_HF_IDS]) {
    assert.ok(
      PLAN.some((b) => b.id === id),
      `${id} is a band of the plan`,
    );
    assert.ok(G.GUIDE[id], id);
  }
  // every band of the server's plan has an everyday name and a label here: a band added there
  // without one fails here, rather than show under the plan's technical name
  for (const b of PLAN) {
    const none = { id: b.id, name: "\u0000" };
    assert.notEqual(B.bandName(none), "\u0000", `${b.id} has a name`);
    assert.notEqual(B.bandLabel(none), "\u0000", `${b.id} has a label`);
  }
  // the long wire is what each of them takes; medium wave's loop too
  assert.deepEqual(G.GUIDE["sw-49m"].antennas, ["wire"]);
  // which shortwave bands carry when, by their metres
  assert.equal(G.GUIDE["sw-49m"].busy, "After dark: 49, 41 and 31 m. By day: 25 m and up.");
  assert.equal(G.GUIDE["sw-13m"].busy, G.GUIDE["sw-49m"].busy);
  assert.deepEqual(G.GUIDE.mw.antennas, ["wire", "loop"]);
});

test("medium wave and shortwave carry one experimental tag, beside the band's name in its guide card and on the tuner line, and no sentence says it", async () => {
  const B = await import("../src/manage/bands.ts");
  const M = await import("../src/radio/setup/model.ts");
  const hf = new Set([
    "mw",
    "mw-americas",
    ...B.SW_IDS,
    ...B.HAM_HF_IDS,
    ...B.SHIPS_HF_IDS,
    ...B.AIR_HF_IDS,
  ]);
  // which bands: every medium wave and shortwave band of the plan, and no other
  for (const b of PLAN) assert.equal(B.mwSw(b.id), hf.has(b.id), b.id);
  // 10 m and citizens' band sit side by side; only the amateurs' HF band is tagged
  assert.ok(B.mwSw("10m") && !B.mwSw("cb") && !B.mwSw("fm"));
  assert.equal(B.EXPERIMENTAL, "experimental");
  // no sentence carries it: the guide's lines, the picker's answer, the tuner line
  for (const b of PLAN) {
    const g = G.guideOf(b, POLICIES, RET, []);
    assert.doesNotMatch(JSON.stringify(g), /experimental/, b.id);
  }
  assert.doesNotMatch(M.hfAdvice([0.5, 1766]), /experimental/);
  const rx = {
    tuner_reach: { tuner: "R828D", known: true, hf: true, paths_mhz: [] },
    tunes_mhz: [[0.5, 1766]],
  };
  assert.equal(M.tunerWords(rx), "R828D tuner: 0.5–1766 MHz, medium wave and shortwave too");
  // one Tag, as mesh alerts are tagged: beside the guide card's name, and after the tuner line
  // where the tuner is known to reach them
  assert.match(
    src("BandGuide.tsx"),
    /\{name\}\s*\{mwSw\(band\.id\) && \(\s*<>\s*\{" "\}\s*<Tag>\{EXPERIMENTAL\}<\/Tag>\s*<\/>\s*\)\}\s*<\/h1>/,
  );
  assert.match(
    src("setup/MySetup.tsx"),
    /\{tunerWords\(r\)\}\s*\{r\.tuner_reach\.known && r\.tuner_reach\.hf && \(\s*<>\s*\{" "\}\s*<Tag>\{EXPERIMENTAL\}<\/Tag>/,
  );
});

test("every band of the plan has its words, keyed by the plan's ids, and nothing else", () => {
  assert.ok(DIAL.length >= 20);
  for (const b of PLAN) assert.ok(G.guideOf(b, POLICIES, RET, []), b.id);
  for (const id of Object.keys(G.GUIDE))
    assert.ok(
      PLAN.some((b) => b.id === id),
      `${id} is a band of the plan`,
    );
});

test("what a band is, is said in the guide alone: the names file keeps names, no page repeats a line", () => {
  const names = readFileSync(new URL("../src/manage/bands.ts", import.meta.url), "utf8");
  assert.doesNotMatch(
    names,
    /\b(what|when|antenna|on|busy|tip):\s*["`]/,
    "manage/bands.ts keeps names and labels only",
  );
  const all = (dir) =>
    readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
      const p = new URL(`${e.name}${e.isDirectory() ? "/" : ""}`, dir);
      return e.isDirectory() ? all(p) : /\.tsx?$/.test(e.name) ? [p] : [];
    });
  const guide = new URL("../src/radio/guide.ts", import.meta.url).href;
  // each sentence of the guide, whole: a copy of one elsewhere would say a band's line twice
  const heads = texts.flatMap((t) => t.split(/(?<=\.)\s+/)).filter((h) => h.length >= 24);
  assert.ok(heads.length >= 15);
  for (const f of all(new URL("../src/", import.meta.url))) {
    if (f.href === guide) continue;
    const s = readFileSync(f, "utf8");
    for (const h of heads)
      assert.ok(!s.includes(h), `${f.pathname.split("/src/")[1]} repeats "${h}"`);
  }
});

test("plain words: no frequencies of its own, no region named, nothing about breaking into anything", () => {
  for (const t of texts) {
    assert.doesNotMatch(t, /\d\s*(k|M|G)Hz/, t);
    assert.doesNotMatch(t, /encrypt|decrypt|decod|protected|\btry\b/i, t);
    assert.doesNotMatch(t, /Europe|America|\bUS\b|Japan|Canada/, t);
    // a term a newcomer may not know is said with what it is
    assert.doesNotMatch(t, /\bblock\b|working channel|below the noise/, t);
    if (/repeaters/.test(t))
      assert.match(
        t,
        /repeaters[^.]*(on high ground|stations on high ground)[^.]*pass a voice on/,
        t,
      );
  }
});

// The catalogue as the server gives it (GET /radio/antenna_kinds), made up: each kind with a length
// by its size rule, each of a fixed size made for (`tuned`) the bands it is listed under in the
// guide but one, which the catalogue says it is only near.
const SIZE = (label, min_cm, max_cm, default_cm) => ({
  min_cm,
  max_cm,
  step_cm: 1,
  default_cm,
  label,
});
const listed = (key) =>
  DIAL.filter((b) => (G.GUIDE[b.id].antennas ?? []).includes(key)).map((b) => b.id);
const fixed = (key, name, extra = {}) => ({
  key,
  name,
  group: null,
  picture: key,
  size: null,
  suits_mhz: null,
  weak_mhz: null,
  note: null,
  reach: listed(key).map((band) => ({
    band,
    level: "likely",
    why: "",
    score: null,
    fit: key === "discone" && band === "airband" ? "near" : "tuned",
  })),
  ...extra,
});
// the lengths to set as the server gives them per band (`set_cm`), made up for the test
const SET = { fm: 75, "fm-japan": 90, airband: 60, marine: 45, "2m": 50, "70cm": 17 };
const CAT = [
  {
    key: "dipole",
    name: "Rabbit ears",
    group: null,
    picture: "dipole",
    size: SIZE("per arm", 10, 100, 52),
    suits_mhz: null,
    weak_mhz: null,
    note: null,
    reach: [],
    set_cm: SET,
  },
  {
    key: "rod",
    name: "Telescopic rod",
    group: null,
    picture: "rod",
    size: SIZE("length", 15, 150, 75),
    suits_mhz: null,
    weak_mhz: null,
    note: null,
    reach: [],
    set_cm: SET,
  },
  {
    key: "whip",
    name: "Magnetic whip",
    group: null,
    picture: "whip",
    size: SIZE("length", 5, 150, 50),
    suits_mhz: null,
    weak_mhz: null,
    note: null,
    reach: [],
    set_cm: SET,
  },
  fixed("rubber", "Rubber stick"),
  fixed("fm", "Wire T for FM"),
  fixed("discone", "Discone"),
  fixed("wire", "Long wire"),
  fixed("yagi", "Rooftop TV aerial"),
  fixed("glass-amateur", "For amateur radio, 2 m and 70 cm", {
    group: "White fibreglass stick",
    picture: "glass",
  }),
  fixed("glass-marine", "For boats (marine radio)", { group: "White fibreglass stick" }),
];

test("antennas only for open radio, from the server's catalogue: a length where it gives one for the band, a fixed one only where it is made for the band", () => {
  for (const b of DIAL) {
    const g = G.GUIDE[b.id],
      got = G.guideAntennas(b, CAT);
    if (b.privacy === "private" || b.privacy === "digital") {
      assert.equal(g.antennas, undefined, b.id);
      assert.equal(g.tip, undefined, b.id);
      assert.deepEqual(got, []);
      continue;
    }
    // each shown is in the catalogue and either takes a length or is made for the band
    for (const a of got)
      assert.ok(
        a.kind.size ? a.cm === a.kind.set_cm[b.id] : G.madeFor(a.kind, b.id),
        `${b.id} ${a.kind.key}`,
      );
  }
  const at = (id, kinds = CAT) => G.guideAntennas(band(id), kinds).map((a) => a.words);
  assert.deepEqual(at("fm"), [
    "Rabbit ears, each arm about 75 cm",
    "Telescopic rod, about 75 cm",
    "Wire T for FM",
  ]);
  assert.deepEqual(at("fm-japan"), [
    "Rabbit ears, each arm about 90 cm",
    "Telescopic rod, about 90 cm",
  ]);
  assert.equal(at("airband")[0], "Rabbit ears, each arm about 60 cm");
  assert.ok(
    !at("airband").some((w) => /Discone/.test(w)),
    "only near, as the catalogue says: not listed",
  );
  assert.deepEqual(at("marine"), [
    "Rabbit ears, each arm about 45 cm",
    "Magnetic whip, about 45 cm",
    "Fibreglass stick for boats (marine radio)",
  ]);
  assert.equal(at("2m")[0], "Rabbit ears, each arm about 50 cm");
  assert.equal(at("70cm")[0], "Rabbit ears, each arm about 17 cm");
  assert.deepEqual(at("fm", []), [], "no antennas listed until the catalogue is in");
  // the length is the server's: a band it gives none for leaves that kind out; the page works out none
  const noAir = CAT.map((k) =>
    k.key === "dipole" ? { ...k, set_cm: { ...SET, airband: undefined } } : k,
  );
  assert.ok(!at("airband", noAir).some((w) => /Rabbit ears/.test(w)));
  assert.deepEqual(
    at(
      "fm",
      CAT.map((k) => (k.size ? { ...k, set_cm: null } : k)),
    ),
    ["Wire T for FM"],
  );
  assert.equal(
    at(
      "fm",
      CAT.map((k) => (k.key === "rod" ? { ...k, set_cm: { ...SET, fm: 80 } } : k)),
    )[1],
    "Telescopic rod, about 80 cm",
  );
  assert.equal("quarterWave" in G, false);
  assert.doesNotMatch(src("guide.ts"), /7500|quarterWave/);
  // the page keeps no kinds of its own: the guide reads the catalogue, fetched once
  assert.doesNotMatch(src("guide.ts"), /\bKINDS\b|rangesOf|bySize/);
  assert.match(
    src("BandGuide.tsx"),
    /const useKinds = \(\) => useCatalogue\(undefined\)\?\.antenna_kinds \?\? NO_KINDS;/,
  );
});
test("what Wavescribe does, from the class's rules as the server sends them", () => {
  const does = (id, p = POLICIES, r = RET) => G.doesWords(band(id), p, r);
  assert.equal(does("fm"), "Words kept as long as everything else, sound 7 days.");
  assert.equal(does("2m"), "Words kept 7 days; no sound.");
  assert.equal(does("marine"), "Words kept 3 days; no sound.");
  assert.equal(does("pmr446"), "Shown live; nothing kept.");
  // a changed rule changes the sentence
  const changed = {
    ...POLICIES,
    amateur: { needs_ack: false, text_days: 30, audio: true },
    private: { needs_ack: true, text_days: 2, audio: false },
  };
  assert.equal(does("70cm", changed), "Words kept 30 days, sound 7 days.");
  assert.equal(
    does("70cm", changed, { recording: true, audio_days: 30, text_days: null }),
    "Words and sound kept 30 days.",
  );
  assert.equal(does("pmr446", changed), "Words kept 2 days; no sound.");
  assert.equal(
    does("fm", POLICIES, { recording: false, audio_days: 7, text_days: null }),
    "Words kept as long as everything else; no sound.",
  );
  // digital: the server's fact, the same for every digital band, and no promise of more
  for (const id of ["dab", "dvbt", "adsb", "digital-emergency", "cellular", "gnss"].filter(band))
    assert.equal(does(id), K.defaults.digital.fact, id);
  assert.doesNotMatch(src("guide.ts"), /can't read it|\byet\b.*signal/);
});

test("that listening to the class asks first is said at the tick, not in the band's guide; only that it was confirmed, beside the way to take it back", () => {
  const asks = (id, p = POLICIES) => G.asksWords(band(id), p);
  assert.equal(asks("airband"), null);
  assert.equal(asks("pmr446"), null);
  assert.equal(asks("fm"), null);
  assert.equal(asks("2m"), null);
  for (const id of ["dab", "digital-emergency", "cellular"]) assert.equal(asks(id), null);
  // confirmed: said so, and nothing asks again
  assert.equal(
    asks("airband", policiesOf(K.policies, confirmationsWith(["utility"]))),
    "You confirmed this kind.",
  );
  assert.equal(
    asks("pmr446", policiesOf(K.policies, confirmationsWith(["private"]))),
    "You confirmed this kind.",
  );
  // the take-back beside it, where the screen can ask for the radio view again, saying what stopped
  const guide = readFileSync(new URL("../src/radio/BandGuide.tsx", import.meta.url), "utf8");
  assert.match(
    guide,
    /const p = policies\[band\.privacy\],\s+confirmed = !!p\?\.needs_ack && !p\.asks && !kindFact\(policies, band\.privacy\);/,
  );
  assert.match(
    guide,
    /\{confirmed && onChanged &&\s+\(?\s*<>(?:\s+|\s*\{" "\}\s*)<Button size="sm" variant="ghost" busy=\{busy\} onClick=\{takeBack\}>\s*Take it back\s*<\/Button>\s*<\/>\s*\)?\s*\}/,
  );
  assert.match(
    guide,
    /setSaid\(\{\s+text: r\.withdrawn\s+\? stoppedWords\(r\.name, r\.stopped\)\s+: "It wasn't confirmed: nothing changed\.",\s+bad: false,?\s+\}\);/,
  );
  assert.match(
    readFileSync(new URL("../src/radio/Panel.tsx", import.meta.url), "utf8"),
    /<GuideLines\s+key=\{b\.id\}\s+band=\{b\}\s+policies=\{p\.policies\}\s+retention=\{p\.retention\}\s+onChanged=\{p\.onChanged\}\s+\/>/,
  );
  assert.equal(G.reachWords(band("fm")), "The small USB receiver reaches it.");
  // none here reaches it: why, in the server's words (the band's reach_note), as
  // bandplan.to_dict gives it for medium wave on an R820T and on one that hasn't said its tuner
  const mw = { id: "mw", start_mhz: 0.531, stop_mhz: 1.602, privacy: "broadcast" };
  const onA =
    "Medium wave (AM broadcast) needs a receiver that reaches medium wave and shortwave, such as an RTL-SDR Blog V4, and none here does.";
  const unsaid =
    "Medium wave (AM broadcast) needs a receiver that reaches medium wave and shortwave, such as an RTL-SDR Blog V4, and none here does (Receiver A hasn't said which tuner it has yet: a check of the setup reads it).";
  assert.equal(G.reachWords({ ...mw, tunable: false, tunable_by: [], reach_note: onA }), onA);
  assert.equal(G.reachWords({ ...mw, tunable: false, reach_note: unsaid }), unsaid);
  // reached (receiver C, a V4): the server's null, and the line says so
  assert.equal(
    G.reachWords({ ...mw, tunable: true, tunable_by: ["c"], reach_note: null }),
    "The small USB receiver reaches it.",
  );
  // the page keeps no copy of the refusal's words, nor a second wording of its own
  assert.doesNotMatch(src("guide.ts"), /upconverter|RTL-SDR Blog|No receiver here reaches it/);
});

test("the same piece wherever a band is chosen: beside the scale, in Selected, under a phone's row and At X MHz", () => {
  const guide = src("BandGuide.tsx"),
    map = src("Map.tsx"),
    screen = src("Screen.tsx"),
    panel = src("Panel.tsx"),
    list = src("List.tsx"),
    none = src("NoReceiver.tsx");
  // the names on the greyed scale are buttons that say so, the chosen one marked
  assert.match(
    map,
    /<button\s+type="button"\s+className=\{`rd-blab\$\{on \? " sel" : ""\}[^`]*`\}\s+aria-pressed=\{on\}\s*aria-controls=\{on \? "rd-guide" : undefined\}\s+onClick=\{\(\) => p\.onSel\(on \? null : \{ t: "band", id: b\.id \}\)\}/,
  );
  // with no receiver: in place of what a receiver is, the note (and the offer) staying under it
  assert.match(
    screen,
    /head=\{\s*chosen \?\s+\(?\s*<BandCard\s+key=\{chosen\.id\}\s+band=\{chosen\}/,
  );
  assert.match(
    screen,
    /if \(e\.key === "Escape" && chosen\) \{\s+e\.stopPropagation\(\);\s+close\(\);\s+\}/,
  );
  assert.match(none, /\{head \?\? \(\s*<>\s*<Picture which=\{PICTURES\.main\}/);
  assert.ok(none.indexOf("{head ??") < none.indexOf('className="rd-none-note"'));
  assert.match(guide, /aria-label=\{`Close \$\{bandLabel\(band\)\}`\}/);
  // in Selected: the guide in place of the band's line and keep line
  assert.match(
    panel,
    /<GuideLines\s+key=\{b\.id\}\s+band=\{b\}\s+policies=\{p\.policies\}\s+retention=\{p\.retention\}\s+onChanged=\{p\.onChanged\}\s+\/>/,
  );
  assert.doesNotMatch(panel, /keepText\(b\.privacy, "band"/);
  // a phone: the bands as rows opening beneath, and a fold under At X MHz, closed at first
  assert.match(list, /list=\{<BandRows bands=\{onDial\(v\.bands\)\}/);
  assert.match(
    list,
    /\{b && <BandFold band=\{b\} policies=\{v\.policies\} retention=\{ret\} \/>\}/,
  );
  assert.match(guide, /aria-expanded=\{on\}\s+aria-controls=\{`rd-gl-\$\{b\.id\}`\}/);
  assert.match(guide, /<Fold id="radio\.at\.guide" summary=\{`About \$\{bandLabel\(band\)\}`\}/);
  // pictures from the set, never a link to buy or a price
  assert.doesNotMatch(guide, /€|\$\d|href=/);
});
