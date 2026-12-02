// A receiver's trouble on the Radio screen: what the server says keeps it from sending, the one
// sentence the receivers bar, its lane and the kept list say of it, that it lasts as long as the
// radio view says, what a screen reader is told, and that its lane asks for nothing meanwhile.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { mock, test } from "node:test";
import { heldOf, seenTrouble, troubleNews, troubleOf, troublesOf } from "../src/radio/trouble.ts";
import {
  jobOf,
  jobsOf,
  keptOn,
  keptState,
  pinnedAway,
  TROUBLE_WORDS,
  troubleBack,
  troubleNext,
  troubleSentence,
} from "../src/radio/words.ts";
import { busyWith, hearHint, hearView, laneHears } from "../src/radio/ear.ts";

const KINDS = ["unplugged", "busy", "stalled", "failed"];
const st = (name, running) => ({
  id: name.toLowerCase(),
  name,
  mhz: 120.3,
  running,
  out_of_reach: null,
  reach_center_mhz: null,
});
const rx = (over = {}) => ({
  id: "c",
  busy_code: null,
  held_elsewhere: null,
  scanning: false,
  stations: [],
  trouble: null,
  ...over,
});
const none = () => false;

test("the server's trouble is one of four kinds; anything else is none", () => {
  for (const k of KINDS) assert.equal(troubleOf(k), k);
  for (const x of [null, undefined, "", "gone", 1, {}]) assert.equal(troubleOf(x), null);
});

test("another program holding a receiver is read for its name, and whether it is another Wavescribe", () => {
  assert.equal(heldOf(null), null);
  assert.deepEqual(
    heldOf({ pid: 1, program: "Example Radio App", other_wavescribe: false, reason: "…" }),
    { program: "Example Radio App", wavescribe: false },
  );
  assert.deepEqual(heldOf({ program: "rtl_sdr", other_wavescribe: true }), {
    program: "rtl_sdr",
    wavescribe: true,
  });
  // a holder the server can't name is still a holder
  assert.deepEqual(heldOf({ program: " " }), { program: null, wavescribe: false });
  assert.deepEqual(heldOf("another program"), { program: null, wavescribe: false });
});

test("a receiver is in trouble as the server says, and busy too where another program is seen holding it", () => {
  assert.equal(seenTrouble(rx()), null);
  for (const k of KINDS) assert.equal(seenTrouble(rx({ trouble: k })), k);
  assert.equal(seenTrouble(rx({ held_elsewhere: { program: null, wavescribe: false } })), "busy");
  assert.equal(seenTrouble(rx({ busy_code: "other_program" })), "busy");
  // what the server says wins
  assert.equal(
    seenTrouble(rx({ trouble: "stalled", held_elsewhere: { program: null, wavescribe: false } })),
    "stalled",
  );
});

test("each kind has one word for the chip, and the server's sentence where it has one", () => {
  assert.deepEqual(
    KINDS.map((k) => TROUBLE_WORDS[k]),
    ["unplugged", "in use elsewhere", "not answering", "not starting"],
  );
  // radio/keeper.py's words for a kept station waiting on the receiver
  assert.equal(troubleSentence("c", "unplugged"), "Receiver C isn't plugged in.");
  assert.equal(troubleSentence("c", "busy"), "Receiver C is in use by another program.");
  assert.equal(troubleSentence("c", "failed"), "Receiver C doesn't start.");
  assert.equal(troubleSentence("c", "stalled"), "Receiver C isn't answering.");
});

