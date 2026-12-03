// Radio · Caught: what the receivers wrote down without adding it as a station, of the kinds the
// server's table shows there now, from the same catches and notes as Find's Caught here; Hear it
// only where the sound is kept; its own address; in the panel beside the map and in the narrow
// list. Made-up frequencies and words only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const {
  CAUGHT_FILTER,
  CAUGHT_HASH,
  caughtBands,
  caughtLead,
  caughtSettings,
  caughtSpots,
  emptyWords,
  hiddenBy,
  isOpen,
  noWords,
  soundOf,
  timesWords,
  wordsOf,
} = await import("../src/radio/caught.ts");
const { K, rulesWith } = await import("./kindTable.mjs");

// the server's table by default: open radio shown; walkie-talkies only once their words are kept;
// digital radio has its fact
const R = rulesWith();
const spotsOf = (list, notes, hours, now, f = CAUGHT_FILTER, rules = R) =>
  caughtSpots(list, notes, hours, now, f, rules);
const bandsOf = (list, hours, now, chosen = null) => caughtBands(list, hours, now, chosen, R);
const hidden = (list, hours, now, f) => hiddenBy(list, hours, now, f, R);

const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");
const NOW = 1_800_000_000;
let n = 0;
const said = (text, audio) => ({
  id: ++n,
  t: NOW,
  language: "en",
  text,
  translations: {},
  ...(audio === undefined ? {} : { audio }),
});
const caught = (mhz, privacy, utterances, ago = 60, more = {}) => ({
  id: ++n,
  station: "watch.example",
  freq_hz: Math.round(mhz * 1e6),
  mhz,
  t_start: NOW - ago,
  t_end: NOW - ago + 8,
  duration: 8,
  mode: "nfm",
  band: "example-band",
  channel: null,
  label: "",
  snr_db: 12,
  peak_db: -30,
  voice: null,
  reason: "voice",
  privacy,
  utterances,
  ...more,
});

test("only the kinds the table shows in Caught now, with speech in it: walkie-talkies once their words are kept, never digital radio, never silence", () => {
  const list = [
    caught(100.1, "amateur", [said("Example words on an open channel")]),
    caught(100.2, "private", [said("Someone talking")]),
    caught(100.3, "digital", [said("noise")]),
    caught(100.4, "amateur", [said("  ")]),
    caught(100.5, "amateur", [], 60, { voice: true }),
    caught(100.6, null, [said("No class said")]),
  ];
  const spots = spotsOf(list, [], 24, NOW);
  assert.deepEqual(
    spots.map((s) => s.mhz),
    [100.1, 100.5],
  );
  assert.equal(isOpen("private", R), false);
  assert.equal(isOpen("digital", R), false);
  assert.equal(isOpen(undefined, R), false);
  assert.equal(isOpen("amateur", R), true);
  assert.equal(isOpen("amateur", null), false, "no table: nothing shown");
  // the person kept more of walkie-talkies (their own choice, in Settings): theirs show too
  const kept = structuredClone(R);
  kept.private.offers.caught = { now: true, after: "keep_more", fact: null };
  assert.deepEqual(
    spotsOf(list, [], 24, NOW, CAUGHT_FILTER, kept).map((s) => s.mhz),
    [100.1, 100.2, 100.5],
  );
});

test("by frequency, newest first, in the range asked; a note made here wins over the catch's own", () => {
  const list = [
    caught(100.1, "amateur", [said("Older")], 7200),
    caught(100.2, "amateur", [said("Newest")], 30, { name: "Came with it", tags: ["old"] }),
    caught(100.1, "amateur", [said("Newer")], 600),
    caught(100.3, "amateur", [said("Two days ago")], 2 * 86400),
  ];
  const spots = spotsOf(
    list,
    [{ freq_hz: 100_200_000, name: "Example Harbour", note: "Calls at dawn", tags: ["boats"] }],
    24,
    NOW,
  );
  assert.deepEqual(
    spots.map((s) => s.mhz),
    [100.2, 100.1],
  );
  assert.deepEqual(spots[1].catches.map(wordsOf), ["Newer", "Older"]);
  assert.equal(spots[0].name, "Example Harbour");
  assert.deepEqual(spots[0].tags, ["boats"]);
  assert.deepEqual(
    spotsOf(list, [], 1, NOW).map((s) => s.mhz),
    [100.2, 100.1],
  );
  assert.equal(spotsOf(list, [], 168, NOW).length, 3);
});

