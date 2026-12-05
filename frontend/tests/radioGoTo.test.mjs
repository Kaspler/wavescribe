// Go to a frequency: what a person types, read as MHz, or why it can't be gone to; and the same
// typed into the listening bar's field in kHz, Enter pressed: where it goes, or what the bar says.
import { inside, page, render, text } from "./render.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { goTo, goToHint } from "../src/radio/goto.ts";

const ONE = [[[24, 1766]]];
const THREE = [[[24, 1766]], [[24, 1766]], [[24, 1766]]];

test("takes a frequency as a person types it, in MHz to the hertz", () => {
  for (const [typed, mhz] of [
    ["101.5", 101.5],
    ["101,5", 101.5],
    ["101.5 MHz", 101.5],
    ["101.5mhz", 101.5],
    ["  101.5  ", 101.5],
    ["446.00625", 446.00625],
    ["145500 kHz", 145.5],
    ["145 500 kHz", 145.5],
    ["145500khz", 145.5],
    ["1.09 GHz", 1090],
    ["1090", 1090],
    ["92", 92],
    ["92.", 92],
    ["162025000 Hz", 162.025],
    ["118.0000001", 118],
  ])
    assert.deepEqual(goTo(typed, THREE), { mhz }, typed);
});

test("with a receiver that reaches medium wave and shortwave, kHz is said by its unit and a bare number is MHz", () => {
  const V4 = [[[0.5, 1766]]];
  for (const [typed, mhz] of [
    ["1440 kHz", 1.44],
    ["1440k", 1.44],
    ["1440 k", 1.44],
    ["1440 KHZ", 1.44],
    ["6070k", 6.07],
    ["6.07", 6.07],
    ["0.5", 0.5],
    ["1440", 1440],
  ])
    assert.deepEqual(goTo(typed, V4), { mhz }, typed);
  assert.deepEqual(goTo("400k", V4), {
    error: "400 kHz is below what the receiver reaches: 0.5 to 1766 MHz.",
  });
  // without an upconverter, medium wave is below what it reaches
  assert.deepEqual(goTo("1440k", ONE), {
    error: "1440 kHz is below what the receiver reaches: 24 to 1766 MHz.",
  });
});