test("what happens next, with stations kept on the receiver and without", () => {
  assert.equal(
    troubleNext("unplugged", true, null),
    "Its stations wait and start again when it's back.",
  );
  assert.equal(
    troubleNext("unplugged", false, null),
    "Its picture comes back when it's plugged in again.",
  );
  assert.equal(
    troubleNext("busy", false, null),
    "Wavescribe tries again by itself when that program lets go of it.",
  );
  assert.equal(
    troubleNext("busy", true, null),
    "Wavescribe tries again by itself when that program lets go of it. Its stations wait until then.",
  );
  assert.equal(
    troubleNext("stalled", true, null),
    "Wavescribe is restarting it. Its stations carry on when it answers again.",
  );
  assert.equal(
    troubleNext("stalled", false, null),
    "Wavescribe is restarting it. Its picture comes back when it answers again.",
  );
  assert.equal(
    troubleNext("failed", true, null),
    "Wavescribe tries it again by itself. Its stations wait until it starts.",
  );
  assert.equal(troubleNext("failed", false, null), "Wavescribe tries it again by itself.");
  // stations pinned to it, written by another receiver meanwhile: they come back to it
  assert.equal(
    troubleNext("unplugged", false, null, true),
    "Its stations come back to it when it's back.",
  );
  assert.equal(
    troubleNext("busy", false, null, true),
    "Wavescribe tries again by itself when that program lets go of it. Its stations come back to it then.",
  );
  assert.equal(
    troubleNext("stalled", false, null, true),
    "Wavescribe is restarting it. Its stations come back to it when it answers again.",
  );
  assert.equal(
    troubleNext("failed", false, null, true),
    "Wavescribe tries it again by itself. Its stations come back to it when it starts.",
  );
  // stations that wait on it say so first
  for (const k of KINDS)
    assert.equal(troubleNext(k, true, null, true), troubleNext(k, true, null), k);
});

test("held: the program is named where the server can tell which", () => {
  assert.equal(
    troubleNext("busy", false, { program: "Example Radio App", wavescribe: false }),
    "Example Radio App has it. Wavescribe tries again by itself when Example Radio App lets go of it.",
  );
  assert.equal(
    troubleNext("busy", true, { program: "rtl_sdr", wavescribe: true }),
    "Another Wavescribe has it. This one tries again by itself when the other lets go of it. Its stations wait until then.",
  );
  assert.equal(
    troubleNext("busy", false, { program: null, wavescribe: false }),
    "Wavescribe tries again by itself when that program lets go of it.",
  );
});

test("the words say nothing heard, private or digital, and promise nothing", () => {
  for (const k of KINDS)
    for (const [s, away] of [
      [true, false],
      [false, false],
      [false, true],
    ]) {
      const all = [
        TROUBLE_WORDS[k],
        troubleSentence("c", k),
        troubleNext(k, s, null, away),
        troubleBack("c"),
      ].join(" ");
      assert.doesNotMatch(
        all,
        /heard|encrypt|private|digital|safe|secure|guarantee|never lost/i,
        k,
      );
    }
});

test("a receiver in trouble says it instead of what it does, and can't be moved", () => {
  const live = (s) => s.name === "Channel 1";
  for (const k of KINDS) {
    const j = jobOf(rx({ stations: [st("Example FM", k === "stalled")] }), none, k, true);
    assert.equal(j.words, TROUBLE_WORDS[k], k);
    assert.equal(j.movable, false, k);
    assert.equal(j.free, false, k);
    assert.deepEqual(
      j.trouble,
      {
        kind: k,
        word: TROUBLE_WORDS[k],
        sentence: troubleSentence("c", k),
        next: troubleNext(k, true, null),
        stations: true,
      },
      k,
    );
    // whether its stations wait is told, not read from the receiver's own list
    assert.equal(
      jobOf(rx({ stations: [st("Example FM", false)] }), none, k).trouble.next,
      troubleNext(k, false, null),
      k,
    );
  }
  // the program holding it is in what happens next
  const held = { program: "Example Radio App", wavescribe: false };
  assert.match(
    jobOf(rx({ held_elsewhere: held }), none, "busy").trouble.next,
    /^Example Radio App has it\./,
  );
  // a running station of a stalled receiver is still listed for its caption's sake
  assert.deepEqual(
    jobOf(rx({ stations: [st("Example FM", true), st("Channel 1", true)] }), live, "stalled")
      .writing,
    ["Example FM"],
  );
  // out of trouble, it is what it was
  assert.deepEqual(
    [jobOf(rx(), none, null).words, jobOf(rx(), none, null).trouble, jobOf(rx(), none).movable],
    ["free", null, true],
  );
});

const kept = (over = {}) => ({
  id: "x",
  name: "Example FM",
  kind: "sdr",
  device: "c",
  privacy: "broadcast",
  running: false,
  available: true,
  reason: null,
  out_of_reach: null,
  written_by: null,
  ...over,
});

