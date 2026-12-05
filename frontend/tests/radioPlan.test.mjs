// Stations you can add from here: the server's plan read as it comes, the sheet's rows staying
// where the first plan put them, each row's receiver or trouble from the latest plan, Start in
// the server's words, kinds that ask first sent only with the person's own tick. Made-up
// stations, frequencies and receivers only; nothing sounds.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  addOffer,
  findsQuery,
  followedOf,
  kindsToConfirm,
  PLAN_HASH,
  planOf,
  planPartOf,
  planX,
  rowOf,
  sheetRows,
  startOf,
} from "../src/radio/plan.ts";
import { movedHash, parse } from "../src/lib/router.ts";
import { K, rulesWith } from "./kindTable.mjs";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const find = (id, mhz, o = {}) => ({
  id,
  freq_hz: String(Math.round(mhz * 1e6)),
  mhz,
  band: "fm",
  group: "broadcast",
  class: "broadcast",
  mode: "wfm",
  name: null,
  kind: null,
  pty_name: null,
  snr_db: 30,
  strength: "strong",
  same_as: null,
  asks_first: false,
  kept: null,
  ...o,
});
const answer = (plan = {}) => ({
  from: "look",
  look: { started: 1, phase: "done", looked: ["broadcast", "amateur"], not_looked: ["aircraft"] },
  found: {
    finds: [
      find("a1", 92.4, { name: "Valley FM", kind: "talk", pty_name: "News" }),
      find("a2", 92.9, { name: "Harbour Talk", kind: "talk" }),
      find("a3", 104.1, { name: "Hill Music", kind: "music", strength: "fair", snr_db: 14.6 }),
      find("a4", 446.05, {
        band: "pmr446",
        group: "walkie-talkies",
        class: "private",
        mode: "nfm",
        asks_first: true,
        snr_db: 20,
      }),
      find("a5", 88.1, { strength: "weak", snr_db: 6 }),
      find("a6", 97.3, { name: "Old Kept", kept: { id: "s1", name: "Old Kept" } }),
    ],
    groups: [],
    asks_first: [
      {
        group: "aircraft",
        name: "Aircraft",
        class: "utility",
        count: 2,
        words: "Aircraft: 2 finds not shown: utility radio asks you first.",
      },
    ],
    words: "Found 6. Radio stations: 5 (2 talk, 1 mostly music). Walkie-talkies: 1.",
  },
  plan: {
    id: "p1",
    rule: "talk first",
    words: "You can follow Valley FM and Harbour Talk now, moving receiver B.",
    start: "Start with these (2)",
    now: ["a1", "a2"],
    windows: [
      {
        receiver: "b",
        centre_mhz: 92.65,
        moves: true,
        finds: ["a1", "a2"],
        antenna: null,
        better: null,
        weak: [],
        outshone: [],
        words: "Receiver B moves to 92.65 MHz to write Valley FM and Harbour Talk.",
        note: null,
      },
    ],
    choose: [
      {
        find: "a3",
        instead_of: ["a1", "a2"],
        ticked: false,
        words: "Instead of Valley FM and Harbour Talk: too far apart on the dial for one receiver.",
      },
      {
        find: "a4",
        instead_of: [],
        ticked: false,
        words: "Fits too: tick it to follow it as well.",
      },
    ],
    not: [
      {
        find: "a5",
        reason: "weak",
        ticked: false,
        words: "Too weak to write reliably: heard 6 dB over the noise.",
        fix: "A better antenna, or the same one higher up or outdoors, may bring it in.",
      },
    ],
    more: [["a3"]],
    ...plan,
  },
  capacity: {
    receivers: {
      free: 2,
      used: 1,
      left_free: 1,
      left_free_receivers: [{ receiver: "c", name: "C" }, { name: "no id" }],
      left_free_words: "C free",
      short_by: 1,
      words: "One more receiver would also follow Hill Music.",
    },
    mac: {
      measured: false,
      words:
        "How many stations this Mac writes at once isn't measured on this kind of Mac yet, so nothing is capped.",
    },
  },
  words: "You can follow Valley FM and Harbour Talk now, moving receiver B.",
});