test("Caught's filters: a band, and with speech only (as it opens), the old page's two", () => {
  const list = [
    caught(156.8, "amateur", [said("Example call on a ship's channel")], 60, { band: "marine" }),
    caught(156.9, "amateur", [], 120, { band: "marine", voice: false }),
    caught(120.5, "amateur", [said("Example words from the tower")], 90, { band: "airband" }),
    caught(145.5, "amateur", [], 4000, { band: "2m", voice: null }),
    caught(446.03125, "private", [said("Someone talking")], 60, { band: "pmr446" }),
  ];
  assert.deepEqual(CAUGHT_FILTER, { band: null, speech: true });
  assert.deepEqual(
    spotsOf(list, [], 24, NOW).map((s) => s.mhz),
    [156.8, 120.5],
  );
  assert.deepEqual(
    spotsOf(list, [], 24, NOW, { band: "marine", speech: true }).map((s) => s.mhz),
    [156.8],
  );
  assert.deepEqual(
    spotsOf(list, [], 24, NOW, { band: "marine", speech: false }).map((s) => s.mhz),
    [156.8, 156.9],
  );
  assert.deepEqual(spotsOf(list, [], 24, NOW, { band: null, speech: false }).length, 4);
  // the bands with open radio caught in the range; never private radio's; one chosen stays listed
  assert.deepEqual(bandsOf(list, 24, NOW), ["marine", "airband", "2m"]);
  assert.deepEqual(bandsOf(list, 1, NOW), ["marine", "airband"]);
  assert.deepEqual(bandsOf(list, 1, NOW, "2m"), ["marine", "airband", "2m"]);
  // a catch without words says why
  assert.equal(noWords({ voice: true, utterances: [] }), "Speech; no words written down.");
  assert.equal(noWords({ voice: false, utterances: [] }), "No speech in it.");
  assert.equal(noWords({ voice: null, utterances: [] }), "Not checked for speech.");
});