test("the kept list says the server's sentence for a receiver's trouble, the one its chip and lane say", () => {
  const unplugged = keptState(
    kept({ waiting: "unplugged", waiting_why: "Receiver C isn't plugged in.", pinned: "c" }),
    false,
  );
  assert.deepEqual(unplugged, { lamp: "wait", words: "Waiting: Receiver C isn't plugged in." });
  assert.ok(unplugged.words.endsWith(jobOf(rx(), none, "unplugged").trouble.sentence));
  assert.ok(
    keptState(
      kept({
        waiting: "held",
        waiting_why: "Receiver C is in use by another program.",
        pinned: "c",
      }),
      false,
    ).words.endsWith(jobOf(rx(), none, "busy").trouble.sentence),
  );
  // the server's own words for anything else it holds the receiver for, and for one that doesn't start
  assert.equal(
    keptState(kept({ waiting: "held", waiting_why: "Receiver C is used by a scan." }), false).words,
    "Waiting: Receiver C is used by a scan.",
  );
  // the server's sentence that already says it waits is shown as it is, never "Waiting: Waits…"
  assert.deepEqual(
    keptState(
      kept({
        waiting: "unplugged",
        waiting_why: "Waits for A: you moved B, which was covering it, elsewhere.",
        waiting_on: "a",
      }),
      false,
    ),
    { lamp: "wait", words: "Waits for A: you moved B, which was covering it, elsewhere." },
  );
  assert.equal(
    keptState(kept({ waiting: "unplugged", waiting_why: "Receiver C doesn't start." }), false)
      .words,
    "Waiting: Receiver C doesn't start.",
  );
  // without the sentence: the same words, for the receiver it waits for
  assert.equal(
    keptState(kept({ waiting: "unplugged", waiting_on: "b", pinned: "c" }), false).words,
    "Waiting: Receiver B isn't plugged in.",
  );
  // an older server without either: for the receiver it is pinned to or given
  assert.equal(
    keptState(kept({ waiting: "unplugged", receiver: "c" }), false).words,
    "Waiting: Receiver C isn't plugged in.",
  );
  assert.equal(
    keptState(kept({ waiting: "held", pinned: "c", waiting_why: "  " }), false).words,
    "Waiting: Receiver C is in use by another program.",
  );
});

test("a station still running on a receiver in trouble waits, in that receiver's words", () => {
  const stalled = jobOf(rx(), none, "stalled").trouble,
    troubles = (id) => (id === "c" ? stalled : null);
  assert.deepEqual(keptState(kept({ running: true, written_by: "c" }), false, troubles), {
    lamp: "wait",
    words: "Waiting: Receiver C isn't answering.",
  });
  assert.deepEqual(keptState(kept({ running: true, written_by: "a" }), false, troubles), {
    lamp: "on",
    words: "Written now by A",
  });
  assert.deepEqual(keptState(kept({ running: true }), false), {
    lamp: "on",
    words: "Written now by C",
  });
});

test("the receiver a kept station's line names: the one the server says it waits for; from an older server, the one in its sentence, else its own; the one writing it while it runs", () => {
  const ids = ["a", "b", "c"];
  // the server says which: that one, whatever else the station says
  assert.equal(
    keptOn(
      kept({
        waiting: "unplugged",
        waiting_on: "b",
        waiting_why: "Receiver A isn't plugged in.",
        pinned: "c",
        receiver: "c",
      }),
      ids,
    ),
    "b",
  );
  assert.equal(keptOn(kept({ waiting: "held", waiting_on: "c", receiver: "any" }), ids), "c");
  // one it doesn't list, or "any": as from an older server
  assert.equal(
    keptOn(
      kept({ waiting: "unplugged", waiting_on: "z", waiting_why: "Receiver A isn't plugged in." }),
      ids,
    ),
    "a",
  );
  assert.equal(keptOn(kept({ waiting: "unplugged", waiting_on: "any", pinned: "b" }), ids), "b");
  // an older server, without waiting_on:
  assert.equal(
    keptOn(
      kept({
        waiting: "unplugged",
        waiting_why: "Receiver A isn't plugged in.",
        pinned: "b",
        device: "b",
      }),
      ids,
    ),
    "a",
  );
  assert.equal(
    keptOn(kept({ waiting: "held", waiting_why: "Receiver B is in use by another program." }), ids),
    "b",
  );
  // no sentence, or one naming no receiver there is: the receiver it is pinned to, else given
  assert.equal(keptOn(kept({ waiting: "unplugged", pinned: "b", receiver: "a" }), ids), "b");
  assert.equal(
    keptOn(
      kept({
        waiting: "unplugged",
        pinned: "any",
        receiver: "a",
        waiting_why: "Receiver Z isn't plugged in.",
      }),
      ids,
    ),
    "a",
  );
  assert.equal(keptOn(kept({ waiting: "unplugged", pinned: "any", receiver: "any" }), ids), null);
  // running: the one writing it; waiting for anything else, off or out of reach: none
  assert.equal(keptOn(kept({ running: true, written_by: "b" }), ids), "b");
  assert.equal(keptOn(kept({ running: true }), ids), "c");
  for (const over of [
    { waiting: "turn" },
    { waiting: "no_receiver" },
    { kept: false, running: true },
    { running: true, out_of_reach: "x" },
    {},
  ])
    assert.equal(keptOn(kept(over), ids), null, JSON.stringify(over));
});