test("the answer is read as it comes; what can't be read is left out", () => {
  const a = planOf(answer());
  assert.equal(a.from, "look");
  assert.deepEqual(a.look, { looked: ["broadcast", "amateur"], not_looked: ["aircraft"] });
  assert.equal(a.found.finds.length, 6);
  assert.deepEqual(
    [a.found.finds[3].cls, a.found.finds[3].asks_first, a.found.finds[5].kept],
    ["private", true, "Old Kept"],
  );
  assert.deepEqual(a.found.asks_first, [
    { cls: "utility", words: "Aircraft: 2 finds not shown: utility radio asks you first." },
  ]);
  assert.equal(a.plan.start, "Start with these (2)");
  assert.equal(
    a.plan.windows[0].words,
    "Receiver B moves to 92.65 MHz to write Valley FM and Harbour Talk.",
  );
  assert.deepEqual(a.capacity, {
    receivers: "One more receiver would also follow Hill Music.",
    mac: "How many stations this Mac writes at once isn't measured on this kind of Mac yet, so nothing is capped.",
    left_free: 1,
    left_free_words: "C free",
    left_free_receivers: ["c"],
  });
  // none left free: no words, no chips
  const none = planOf({
    ...answer(),
    capacity: { receivers: { left_free: 0, left_free_receivers: [], left_free_words: null } },
  });
  assert.deepEqual([none.capacity.left_free_words, none.capacity.left_free_receivers], [null, []]);
  assert.equal(a.words, "You can follow Valley FM and Harbour Talk now, moving receiver B.");
  assert.equal(planOf(null), null);
  assert.equal(planOf({ plan: { words: "x" } }), null, "a plan without its id");
  assert.equal(
    planPartOf({
      id: "p2",
      words: "Nothing more can be followed with these receivers now.",
      start: null,
    }).start,
    null,
  );
  assert.equal(planOf({ ...answer(), from: "heard", look: null }).look, null);
});

test("the rows as the first plan sorts them: the proposal ticked, a kind that asks first never ticked for the person", () => {
  const r = sheetRows(planOf(answer()));
  assert.deepEqual(r.now, ["a1", "a2", "a4"], "the walkie-talkie fits too: under now, unticked");
  assert.deepEqual(r.ticked, ["a1", "a2"]);
  assert.deepEqual(r.choose, ["a3"]);
  assert.deepEqual(r.not, ["a5"]);
  // kept already: no row (the lead names it)
  assert.ok(![...r.now, ...r.choose, ...r.not].includes("a6"));
});

test("whatever the server proposes, a find whose adding a fact rules out has no tick box, and one whose adding waits on a confirmation is never ticked for the person", () => {
  // the server proposed a digital find, ticked, and a walkie-talkie, ticked (as it once did)
  const digital = find("d1", 174.928, {
    band: "dab",
    group: "other",
    class: "digital",
    mode: "nfm",
    short: "Wide signal",
  });
  const raw = answer({
    now: ["a1", "d1", "a4"],
    choose: [{ find: "a3", instead_of: ["a1"], ticked: false, words: "Instead of Valley FM." }],
  });
  raw.found.finds.push(digital);
  const a = planOf(raw);
  for (const rules of [rulesWith(), rulesWith(["utility"])]) {
    const r = sheetRows(a, rules);
    assert.ok(!r.now.includes("d1") && !r.choose.includes("d1"), "no tick box for digital radio");
    assert.ok(r.not.includes("d1"), "it stays in sight, among what this setup can't follow");
    assert.ok(!r.ticked.includes("d1"));
    assert.ok(
      r.now.includes("a4") && !r.ticked.includes("a4"),
      "the walkie-talkie: offered, never ticked for the person",
    );
    assert.deepEqual(r.ticked, ["a1"]);
  }
  // listening to walkie-talkies confirmed: the server's proposal stands
  assert.deepEqual(sheetRows(a, rulesWith(["private"])).ticked, ["a1", "a4"]);
  // the fact is said on its row, in place of the tick
  assert.equal(
    addOffer(
      a.found.finds.find((f) => f.id === "d1"),
      rulesWith(),
    ).fact,
    K.defaults.digital.fact,
  );
  const sheet = src("radio/PlanSheet.tsx");
  assert.match(
    sheet,
    /: tickable\s*\? s\.line\s*: \(?first0\.line \?\? addOffer\(f, policies\)\.fact\)?;/,
  );
  assert.match(sheet, /setTicked\(sheetRows\(a, policies\)\.ticked\);/);
  assert.match(sheet, /const rows = sheetRows\(first, policies\)/);
  // the page writes no lead of its own: the server's words are the first line
  assert.doesNotMatch(sheet, /From everything heard|no look around ran/);
});