test("in a field in kHz, a bare number is kHz where in reach, else MHz; neither, both said", () => {
  const V4 = [[[0.5, 1766]]],
    PLAIN = [[[24, 1766]]];
  const inKhz = (reaches) => ({ unit: "kHz", reaches });
  for (const [typed, reaches, mhz] of [
    ["6040", V4, 6.04],
    ["6040.5", V4, 6.0405],
    ["1440", V4, 1.44],
    // 94.1 kHz is below what a V4 reaches: 94.1 MHz, as a bare number always was
    ["94.1", V4, 94.1],
    ["9.5", V4, 9.5],
    // 11 m on a plain receiver shows in kHz too
    ["27185", PLAIN, 27.185],
    ["27.185", PLAIN, 27.185],
    ["94.1", PLAIN, 94.1],
    // no receiver known: as the field reads it
    ["6040", [], 6.04],
  ])
    assert.deepEqual(goTo(typed, [], [], inKhz(reaches)), { mhz }, `${typed} ${reaches}`);
  // a unit of its own is read as typed
  assert.deepEqual(goTo("6.04 MHz", [], [], inKhz(PLAIN)), { mhz: 6.04 });
  assert.deepEqual(goTo("94.1k", [], [], inKhz(V4)), { mhz: 0.0941 });
  // in reach neither way: both readings said
  assert.deepEqual(goTo("6040", [], [], inKhz(PLAIN)), {
    error: "Neither 6040 kHz nor 6040 MHz is in reach: the receiver reaches 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("6040", [], [], inKhz([...PLAIN, ...PLAIN])), {
    error: "Neither 6040 kHz nor 6040 MHz is in reach: the receivers reach 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("abc", [], [], inKhz(V4)).error, goTo("abc", []).error);
});

test("nothing typed is nothing; anything else that isn't a frequency is said so, plainly", () => {
  assert.equal(goTo("", THREE), null);
  assert.equal(goTo("   ", THREE), null);
  for (const typed of [
    "abc",
    "101.5 FM",
    "FM 101.5",
    "-5",
    "1.0.1",
    "101 5",
    "ch 3",
    "101,5,5",
    "1e3",
  ]) {
    const r = goTo(typed, THREE);
    assert.ok(r && "error" in r, typed);
    assert.match(
      r.error,
      /^“.+” isn't a frequency\. Type one such as 101\.5 or 145500 kHz\.$/,
      typed,
    );
  }
  assert.equal(
    goTo("a very long thing that is not a frequency at all", THREE).error,
    "“a very long thing that…” isn't a frequency. Type one such as 101.5 or 145500 kHz.",
  );
});

test("a comma before three digits is a decimal mark when that is in reach, else said as a thousands mark", () => {
  assert.deepEqual(goTo("101,500", THREE), { mhz: 101.5 }); // as many write 101.5
  assert.deepEqual(goTo("145,500 kHz", THREE), {
    error:
      "145.5 kHz is below what the receivers reach: 24 to 1766 MHz. If you meant 145500 kHz, type it without the comma.",
  });
  assert.deepEqual(goTo("1,090 MHz", THREE), {
    error:
      "1.09 MHz is below what the receivers reach: 24 to 1766 MHz. If you meant 1090 MHz, type it without the comma.",
  });
  // out of reach either way: no hint; and only a comma before exactly three digits is one
  assert.deepEqual(goTo("3,500 kHz", THREE), {
    error: "3.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("14,50 kHz", THREE), {
    error: "14.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
});

test("past what the receivers reach, it says so and what they reach", () => {
  assert.deepEqual(goTo("7.1", THREE), {
    error: "7.1 MHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("2400", THREE), {
    error: "2400 MHz is above what the receivers reach: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("2.4 GHz", ONE), {
    error: "2.4 GHz is above what the receiver reaches: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("145.5 kHz", THREE), {
    error: "145.5 kHz is below what the receivers reach: 24 to 1766 MHz.",
  });
  // a number too high for MHz that is in reach as kHz: what to type for it, and the kHz offered
  assert.deepEqual(goTo("145500", THREE), {
    error:
      "145500 MHz is above what the receivers reach: 24 to 1766 MHz. If you meant 145500 kHz, type 145500k.",
    offer: { mhz: 145.5, words: null },
  });
  // a gap between what the tuners reach, and reaches joined across receivers
  const gap = [
    [
      [52, 1100],
      [1250, 2200],
    ],
    [[24, 1766]],
  ];
  assert.deepEqual(goTo("1900", gap), { mhz: 1900 });
  assert.deepEqual(goTo("2300", gap), {
    error: "2300 MHz is above what the receivers reach: 24 to 2200 MHz.",
  });
  const holes = [
    [
      [52, 1100],
      [1250, 2200],
    ],
  ];
  assert.deepEqual(goTo("1200", holes), {
    error: "No receiver reaches 1200 MHz: it reaches 52 to 1100 and 1250 to 2200 MHz.",
  });
  assert.deepEqual(goTo("30", holes), {
    error: "30 MHz is below what the receiver reaches: 52 to 1100 and 1250 to 2200 MHz.",
  });
  // the ends are in reach; with no receiver known, anything is taken
  assert.deepEqual(goTo("24", THREE), { mhz: 24 });
  assert.deepEqual(goTo("1766", THREE), { mhz: 1766 });
  assert.deepEqual(goTo("3000", []), { mhz: 3000 });
});

test("the field sits at the head of the dial and in the phone list's head, typed into in spite of the dial's no-select", () => {
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  const list = readFileSync(new URL("../src/radio/List.tsx", import.meta.url), "utf8");
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  assert.match(screen, /head=\{\s*<GoTo\s/);
  assert.match(list, /<Head\s+remote=\{false\}[\s\S]*?>\s*<GoTo\s+/);
  // the remote reader's head has none
  assert.match(list, /<Head remote \/>/);
  assert.match(css, /\.rd-dial \.rd-goto \.input \{[^}]*user-select: text/);
  // a frequency is shown as a click would show it, and nothing more: no hearing, no move
  const go = screen.slice(screen.indexOf("const goTo = "), screen.indexOf("const heard = v.heard"));
  assert.match(go, /setSel\(\{ t: "freq", mhz \}\)/);
  assert.doesNotMatch(go, /ear\.|send\(|onTravel/);
});

test("a frequency gone to is named to the hertz it needs, the same in the panel, the phone list's heading, what a screen reader hears and the bar", async () => {
  const { fmtMhz } = await import("../src/radio/words.ts");
  assert.equal(fmtMhz(goTo("446.00625", THREE).mhz, "nfm"), "446.00625");
  assert.equal(fmtMhz(goTo("145500 kHz", THREE).mhz, "nfm"), "145.500");
  assert.equal(fmtMhz(goTo("92,35", THREE).mhz, "wfm"), "92.35");
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  // the panel's heading is fmtMhz's; the list's heading and both spoken lines too
  assert.match(src("radio/Panel.tsx"), /const f = fmtMhz\(p\.mhz, mode\)/);
  // (words.ts mhzWords is fmtMhz's, with kHz beside below 30 MHz)
  assert.match(src("radio/List.tsx"), /title=\{`At \$\{mhzWords\(mhz, mode, b\?\.id\)\}`\}/);
  assert.match(src("radio/List.tsx"), /return `\$\{fmtMhz\(mhz, /);
  assert.match(src("radio/Screen.tsx"), /return `\$\{fmtMhz\(mhz, b\?\.mode\)\} MHz/);
  // and the bar names what it plays with the Radio screen's words, not another rounding
  const { tunerFigure } = await import("../src/radio/words.ts");
  assert.equal(tunerFigure(goTo("446.00625", THREE).mhz, "nfm", null).shown, "446.00625");
});

test("a bare number stays MHz: the kHz its digits name is offered, never taken, and below a receiver's reach the server says why", async () => {
  const V4 = [[[0.5, 1766]]];
  // the band plan as the server gives it
  const bands = [
    { id: "mw", start_mhz: 0.531, stop_mhz: 1.602, reach_note: null },
    { id: "sw-49m", start_mhz: 5.9, stop_mhz: 6.2, reach_note: null },
    { id: "20m", start_mhz: 14.0, stop_mhz: 14.35, reach_note: null },
    { id: "fm", start_mhz: 87.5, stop_mhz: 108, reach_note: null },
  ];
  // 1440 is in reach as MHz and goes there; the medium wave channel its digits name is offered
  assert.deepEqual(goTo("1440", V4, bands), {
    mhz: 1440,
    offer: { mhz: 1.44, words: "Meant 1440 kHz, medium wave?" },
  });
  // 6070 is past 1766 MHz: said so, what to type, and the kHz offered
  assert.deepEqual(goTo("6070", V4, bands), {
    error:
      "6070 MHz is above what the receiver reaches: 0.5 to 1766 MHz. If you meant 6070 kHz, type 6070k.",
    offer: { mhz: 6.07, words: null },
  });
  // in reach as MHz, its kHz offered only on a broadcast band below 30 MHz, for a bare number
  assert.deepEqual(goTo("1700", V4, bands), { mhz: 1700 });
  assert.deepEqual(goTo("101.5", V4, bands), { mhz: 101.5 });
  assert.deepEqual(goTo("1440 MHz", V4, bands), { mhz: 1440 });
  assert.deepEqual(goTo("1440", ONE, bands), { mhz: 1440 });
  // below a receiver's reach, in a band none here reaches: the server's sentence (reach_note)
  // (bandplan.to_dict's for 49 m with only an R820T here)
  const said =
    "Shortwave broadcast, 49 m needs a receiver that reaches shortwave, such as an RTL-SDR Blog V4, and none here does.";
  const unreached = bands.map((b) => (b.id === "sw-49m" ? { ...b, reach_note: said } : b));
  assert.deepEqual(goTo("6.07", ONE, unreached), { error: said });
  assert.deepEqual(goTo("6070k", ONE, unreached), { error: said });
  // outside every band, the page's line, its numbers from the receivers' own tunes_mhz as the
  // server sends them (radio/data reachOf), never a fixed reach: a V4L, then a plain R820T
  const { reachOf } = await import("../src/lib/reach.ts");
  const v4l = [reachOf([[0.5, 1766]])],
    r820t = [reachOf([[24, 1766]])];
  assert.deepEqual(goTo("0.3", v4l, unreached), {
    error: "0.3 MHz is below what the receiver reaches: 0.5 to 1766 MHz.",
  });
  assert.deepEqual(goTo("1800 MHz", v4l, unreached), {
    error: "1800 MHz is above what the receiver reaches: 0.5 to 1766 MHz.",
  });
  assert.deepEqual(goTo("3", r820t, unreached), {
    error: "3 MHz is below what the receiver reaches: 24 to 1766 MHz.",
  });
  assert.deepEqual(goTo("1800 MHz", r820t, unreached), {
    error: "1800 MHz is above what the receiver reaches: 24 to 1766 MHz.",
  });
  // both on the page: what they reach together
  assert.deepEqual(goTo("0.3", [...v4l, ...r820t], unreached), {
    error: "0.3 MHz is below what the receivers reach: 0.5 to 1766 MHz.",
  });
  // the field is given each receiver's tunes_mhz
  assert.match(
    readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8"),
    /reaches=\{v\.receivers\.map\(\(rx\) => rx\.tunes_mhz\)\}/,
  );
  // the field's hint says kHz where a receiver reaches medium wave and shortwave
  assert.equal(goToHint(V4), "101.5 or 1440k");
  assert.equal(goToHint(THREE), "101.5 MHz");
  // the offer is a button in Go to and in the bar; the bar reads as Go to does
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  const field = src("radio/GoToField.tsx");
  assert.match(field, /placeholder=\{goToHint\(reaches\)\}/);
  assert.match(field, /onClick=\{\(\) => take\(offer\)\}>\s*Go there\s*<\/button>/);
  for (const f of ["radio/Screen.tsx", "radio/List.tsx"])
    assert.match(src(f), /bands=\{v\??\.bands/, f);
  const bar = src("components/NowPlaying.tsx");
  // the bar asks the server whether it is reached, never says the page's own reach line: the
  // server's sentence first, then the offer
  // the kHz offered only where a receiver here reaches it (1440 with only an R820T: none)
  assert.match(bar, /const offer = reached\?\.offer;/);
  assert.doesNotMatch(bar, /g\.offer \?\?/);
  assert.match(bar, /barSay\(offered \? `\$\{t\} \$\{offered\}` : t, undefined, goThere\)/);
  assert.match(bar, /\{ label: "Go there", run: \(\) => hearTyped\(`\$\{khz\}k`\) \}/);
});

/** The element of `type` in a tree a component returned, else null. */
function findIn(node, type) {
  if (Array.isArray(node)) {
    for (const n of node) {
      const got = findIn(n, type);
      if (got) return got;
    }
    return null;
  }
  if (!node || typeof node !== "object") return null;
  return node.type === type ? node : findIn(node.props?.children, type);
}

/** The bar's frequency field at 6030 kHz, a receiver there reaching 0.5 to 1766 MHz: a number
 * typed into it and Enter pressed, as a person does; where the ear is asked to go, and what the
 * bar says. NowPlaying and TuneField are called by a probe that draws nothing (mount.mjs), so
 * their own handlers and state run; the input's events are the few fields they read. */
async function typedInBar(t, typed) {
  const { mount, settle } = await import("./mount.mjs");
  const { NowPlaying } = await page("components/NowPlaying.tsx");
  const { TuneField } = await page("components/TuneField.tsx");
  const { barSay } = await page("components/barSaid.ts");
  const { S } = await page("lib/live.ts");
  const { A } = await page("lib/audio.ts");
  const was = { manage: S.manage, status: S.status, playing: A.playing, fetch: globalThis.fetch };
  const at = {
    mhz: 6.03,
    mode: "am",
    squelch_db: null,
    receiver: "a",
    kept: null,
    privacy: "broadcast",
    band: "sw-49m",
    retention: "not kept until you keep it",
    signal_db: -42.5,
    squelch_open: null,
    rds: null,
    started: 1000,
    stopped: null,
  };
  const asked = [];
  globalThis.fetch = async (url, init) => {
    const body = init.body ? JSON.parse(init.body) : null;
    if (`${init.method} ${url}` === "POST /api/v1/radio/ear") asked.push(body.mhz);
    const answer =
      url === "/api/v1/radio"
        ? { bands: [], receivers: [{ id: "a", tunes_mhz: [[0.5, 1766]] }] }
        : { ...at, mhz: body?.mhz ?? at.mhz };
    return new Response(JSON.stringify(answer), { status: 200 });
  };
  S.manage = {};
  S.status = { ear: at };
  A.playing = "ear";
  const seen = {};
  const Probe = () => {
    seen.field = TuneField(findIn(NowPlaying(), TuneField).props);
    return null;
  };
  const bar = await mount(Probe);
  t.after(async () => {
    await bar.unmount();
    barSay("");
    Object.assign(S, { manage: was.manage, status: was.status });
    A.playing = was.playing;
    globalThis.fetch = was.fetch;
  });
  const input = () => findIn(seen.field, "input").props;
  await settle(() => input().onChange({ target: { value: typed } }));
  assert.equal(input().value, typed);
  const target = { value: input().value, blur: () => input().onBlur() };
  await settle(() =>
    input().onKeyDown({ key: "Enter", preventDefault() {}, currentTarget: target }),
  );
  await settle();
  const said = inside(render(NowPlaying), "span", "np-told").map(text);
  return { asked, said };
}

test("typed in the bar's kHz, a bare number in reach as kHz goes to that kHz", async (t) => {
  assert.deepEqual(await typedInBar(t, "6040"), { asked: [6.04], said: [] });
});

test("typed in the bar's kHz, 94.1 out of kHz reach goes to 94.1 MHz", async (t) => {
  assert.deepEqual(await typedInBar(t, "94.1"), { asked: [94.1], said: [] });
});

test("typed in the bar's kHz, in reach neither way: said, not gone to", async (t) => {
  const { asked, said } = await typedInBar(t, "0.2");
  assert.deepEqual(asked, []);
  assert.equal(said.length, 1);
  assert.match(said[0], /^Neither 0\.2 kHz nor 0\.2 MHz is in reach/);
});