test("the lane of the receiver a station waits for says its stations wait, as the kept list names it", () => {
  // A and B unplugged, the stations last on B and pinned nowhere: the server says they wait for B
  // (waiting_on), in its sentence and its receivers' lists alike
  const fm = (id) => ({
    ...st(id === "valley" ? "Valley FM" : "Harbour Talk", false),
    id,
    mhz: id === "valley" ? 92.4 : 92.9,
  });
  const receivers = [
    rx({ id: "a", trouble: "unplugged" }),
    rx({ id: "b", trouble: "unplugged", stations: [fm("valley"), fm("harbour")] }),
    rx({ id: "c" }),
  ];
  const stations = ["valley", "harbour"].map((id) =>
    kept({
      id,
      device: "a",
      receiver: "any",
      waiting: "unplugged",
      waiting_on: "b",
      waiting_why: "Receiver B isn't plugged in.",
    }),
  );
  const jobs = jobsOf(
    receivers,
    stations,
    (id) => seenTrouble(receivers.find((r) => r.id === id)),
    none,
  );
  assert.deepEqual(
    stations.map((k) => keptOn(k, ["a", "b", "c"])),
    ["b", "b"],
  );
  for (const k of stations)
    assert.equal(
      keptState(k, false, (id) => jobs[id].trouble).words,
      `Waiting: ${jobs.b.trouble.sentence}`,
    );
  assert.equal(jobs.b.trouble.next, "Its stations wait and start again when it's back.");
  assert.equal(jobs.a.trouble.next, "Its picture comes back when it's plugged in again.");
  assert.equal(jobs.c.trouble, null);
});

test("stations pinned to a receiver in trouble and written by another meanwhile come back to it, and its lane and chip say so", () => {
  const fm = (id, running) => ({
    ...st(id === "valley" ? "Valley FM" : "Harbour Talk", running),
    id,
    mhz: id === "valley" ? 92.4 : 92.9,
  });
  const trouble = (receivers) => (id) => seenTrouble(receivers.find((r) => r.id === id));
  // pinned to A and covered: B writes them while A is unplugged
  const covered = [
    rx({ id: "a", trouble: "unplugged" }),
    rx({ id: "b", stations: [fm("valley", true), fm("harbour", true)] }),
    rx({ id: "c" }),
  ];
  const onB = ["valley", "harbour"].map((id) =>
    kept({ id, device: "a", receiver: "a", pinned: "a", running: true, written_by: "b" }),
  );
  assert.deepEqual(onB.map(pinnedAway), ["a", "a"]);
  let jobs = jobsOf(covered, onB, trouble(covered), none);
  assert.equal(jobs.a.trouble.next, "Its stations come back to it when it's back.");
  assert.equal(
    `${jobs.a.trouble.sentence} ${jobs.a.trouble.next}`,
    "Receiver A isn't plugged in. Its stations come back to it when it's back.",
  );
  assert.equal(jobs.b.trouble, null);
  for (const k of onB)
    assert.equal(keptState(k, false, (id) => jobs[id].trouble).words, "Written now by B");
  // B goes too and C takes them: A still says they come back; B, with nothing pinned to it, says its picture does
  const twice = [
    rx({ id: "a", trouble: "unplugged" }),
    rx({ id: "b", trouble: "unplugged" }),
    rx({ id: "c", stations: [fm("valley", true), fm("harbour", true)] }),
  ];
  jobs = jobsOf(
    twice,
    onB.map((k) => ({ ...k, written_by: "c" })),
    trouble(twice),
    none,
  );
  assert.equal(jobs.a.trouble.next, "Its stations come back to it when it's back.");
  assert.equal(jobs.b.trouble.next, "Its picture comes back when it's plugged in again.");
  // pinned to A and waiting for it: they wait
  const all = [
    rx({ id: "a", trouble: "unplugged", stations: [fm("valley", false), fm("harbour", false)] }),
    rx({ id: "b", trouble: "unplugged" }),
    rx({ id: "c", trouble: "unplugged" }),
  ];
  const waiting = ["valley", "harbour"].map((id) =>
    kept({
      id,
      device: "a",
      receiver: "a",
      pinned: "a",
      waiting: "unplugged",
      waiting_on: "a",
      waiting_why: "Receiver A isn't plugged in.",
    }),
  );
  assert.deepEqual(waiting.map(pinnedAway), [null, null]);
  jobs = jobsOf(all, waiting, trouble(all), none);
  assert.equal(jobs.a.trouble.next, "Its stations wait and start again when it's back.");
  assert.equal(jobs.b.trouble.next, "Its picture comes back when it's plugged in again.");
  // nothing pinned: given to A but written by B, it stays on B, so A only says its picture comes back
  const given = onB.map((k) => ({ ...k, pinned: null }));
  assert.deepEqual(given.map(pinnedAway), [null, null]);
  assert.deepEqual(
    ["any", "any"].map((pinned) => pinnedAway({ ...onB[0], pinned })),
    [null, null],
  );
  jobs = jobsOf(covered, given, trouble(covered), none);
  assert.equal(jobs.a.trouble.next, "Its picture comes back when it's plugged in again.");
  // written by the receiver it is pinned to, or not running: not away
  assert.equal(pinnedAway(kept({ pinned: "a", running: true, written_by: "a" })), null);
  assert.equal(pinnedAway(kept({ pinned: "a", running: false, written_by: "b" })), null);
});