test("a signal on medium wave or shortwave to hear first has no tick box, wherever the server put it, and says the server's note", async () => {
  const { chosenTicks } = await import("../src/radio/plan.ts");
  const note = "A signal at 6123 kHz. Listen to find out whether it carries speech.";
  const sig = (id, mhz) =>
    find(id, mhz, {
      band: "sw-49m",
      group: "broadcast",
      mode: "am",
      listen_first: true,
      note,
      sidebands: true,
    });
  // the server never proposes one; a stale or other server might list one anywhere
  const raw = answer({
    now: ["a1", "s1"],
    choose: [{ find: "s2", instead_of: [], ticked: false, words: "Fits too." }],
  });
  raw.found.finds.push(sig("s1", 6.123), sig("s2", 6.155));
  const a = planOf(raw);
  assert.equal(a.found.finds.find((f) => f.id === "s1").note, note);
  assert.equal(a.found.finds.find((f) => f.id === "a1").note, null);
  const r = sheetRows(a);
  assert.deepEqual(r.listen, ["s1", "s2"]);
  for (const id of ["s1", "s2"]) {
    assert.ok(![...r.now, ...r.choose, ...r.not, ...r.ticked].includes(id), id);
  }
  assert.deepEqual(r.ticked, ["a1"]);
  // chosen in Found, it is still never ticked for the person
  assert.deepEqual(chosenTicks(a, ["a1", "s1", "s2"]), ["a1"]);
  // a note without listen_first is no note
  const plain = planOf({
    ...answer(),
    found: { ...answer().found, finds: [find("a1", 92.4, { note })] },
  });
  assert.equal(plain.found.finds[0].note, null);
});

test("a row says what the latest plan says of it: its receiver, its line, or its trouble when ticked", () => {
  const p = planOf(answer()).plan;
  assert.deepEqual(rowOf(p, "a1", true), { receiver: "b", line: null, trouble: null });
  assert.deepEqual(rowOf(p, "a3", false), {
    receiver: null,
    line: "Instead of Valley FM and Harbour Talk: too far apart on the dial for one receiver.",
    trouble: null,
  });
  assert.equal(
    rowOf(p, "a5", false).line,
    "Too weak to write reliably: heard 6 dB over the noise. A better antenna, or the same one higher up or outdoors, may bring it in.",
  );
  // ticked, and no receiver left for it: the server's words and fix on the row
  const q = planPartOf({
    ...answer().plan,
    id: "p3",
    not: [
      {
        find: "a3",
        reason: "needs_receiver",
        ticked: true,
        words:
          "No receiver left: the free ones are placed for the others, too far away on the dial to hear it too.",
        fix: "Another receiver would follow it, or untick others.",
      },
    ],
  });
  assert.deepEqual(rowOf(q, "a3", true).trouble, {
    words:
      "No receiver left: the free ones are placed for the others, too far away on the dial to hear it too.",
    fix: "Another receiver would follow it, or untick others.",
  });
});