test("the empty sentence names the filter that hid everything", () => {
  const list = [
    caught(120.5, "amateur", [said("Example words from the tower")], 90, { band: "airband" }),
    caught(156.9, "amateur", [], 120, { band: "marine", voice: false }),
  ];
  assert.equal(hidden(list, 1, NOW, CAUGHT_FILTER), null);
  assert.equal(hidden([], 1, NOW, CAUGHT_FILTER), null);
  // Ships chosen: only a catch without speech there
  assert.deepEqual(hidden(list, 1, NOW, { band: "marine", speech: true }), {
    band: "marine",
    speech: true,
  });
  assert.deepEqual(hidden(list, 1, NOW, { band: "2m", speech: true }), {
    band: "2m",
    speech: false,
  });
  assert.deepEqual(hidden([list[1]], 1, NOW, CAUGHT_FILTER), { band: null, speech: true });
  assert.equal(
    emptyWords("last hour", true, null, false, null, { band: "Ships", speech: false }),
    "Nothing caught on Ships in the last hour.",
  );
  assert.equal(
    emptyWords("last hour", true, null, false, null, { band: null, speech: true }),
    "Nothing caught with speech in the last hour.",
  );
  assert.equal(
    emptyWords("last day", true, "C is watching Aircraft", false, null, {
      band: "Ships",
      speech: true,
    }),
    "Nothing caught on Ships with speech in the last day. C is watching Aircraft.",
  );
  const c = src("CaughtList.tsx");
  assert.match(c, /options=\{\[\s*\["", "All bands"\],\s+\.\.\.c\.bands\.map/);
  assert.match(
    c,
    /<Check\s+checked=\{c\.filter\.speech\}\s+onChange=\{\(speech\) => c\.setFilter\(\{ \.\.\.c\.filter, speech \}\)\}\s*>\s*With speech only\s*<\/Check>/,
  );
  // beside How far back, kept as it is: the tab's own while the page is open
  assert.ok(c.indexOf('label="How far back"') < c.indexOf('aria-label="Band"'));
  assert.match(c, /useState<CaughtFilter>\(CAUGHT_FILTER\)/);
});

test("the words in one line; none written down says so instead of a made-up quote", () => {
  assert.equal(
    wordsOf(caught(100.1, "amateur", [said(" Example "), said("words ")])),
    "Example words",
  );
  assert.equal(wordsOf(caught(100.1, "amateur", [], 60, { voice: true })), null);
});

test("Hear it only where the server says the sound is kept, and only for a kind Caught shows", () => {
  const kept = said("Kept sound", true),
    gone = said("No sound", false),
    unsaid = said("Not said");
  assert.deepEqual(soundOf(caught(100.1, "amateur", [kept, gone, unsaid]), R), [kept.id]);
  assert.deepEqual(soundOf(caught(100.1, "amateur", [gone, unsaid]), R), []);
  assert.deepEqual(soundOf(caught(100.1, "private", [said("x", true)]), R), []);
  assert.deepEqual(soundOf(caught(100.1, "digital", [said("x", true)]), R), []);
  // walkie-talkies' sound is never kept by the server's table: no Hear it even once their words are
  const more = structuredClone(R);
  more.private.offers.caught = { now: true, after: "keep_more", fact: null };
  assert.deepEqual(soundOf(caught(100.1, "private", [said("x", false)]), more), []);
  // nothing to hear: no button at all, not a disabled one
  assert.match(src("CaughtList.tsx"), /\{sound\.length > 0 && \(/);
  assert.doesNotMatch(src("CaughtList.tsx"), /disabled=\{!sound/);
});

test("its words: what it is, and each kind it doesn't show now with why, in the server's names and facts; nothing nudges", () => {
  // the kinds by the server's names (lib/kinds.ts)
  const nameOf = (c) => K.kind_names[c].name;
  const lead = caughtLead(nameOf, R);
  assert.match(
    lead,
    /^What your receivers wrote down without it being added as a station: short pieces of speech, newest first\. /,
  );
  // private radio keeps nothing by default: keeping its words at all is what it waits for
  assert.match(
    lead,
    / Not walkie-talkies, business radio and unlisted frequencies, until you confirm you may keep its words\./,
  );
  assert.deepEqual(caughtSettings(nameOf, R), [], "no setting of the person's closes it yet");
  // keeping more ticked, its words still kept no days: that setting closes it, said apart, never
  // as waiting for a tick and never as a fact
  const M = K.private_kept_more;
  const l3 = caughtLead(nameOf, M);
  assert.doesNotMatch(l3, /walkie-talkies/);
  assert.deepEqual(caughtSettings(nameOf, M), [
    `Not walkie-talkies, business radio and unlisted frequencies. ${M.private.offers.caught.setting}`,
  ]);
  assert.match(
    src("CaughtList.tsx"),
    /\{caughtSettings\(\(c\) => kindName\(S\.kindNames, c\), S\.kindRules\)\.map\(\(said\) =>\s+\(?\s*<Fragment key=\{said\}>(?:\s+|\s*\{" "\}\s*)<SettingSays says=\{said\} \/>\s*<\/Fragment>\s*\)?\s*\)\}/,
  );
  assert.match(lead, / Wavescribe doesn't decode digital radio: it shows that a signal is there\./);
  assert.doesNotMatch(lead, /aircraft|amateur|broadcast/i, "what it shows needs no line");
  // a kind waiting on listening says so
  const l2 = caughtLead(nameOf, {
    ...R,
    utility: {
      ...R.utility,
      offers: { ...R.utility.offers, caught: { now: false, after: "listen", fact: null } },
    },
  });
  assert.match(l2, / Not aircraft and ship radio, until listening to it is confirmed\./);
  // a kind that keeps some days by default waits for keeping them longer, not for keeping at all
  const l4 = caughtLead(nameOf, {
    ...R,
    amateur: {
      ...R.amateur,
      offers: { ...R.amateur.offers, caught: { now: false, after: "keep_more", fact: null } },
    },
  });
  assert.match(l4, / Not radio amateurs, until you choose keeping its words for longer\./);
  assert.equal(
    caughtLead(nameOf, null),
    "What your receivers wrote down without it being added as a station: short pieces of speech, newest first.",
  );
  assert.equal(timesWords(1), "once");
  assert.equal(timesWords(3), "3 times");
  assert.equal(emptyWords("last day", true), "Nothing caught in the last day.");
  // who watches what, where a watch of open radio runs
  assert.equal(
    emptyWords("last day", false, "C is watching Aircraft"),
    "Nothing caught yet. C is watching Aircraft: what it catches shows here.",
  );
  assert.equal(
    emptyWords("last day", false, "C is watching Aircraft and B is watching Ships", true),
    "Nothing caught yet. C is watching Aircraft and B is watching Ships: what they catch shows here.",
  );
  assert.equal(
    emptyWords("last hour", true, "C is watching Aircraft"),
    "Nothing caught in the last hour. C is watching Aircraft.",
  );
  assert.equal(emptyWords("last day", false), "Nothing caught yet.");
  // a watch whose kind of radio keeps nothing: nothing it hears is ever listed here
  const live =
    "B is watching Walkie-talkies: it shows live in Read; nothing is kept, so nothing is listed here.";
  assert.equal(emptyWords("last day", false, null, false, live), `Nothing caught yet. ${live}`);
  assert.equal(
    emptyWords("last hour", true, null, false, live),
    `Nothing caught in the last hour. ${live}`,
  );
  assert.equal(
    emptyWords("last day", false, "C is watching Aircraft", false, live),
    `Nothing caught yet. C is watching Aircraft: what it catches shows here. ${live}`,
  );
  assert.doesNotMatch(
    emptyWords("last day", false, null, false, live),
    /what it catches shows here/,
  );
  for (const f of ["caught.ts", "CaughtList.tsx"]) {
    const text = [...src(f).matchAll(/"([^"\n]*)"|`([^`\n]*)`|>([^<>{}]+)</g)]
      .map((m) => m[1] ?? m[2] ?? m[3].replace(/\s+/g, " "))
      .join("\n");
    assert.doesNotMatch(
      text,
      /\bheard\b.*\bprivate\b|\bencrypt|\bdecrypt|\bunlock|\bdongle|demodulat|band plan/i,
      f,
    );
  }
});

test("the same data as Find's Caught here: its catches and notes, grouped by its helpers, not a copy", () => {
  const c = src("caught.ts"),
    d = src("data.ts");
  assert.match(c, /from "\.\.\/manage\/catches"/);
  assert.match(c, /groupCatches\(/);
  assert.match(c, /filterCatches\(/);
  assert.match(d, /fetchRead\(`\/api\/catches\?hours=\$\{hours\}&limit=500`\)/);
  assert.match(d, /api<\{ notes\?: Note\[\] \}>\("GET", "\/radio\/notes"\)/);
  assert.match(d, /api\("POST", `\/radio\/notes\/\$\{freq_hz\}`, n\)/);
});

test("the catches and notes as the server gives them; none watched is nothing caught", async () => {
  const { caughtList, radioNotes } = await import("../src/radio/data.ts");
  const asked = [];
  globalThis.fetch = async (url) => {
    asked.push(String(url));
    return Response.json({ catches: [caught(100.1, "amateur", [said("x")])] });
  };
  assert.equal((await caughtList(24)).length, 1);
  assert.match(asked[0], /\/api\/catches\?hours=24&limit=500$/);
  globalThis.fetch = async () => new Response("", { status: 404 });
  assert.deepEqual(await caughtList(24), []);
  globalThis.fetch = async () =>
    Response.json({ notes: [{ freq_hz: 100_100_000, name: "Example FM", note: "", tags: [] }] });
  assert.equal((await radioNotes())[0].name, "Example FM");
});

test("its own address: the panel opens on Caught there, and says which it shows without a new step back", () => {
  assert.equal(CAUGHT_HASH, "#/radio/caught");
  const p = src("Panel.tsx");
  assert.match(
    p,
    /useState<Tab>\(\(\) =>\s+\(?location\.hash === CAUGHT_HASH \|\| location\.hash === EVENTS_HASH \? "caught" : "this"\)?,?\s*\)/,
  );
  assert.match(p, /history\.replaceState\(history\.state, "", want\)/);
  assert.match(p, /id="rd-tab-caught"/);
  // Keep from Caught is the one Keep, with its noted name; none for a frequency kept since
  assert.match(
    p,
    /<CaughtList\s+c=\{caught\}\s+bands=\{p\.bands\}\s+onKeep=\{keepFrom\}\s+isKept=\{isKept\}\s+watching=\{watching\}\s+onWatch=\{onWatch\}\s+pick=\{p\.pick\}\s+\/>/,
  );
  assert.match(p, /keepThrough\(q, facts, \(\) => show\(\{ t: "freq", mhz: s\.mhz \}\)\)/);
  // the narrow list: a section of its own, and its address brings it into view
  const l = src("List.tsx");
  assert.match(l, /<Section title="Caught" [^>]*id="rd-sv-caught">/);
  assert.match(l, /hash !== CAUGHT_HASH/);
  assert.match(l, /prefers-reduced-motion: reduce/);
  // a watch starts in a band's view, never on another page: Caught shows that band, or one to watch
  const c = src("CaughtList.tsx");
  assert.doesNotMatch(c, /#\/add|#\/listen/);
  assert.match(c, /onClick=\{watching\.band\.show\}>\s*Show \{watching\.band\.name\}/);
  assert.match(c, /onClick=\{onWatch\}>\s*Watch a band\s*</);
});

test("asks only while the page is seen, less often when Caught isn't shown, at once as it shows", () => {
  const c = src("CaughtList.tsx");
  assert.match(c, /from "\.\.\/lib\/poll"/);
  assert.match(
    c,
    /usePoll\(\(\) => caughtList\(hours\), shown \? SHOWN_MS : HIDDEN_MS, \{\s*key: `\$\{hours\}\|\$\{shown\}`,\s*\}\)/,
  );
  assert.match(c, /const SHOWN_MS = 10000,\s+HIDDEN_MS = 60000;/);
  // the screen asks for it, beside the map, while Caught or Events (its map) shows it
  assert.match(src("Screen.tsx"), /useCaught\(tabs\.tab === "caught" \|\| mode === "events"\)/);
});

test("Selected and the narrow list note a frequency in Caught's one store: its note there, else an empty one at the frequency", async () => {
  const { readFileSync } = await import("node:fs");
  const cl = readFileSync(new URL("../src/radio/CaughtList.tsx", import.meta.url), "utf8");
  assert.match(cl, /export function notedAt\(notes: readonly Note\[\], mhz: number\): Noted/);
  assert.match(
    cl,
    /\{noted \? "Edit name, tags and note" : "Add a name, tags or a note"\}[\s\S]*\{noted \? "Edit name, tags and note" : "Add a name, tags or a note"\}/,
  );
  const panel = readFileSync(new URL("../src/radio/Panel.tsx", import.meta.url), "utf8");
  const list = readFileSync(new URL("../src/radio/List.tsx", import.meta.url), "utf8");
  // any kind (a person's own name is always theirs to give), never a kept station's (it has its
  // own name), from the same notes as Caught
  assert.match(
    panel,
    /\{!k && p\.notes && p\.onNoted &&\s+\(?\s*<NoteBlock n=\{notedAt\(p\.notes, p\.mhz\)\}/,
  );
  assert.match(panel, /notes: caught\.notes, onNoted: caught\.reloadNotes/);
  assert.match(list, /\{!k && <NoteBlock n=\{notedAt\(at\.notes, mhz\)\}/);
  assert.match(list, /notes: caught\.notes,\s+onNoted: caught\.reloadNotes/);
});

test("on a phone the lead is one line, with which kinds aren't listed behind its ?", async () => {
  const { CAUGHT_HEAD, CAUGHT_LINE, caughtLead, caughtWhy } =
    await import("../src/radio/caught.ts");
  const nameOf = (c) => K.kind_names[c].name;
  assert.equal(caughtLead(nameOf, R), `${CAUGHT_HEAD} ${caughtWhy(nameOf, R)}`);
  assert.equal(caughtWhy(nameOf, null), "");
  assert.ok(CAUGHT_LINE.split(" ").length <= 8, CAUGHT_LINE);
  const list = src("CaughtList.tsx");
  assert.match(
    list,
    /\{phone \? \(\s*\/\/[^\n]*\n\s*<details className="rd-hint rd-cg-lead rd-cg-why">/,
  );
  assert.match(list, /<summary title="Which kinds aren't listed, and why">\s*\{CAUGHT_LINE\}/);
});