test("from an older server, the lane whose receiver the kept list names is the one that says its stations wait", () => {
  // as an older server answered after A's stations went to B and B failed too: the radio view
  // lists them under B, where they were last put, while each station waits on A (pinned there,
  // and named in the server's sentence), with no waiting_on
  const fm = (id, running) => ({
    ...st(id === "valley" ? "Valley FM" : "Harbour Talk", running),
    id,
    mhz: id === "valley" ? 92.4 : 92.9,
  });
  const receivers = [
    rx({ id: "a", trouble: "unplugged" }),
    rx({ id: "b", trouble: "unplugged", stations: [fm("valley", false), fm("harbour", false)] }),
    rx({ id: "c" }),
  ];
  const why = "Receiver A isn't plugged in.";
  const stations = ["valley", "harbour"].map((id) =>
    kept({ id, device: "a", receiver: "a", pinned: "a", waiting: "unplugged", waiting_why: why }),
  );
  const jobs = jobsOf(
    receivers,
    stations,
    (id) => seenTrouble(receivers.find((r) => r.id === id)),
    none,
  );
  const named = stations.map((k) => keptOn(k, ["a", "b", "c"]));
  assert.deepEqual(named, ["a", "a"]);
  for (const k of stations)
    assert.equal(
      keptState(k, false, (id) => jobs[id].trouble).words,
      `Waiting: ${jobs.a.trouble.sentence}`,
    );
  assert.equal(jobs.a.trouble.next, "Its stations wait and start again when it's back.");
  assert.equal(jobs.b.trouble.next, "Its picture comes back when it's plugged in again.");
  assert.equal(jobs.c.trouble, null);
  // a stalled receiver's running stations wait on it, and its lane says they carry on
  const stalled = [
    rx({ id: "a", trouble: "stalled", stations: [fm("valley", true)] }),
    rx({ id: "b" }),
  ];
  const on = [kept({ id: "valley", device: "a", running: true, written_by: "a" })];
  const j2 = jobsOf(stalled, on, (id) => seenTrouble(stalled.find((r) => r.id === id)), none);
  assert.match(j2.a.trouble.next, /Its stations carry on/);
  assert.equal(
    keptState(on[0], false, (id) => j2[id].trouble).words,
    "Waiting: Receiver A isn't answering.",
  );
});

test("every kept line starts with a capital, wherever it is shown", () => {
  const lines = [
    ...["off", "confirm", "no_receiver", "unplugged", "held", "turn"].map(
      (w) =>
        keptState(
          kept({
            waiting: w,
            waiting_why: w === "unplugged" ? "Receiver C isn't plugged in." : null,
            pinned: "c",
          }),
          false,
        ).words,
    ),
    keptState(kept({ running: true }), false).words,
    keptState(kept({ running: true }), true).words,
    keptState(kept({ running: true }), false, () => jobOf(rx(), none, "stalled").trouble).words,
    keptState(kept({ available: false, reason: "its receiver is unplugged" }), false).words,
  ];
  for (const l of lines) assert.match(l, /^[A-Z]/, l);
});