test("Start in the server's words; else why not, beside it; none ticked asks with a lone comma", () => {
  const p = planOf(answer()).plan;
  assert.deepEqual(startOf(p, 2), {
    label: "Start with these (2)",
    can: true,
    hint: "They are added as stations and written; sound only when you choose.",
  });
  const none = { ...p, start: null };
  assert.deepEqual(startOf(none, 0), {
    label: "Start with these",
    can: false,
    hint: "Tick at least one.",
  });
  assert.equal(startOf(none, 1).hint, "None of those ticked has a receiver now: each says why.");
  assert.deepEqual(findsQuery(["a1", "a3"]), ["a1", "a3"]);
  assert.deepEqual(findsQuery([]), ["none"], "an empty finds would ask for the proposal");
});

test("kinds that ask first: each ticked kind once, in the order ticked, only while listening to it isn't confirmed", () => {
  const f = planOf(answer()).found.finds,
    says =
      "I may listen to walkie-talkies, business radio and unlisted frequencies where I am, and I take responsibility for doing so.";
  const asking = { broadcast: { asks: null }, private: { asks: says } };
  assert.deepEqual(kindsToConfirm(f, ["a1", "a2"], asking), []);
  assert.deepEqual(kindsToConfirm(f, ["a4", "a1"], asking), [{ cls: "private", says }]);
  // the server names finds of such a kind only once it is confirmed: then nothing is asked again
  assert.deepEqual(kindsToConfirm(f, ["a4", "a1"], { private: { asks: null } }), []);
});

test("the little map is the dial's scale, by ratio", () => {
  assert.equal(planX(24, 24, 1766), 0);
  assert.equal(planX(1766, 24, 1766), 100);
  assert.ok(Math.abs(planX(Math.sqrt(24 * 1766), 24, 1766) - 50) < 1e-9);
  assert.equal(planX(10, 24, 1766), 0);
  assert.equal(planX(0, 24, 1766), 0);
});

test("what following did, each part in the server's words", () => {
  const r = followedOf({
    started: [{ find: "a1", station: "s9", name: "Valley FM", receiver: "b" }],
    waiting: [
      {
        find: "a2",
        name: "Harbour Talk",
        words: "Harbour Talk is kept and waits: no receiver is free.",
      },
    ],
    moved: [
      { receiver: "b", from_mhz: 100, to_mhz: 92.65, words: "Receiver B moved to 92.65 MHz." },
    ],
    refused: [
      {
        find: "a4",
        name: "446.05 MHz",
        code: "acknowledge",
        error: "446.05 MHz is private radio. It needs your confirmation.",
      },
    ],
    words: "Following Valley FM now. Kept, waiting: Harbour Talk. Not kept: 446.05 MHz.",
  });
  assert.deepEqual(r.moved, ["Receiver B moved to 92.65 MHz."]);
  assert.deepEqual(r.started, ["Valley FM"]);
  assert.deepEqual(r.waiting, ["Harbour Talk is kept and waits: no receiver is free."]);
  assert.deepEqual(r.refused, [
    { name: "446.05 MHz", error: "446.05 MHz is private radio. It needs your confirmation." },
  ]);
  assert.equal(followedOf(null).words, "");
});

test("the sheet: its own address, opened from a press, the server's words, the person's own tick", () => {
  assert.equal(PLAN_HASH, "#/radio/plan");
  assert.deepEqual(parse("#/radio/plan"), { kind: "radio", plan: true });
  assert.equal(movedHash("#/radio/plan"), null, "its own address, not an older one");
  const sheet = src("radio/PlanSheet.tsx"),
    la = src("radio/LookAround.tsx");
  // opened from the finished look's line; never by itself
  assert.match(
    la,
    /\{found &&\s+\(?\s*<>(?:\s+|\s*\{" "\}\s*)<a className="rd-lh-a rd-lh-plan" href=\{PLAN_HASH\}>\s*Stations you can add from here\s*<\/a>\s*<\/>\s*\)?\s*\}/,
  );
  for (const f of ["radio/Screen.tsx", "radio/List.tsx", "radio/LookAround.tsx"])
    assert.doesNotMatch(src(f), /go\(PLAN_HASH\)|location\.hash = PLAN_HASH/, f);
  for (const f of ["radio/Screen.tsx", "radio/List.tsx"])
    assert.match(
      src(f),
      /hash === PLAN_HASH(?: && offered)?\) \{\s*return \(\s*<main className="rd(?:-sv)? rd-lookpage"/,
      f,
    );
  // a tick asks the server; the latest answer counts
  assert.match(
    sheet,
    /const a = await planNow\(next\);\s*if \(n === seq\.current && a\) setCur\(a\);/,
  );
  // the words are the server's
  assert.match(sheet, /<p className="rd-plan-says" role="status">\s*\{cur\.words\}\s*<\/p>/);
  assert.match(sheet, /\{cur\.found\.words\}/);
  assert.match(
    sheet,
    /<span>\s*\{w\.words\}\s*\{w\.note && <span className="rd-hint"> \{w\.note\}<\/span>\}\s*<\/span>/,
  );
  // the receivers left free: the server's words, each one's chip, never a page count
  assert.match(sheet, /\{a\.capacity\.left_free_words && \(/);
  assert.match(
    sheet,
    /a\.capacity\.left_free_receivers\.map\(\(rx\) =>\s+\(?\s*<span\s+key=\{rx\}\s+className="rd-rxc"/,
  );
  assert.match(sheet, /<span>\{a\.capacity\.left_free_words\}<\/span>/);
  assert.doesNotMatch(sheet, /left_free\b[^_]|\} free</);
  // the confirmation is the person's own: none to begin with, sent only for kinds ticked and confirmed here
  assert.match(sheet, /const \[acks, setAcks\] = useState<string\[\]>\(\[\]\);/);
  assert.match(sheet, /if \(need\) return told\.tell\(ackId\(need\.cls\)\);/);
  assert.match(
    sheet,
    /acknowledge: acks\.filter\(\(k\) => ask\.some\(\(a\) => a\.cls === k\)\),\s+plan: cur\.plan\.id/,
  );
  // a count line's tick: the server's sentence for that kind; ticked, it confirms there and then
  // (the person's own act) and the plan is asked for again, the ticks given kept
  assert.match(sheet, /const says = policies\[w\.cls\]\?\.asks;/);
  assert.match(
    sheet,
    /\{says &&\s+\(?\s*<ListenTick\s+id=\{`rd-plan-kind-\$\{w\.cls\}`\}\s+says=\{says\}\s+warning=\{policies\[w\.cls\]\?\.warning\}\s+checked=\{confirming === w\.cls\}/,
  );
  assert.match(sheet, /onChange=\{\(yes\) => \{\s+if \(yes\) void confirmKind\(w\.cls\);\s+\}\}/);
  assert.match(
    sheet,
    /await confirmListen\(cls\);\s*await onChanged\(\);\s*const a = await planNow\(\);/,
  );
  assert.match(sheet, /setCur\(\(await planNow\(ticked\)\) \?\? a\);/);
  assert.doesNotMatch(sheet, /I may receive|kindName/);
  // changed meanwhile: the plan as it stands now; waiting for the terms of use: their own panel
  assert.match(
    sheet,
    /e instanceof ApiError && e\.code === "changed" \? planPartOf\(e\.data\.plan\) : null/,
  );
  assert.match(sheet, /if \(waitsForTerms\(e\)\) return;/);
  // nothing plays, nothing is worded "encrypted"
  assert.doesNotMatch(sheet, /\.hear\(|playSource|new Audio|\.play\(|encrypt/i);
  // it sends only through the plan's two calls
  assert.doesNotMatch(sheet, /fetch\(|\bapi\(|moveReceiver|startLook/);
});