test("Hear says a covering receiver's trouble in the same sentence, and waits for it to be back, or free where another program has it", () => {
  const jobs = Object.fromEntries(
    ["unplugged", "busy", "stalled", "failed"].map((k) => [k, jobOf(rx(), none, k)]),
  );
  assert.deepEqual(busyWith(jobs.unplugged), {
    sentence: "Receiver C isn't plugged in.",
    back: true,
  });
  assert.deepEqual(busyWith(jobs.busy), {
    sentence: "Receiver C is in use by another program.",
    back: false,
  });
  assert.equal(
    hearHint("c", false, busyWith(jobs.unplugged)),
    "Receiver C isn't plugged in: Hear it once it's back.",
  );
  assert.equal(
    hearHint("c", false, busyWith(jobs.stalled)),
    "Receiver C isn't answering: Hear it once it's back.",
  );
  assert.equal(
    hearHint("c", false, busyWith(jobs.failed)),
    "Receiver C doesn't start: Hear it once it's back.",
  );
  assert.equal(
    hearHint("c", false, busyWith(jobs.busy)),
    "Receiver C is in use by another program: Hear it once it's free.",
  );
  assert.equal(
    hearHint("c", true, busyWith(jobs.unplugged)),
    "Receiver C isn't plugged in: Hear it borrows another.",
  );
  // refused because no receiver rides it: the same words
  const m = {
    asking: null,
    ear: null,
    sound: false,
    refusal: {
      mhz: 120.5,
      code: "no_receiver",
      status: 400,
      message: "x",
      nearest: { id: "c", center_mhz: 120.3 },
    },
  };
  assert.equal(
    hearView(m, 120.5, "120.500", { cover: "c", busy: () => busyWith(jobs.unplugged) }).words,
    "Receiver C isn't plugged in: Hear it once it's back.",
  );
  // and a lane in trouble hears nothing
  assert.equal(
    laneHears({
      ear: true,
      paused: false,
      moving: false,
      busy: busyWith(jobs.unplugged),
      cls: "broadcast",
      ghost: false,
      policies: {},
    }),
    false,
  );
});

// -- how long a trouble lasts: as long as the radio view says -------------------------------------

/** Receivers as the radio view gives them, each with its trouble (or none). */
const view = (troubles) => Object.entries(troubles).map(([id, trouble]) => rx({ id, trouble }));

test("a trouble starts, changes and ends as the radio view says, at once", () => {
  const a = troublesOf({}, view({ a: null, c: "unplugged" }));
  assert.deepEqual(a, { c: "unplugged" });
  const b = troublesOf(a, view({ a: null, c: "busy" }));
  assert.deepEqual(b, { c: "busy" });
  // the first view that says it is fine ends it: the server keeps a trouble until samples come
  assert.deepEqual(troublesOf(b, view({ a: null, c: null })), {});
  // another program seen holding a receiver is busy too
  assert.deepEqual(
    troublesOf({}, [rx({ id: "b", held_elsewhere: { program: null, wavescribe: false } })]),
    { b: "busy" },
  );
});

test("nothing changed is the same object, so nothing draws again", () => {
  const t = troublesOf({}, view({ a: "stalled", c: "unplugged" }));
  assert.equal(troublesOf(t, view({ c: "unplugged", a: "stalled", b: null })), t);
  const fine = {};
  assert.equal(troublesOf(fine, view({ a: null })), fine);
});

test("a receiver no longer listed lets go of its trouble", () => {
  const t = troublesOf({}, view({ a: "busy", c: "unplugged" }));
  assert.deepEqual(troublesOf(t, view({ a: "busy", b: null })), { a: "busy" });
});

// -- what a screen reader is told ---------------------------------------------------------------

const news = (was, now, listed = ["a", "b", "c"]) =>
  troubleNews(was, now, listed, troubleSentence, troubleBack);

test("a screen reader is told once as a receiver goes into trouble, and once as it is back", () => {
  for (const k of KINDS) {
    const into = troublesOf({}, view({ c: k }));
    assert.equal(news({}, into), troubleSentence("c", k), k);
    // nothing while it lasts
    assert.equal(news(into, troublesOf(into, view({ c: k }))), "", k);
    assert.equal(news(into, troublesOf(into, view({ c: null }))), "Receiver C is back.", k);
  }
});

test("another trouble is told once; two receivers at once in one line; one taken away isn't back", () => {
  const a = { c: "unplugged" };
  assert.equal(news(a, { c: "busy" }), "Receiver C is in use by another program.");
  assert.equal(
    news({}, { b: "stalled", a: "unplugged" }),
    "Receiver A isn't plugged in. Receiver B isn't answering.",
  );
  assert.equal(news(a, {}, ["a", "b"]), "");
});

// -- the waterfall adapter itself, with a made-up server and clock ------------------------------------

/** The page's own modules import without extensions, as Vite resolves them. */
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

/** A server answering each waterfall ask with `answer()`, logging the paths asked. */
function server(answer) {
  const log = [];
  globalThis.fetch = async (url) => {
    log.push(url);
    return Response.json(answer());
  };
  globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
  return log;
}
const line = Buffer.from(new Uint8Array(1024).fill(40)).toString("base64");
const reply = (over = {}) => ({
  receiver: "c",
  center_hz: 120_300_000,
  sample_rate: 2_400_000,
  lo_hz: 119_100_000,
  hi_hz: 121_500_000,
  bins: 1024,
  floor_db: -120,
  step_db: 0.5,
  moved_at: null,
  rows: [],
  viewing: true,
  paused: false,
  held_elsewhere: null,
  trouble: null,
  ...over,
});
const settle = async () => {
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
};
/** Moves the clock on by `ms`, a step at a time, letting each answer come in. */
const pass = async (ms, step = 250) => {
  for (let t = 0; t < ms; t += step) {
    mock.timers.tick(step);
    await settle();
  }
};

test("the waterfall adapter asks nothing while its receiver is in trouble, however long, and at once when it is over", async () => {
  const { waterfallSource } = await import("../src/radio/data.ts");
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    let t = 0;
    const log = server(() => reply({ rows: [[++t, line]] }));
    const src = waterfallSource(
      "c",
      () => {},
      () => {},
    );
    await settle();
    await pass(2000);
    const usual = log.length;
    assert.ok(usual >= 4, `asked ${usual} times in two seconds`);
    // in trouble: nothing, however long (the server tries the receiver again by itself)
    src.hold(true);
    await settle();
    const held = log.length;
    await pass(60_000, 1000);
    assert.equal(log.length, held);
    // over: asked at once, and as usual after
    src.hold(false);
    await settle();
    assert.equal(log.length, held + 1);
    await pass(2000);
    assert.ok(log.length >= held + 4);
    src.stop();
    const stopped = log.length;
    await pass(5000, 1000);
    assert.equal(log.length, stopped);
  } finally {
    mock.timers.reset();
  }
});

test("held from the start, the adapter asks once as the lane opens and then nothing", async () => {
  const { waterfallSource } = await import("../src/radio/data.ts");
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const log = server(() => reply({ trouble: "unplugged", viewing: false }));
    const src = waterfallSource(
      "c",
      () => {},
      () => {},
    );
    src.hold(true);
    await settle();
    await pass(30_000, 1000);
    assert.equal(log.length, 1);
    src.stop();
  } finally {
    mock.timers.reset();
  }
});

test("the radio view gives each receiver its trouble and what holds it", async () => {
  const { radioView } = await import("../src/radio/data.ts");
  const base = {
    id: "c",
    center_mhz: 120.3,
    span_mhz: [119.1, 121.5],
    tunes_mhz: [[24, 1766]],
    stations: [],
  };
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [
        { ...base, trouble: "unplugged" },
        {
          ...base,
          id: "b",
          trouble: null,
          held_elsewhere: { program: "Example Radio App", other_wavescribe: false },
          busy_code: "other_program",
        },
        { ...base, id: "a", trouble: "melted" },
      ],
    });
  const v = await radioView();
  assert.deepEqual(
    v.receivers.map((r) => [r.id, r.trouble, r.held_elsewhere]),
    [
      ["c", "unplugged", null],
      ["b", null, { program: "Example Radio App", wavescribe: false }],
      ["a", null, null],
    ],
  );
  assert.deepEqual(v.receivers.map(seenTrouble), ["unplugged", "busy", null]);
});
