// What a receiver's move says: reading the server's answer (POST …/move and …/undo), the one line
// built from it (where the receiver went, what stopped, what is written now and by which receiver,
// what didn't start and why), its Undo and "Move C there", the refusal for pinned stations with
// Move anyway and Leave it, and a receiver held by a scan or the hand tuner. The answers are shaped
// as the server's, on the page fixture's made-up stations.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  andList,
  barText,
  centreWords,
  lineGone,
  movedBar,
  moveResultOf,
  refusedBar,
} from "../src/radio/moved.ts";
import * as moved from "../src/radio/moved.ts";

const VALLEY = { id: "valley", name: "Valley FM" },
  HARBOUR = { id: "harbour", name: "Harbour Talk" },
  SEA = { id: "sea", name: "Sea Line" };
const CH1 = { id: "ch1", name: "Channel 1" };
const answer = (over = {}) => ({
  receiver: { id: "a", center_mhz: 97, moved: true },
  stopped: [],
  started: [],
  handed: [],
  failed: [],
  instead: null,
  undo: { center_mhz: 92 },
  paused: false,
  ...over,
});
const live = (id) => id === "ch1";
const bar = (over, o = {}) => movedBar(moveResultOf(answer(over), "a"), { live, ...o });
const acts = (b) => b.acts.map((a) => a.label);
const kinds = (b) => b.acts.map((a) => a.act);

// ---- the answer ----

test("the answer is read as the server sends it", () => {
  const r = moveResultOf(
    {
      ...answer(),
      stopped: [VALLEY],
      started: [HARBOUR],
      handed: [{ ...SEA, to: "c" }],
      failed: [{ ...CH1, why: "Receiver A is unplugged." }],
      instead: { id: "b", center_mhz: 92.35 },
      paused: true,
    },
    "a",
  );
  assert.deepEqual(r.receiver, { id: "a", center_mhz: 97, moved: true });
  assert.deepEqual(r.stopped, [VALLEY]);
  assert.deepEqual(r.started, [HARBOUR]);
  assert.deepEqual(r.handed, [{ ...SEA, to: "c" }]);
  assert.deepEqual(r.failed, [{ ...CH1, why: "Receiver A is unplugged." }]);
  assert.deepEqual(r.instead, { id: "b", center_mhz: 92.35 });
  assert.deepEqual(r.undo, { center_mhz: 92 });
  assert.equal(r.paused, true);
});

test("anything malformed in the answer is left out, never guessed", () => {
  const r = moveResultOf(
    {
      stopped: [{ name: "no id" }, VALLEY, null],
      handed: [{ ...SEA }],
      failed: [{ id: "x" }],
      instead: { id: "b" },
      undo: {},
    },
    "a",
    95.5,
  );
  assert.deepEqual(r.receiver, { id: "a", center_mhz: 95.5, moved: true });
  assert.deepEqual(r.stopped, [VALLEY]);
  assert.deepEqual(r.handed, []); // handed without where to
  assert.deepEqual(r.failed, [{ id: "x", name: "x", why: "" }]);
  assert.equal(r.instead, null);
  assert.equal(r.undo, null);
  assert.equal(r.paused, false);
  assert.deepEqual(moveResultOf(null, "b").receiver, { id: "b", center_mhz: 0, moved: true });
});

// ---- the line after a move ----

test("a plain move says where the receiver went, with Undo, and nothing about kept stations", () => {
  const b = bar({});
  assert.equal(b.lead, "Receiver A moved to 97 MHz.");
  assert.deepEqual(b.rest, []);
  assert.equal(b.tone, "none");
  assert.deepEqual(kinds(b), [{ kind: "undo", rx: "a", mhz: 92 }]);
  assert.equal(b.acts[0].title, "Put receiver A back at 92 MHz");
  assert.equal(barText(b), "Receiver A moved to 97 MHz.");
});

test("a move that stopped kept stations says they stay kept and start again", () => {
  const one = bar({ stopped: [VALLEY] });
  assert.equal(
    barText(one),
    "Receiver A moved to 97 MHz. Valley FM stopped; still your station, it starts again when a receiver hears it.",
  );
  assert.equal(one.tone, "trouble");
  const two = bar({ stopped: [VALLEY, HARBOUR] });
  assert.deepEqual(two.rest, [
    "Valley FM and Harbour Talk stopped; still your stations, they start again when a receiver hears them.",
  ]);
  assert.deepEqual(acts(two), ["Undo"]);
});

test("a free receiver that could write what stopped is offered beside Undo", () => {
  const b = bar({ stopped: [VALLEY, HARBOUR], instead: { id: "b", center_mhz: 92.35 } });
  assert.deepEqual(acts(b), ["Move B there", "Undo"]);
  assert.deepEqual(b.acts[0].act, { kind: "instead", rx: "b", mhz: 92.35 });
  assert.equal(
    b.acts[0].title,
    "Move receiver B to 92.35 MHz, where it writes Valley FM and Harbour Talk",
  );
  // without anything stopped there is nothing for it to take over
  assert.deepEqual(acts(bar({ instead: { id: "b", center_mhz: 92.35 } })), ["Undo"]);
});

test("what this receiver writes now, and what another took over, is said by receiver", () => {
  const started = bar({ started: [VALLEY, HARBOUR] });
  assert.deepEqual(started.rest, ["Valley FM and Harbour Talk: written now by A."]);
  assert.equal(started.tone, "on");
  const handed = bar({
    handed: [
      { ...VALLEY, to: "c" },
      { ...HARBOUR, to: "c" },
    ],
  });
  assert.deepEqual(handed.rest, ["Valley FM and Harbour Talk: written now by C."]);
  // a receiver that came back over another takes its pinned stations over: handed to itself
  assert.deepEqual(bar({ handed: [{ ...VALLEY, to: "a" }] }).rest, [
    "Valley FM: written now by A.",
  ]);
  const both = bar({
    started: [SEA],
    handed: [
      { ...VALLEY, to: "b" },
      { ...HARBOUR, to: "c" },
    ],
  });
  assert.deepEqual(both.rest, [
    "Sea Line: written now by A.",
    "Valley FM: written now by B.",
    "Harbour Talk: written now by C.",
  ]);
});

test("private radio is shown live, never written", () => {
  assert.deepEqual(bar({ started: [CH1] }).rest, ["Channel 1: shown live now by A."]);
  assert.deepEqual(bar({ started: [CH1, VALLEY] }).rest, [
    "Channel 1: shown live now by A.",
    "Valley FM: written now by A.",
  ]);
  assert.deepEqual(bar({ handed: [{ ...CH1, to: "b" }] }).rest, [
    "Channel 1: shown live now by B.",
  ]);
});

test("a station that didn't start says so in the server's words, and isn't said to be written", () => {
  const b = bar({
    started: [VALLEY, SEA],
    failed: [{ ...SEA, why: "Its receiver is used by another program" }],
  });
  assert.deepEqual(b.rest, [
    "Valley FM: written now by A.",
    "Sea Line didn't start: Its receiver is used by another program.",
  ]);
  assert.equal(b.tone, "trouble");
  assert.deepEqual(bar({ failed: [{ ...SEA, why: "" }] }).rest, ["Sea Line didn't start."]);
  // the server's own full stop is kept, not doubled
  assert.deepEqual(bar({ failed: [{ ...SEA, why: "No room left on the disk." }] }).rest, [
    "Sea Line didn't start: No room left on the disk.",
  ]);
});

test("every part together, in order: written now, stopped, didn't start; then Move C there and Undo", () => {
  const b = bar({
    stopped: [HARBOUR],
    started: [VALLEY],
    handed: [{ ...CH1, to: "b" }],
    failed: [{ ...SEA, why: "Receiver C is unplugged." }],
    instead: { id: "c", center_mhz: 92.6 },
  });
  assert.equal(
    barText(b),
    "Receiver A moved to 97 MHz. Valley FM: written now by A. Channel 1: shown live now by B. " +
      "Harbour Talk stopped; still your station, it starts again when a receiver hears it. Sea Line didn't start: Receiver C is unplugged.",
  );
  assert.deepEqual(acts(b), ["Move C there", "Undo"]);
  assert.equal(b.tone, "trouble");
});

test("while listening is paused, what is written now waits, and the line says so", () => {
  assert.deepEqual(bar({ started: [VALLEY], paused: true }).rest, [
    "Valley FM: written now by A.",
    "Listening is paused: nothing is written until you resume.",
  ]);
  // nothing started: nothing to wait
  assert.deepEqual(bar({ stopped: [VALLEY], paused: true }).rest, [
    "Valley FM stopped; still your station, it starts again when a receiver hears it.",
  ]);
});

test("a receiver that didn't move says it is already there, and offers no Undo", () => {
  const b = bar({ receiver: { id: "a", center_mhz: 92, moved: false }, undo: null });
  assert.equal(barText(b), "Receiver A is already at 92 MHz.");
  assert.deepEqual(b.acts, []);
  assert.deepEqual(bar({ receiver: { id: "a", center_mhz: 92, moved: false } }).acts, []);
});

test("no Undo when the server gives nothing to go back to", () => {
  assert.deepEqual(bar({ undo: null }).acts, []);
});

// ---- Undo ----

test("Undo's answer is said the same way: the receiver is back, and what it writes again", () => {
  const b = bar(
    {
      receiver: { id: "a", center_mhz: 92, moved: true },
      started: [VALLEY, HARBOUR],
      undo: { center_mhz: 97 },
    },
    { undid: true },
  );
  assert.equal(
    barText(b),
    "Receiver A is back at 92 MHz. Valley FM and Harbour Talk: written now by A.",
  );
  // Undo again goes back to where the last move had taken it
  assert.deepEqual(kinds(b), [{ kind: "undo", rx: "a", mhz: 97 }]);
});

// ---- refusals ----

const pinned = (names, instead = null) => ({
  status: 400,
  code: "pinned",
  message:
    "Receiver A stays where it is: moving it stops Valley FM and Harbour Talk, pinned to it. Move it anyway, or unpin them first.",
  data: { code: "pinned", pinned: names, instead },
});

test("a move refused for pinned stations names them, with Move anyway and Leave it", () => {
  const b = refusedBar("a", 95, pinned([VALLEY, HARBOUR], { id: "b", center_mhz: 92.35 }), {
    live,
  });
  assert.equal(
    barText(b),
    "Receiver A stays: it is pinned to Valley FM and Harbour Talk. Moving it to 95 MHz would stop them being written.",
  );
  assert.equal(b.tone, "trouble");
  assert.deepEqual(acts(b), ["Move anyway", "Leave it"]);
  assert.deepEqual(kinds(b), [{ kind: "force", rx: "a", mhz: 95 }, { kind: "leave" }]);
  const one = refusedBar("a", 95, pinned([VALLEY]), { live });
  assert.deepEqual(one.rest, ["Moving it to 95 MHz would stop it being written."]);
  assert.equal(
    refusedBar("b", 446.1, pinned([CH1]), { live }).rest[0],
    "Moving it to 446.1 MHz would stop it being shown live.",
  );
  assert.equal(
    refusedBar("b", 446.1, pinned([CH1, VALLEY]), { live }).rest[0],
    "Moving it to 446.1 MHz would stop them being written or shown live.",
  );
});

test("a move refused across a V4's switch (path_switch) or beyond its receiver's reach (not_reached) says the server's sentence and offers nothing", () => {
  // the server's words: admin.refuse_across_switch for receiver A (a V4, 2.4 MHz wide) asked to
  // centre at 28.8 MHz, and check_tunable for receiver B (an R820T) asked to look at 6.07 MHz
  const cases = [
    [
      "a",
      28.8,
      "path_switch",
      "Receiver A at 28.8 MHz would take in both sides of 28.8 MHz, where it switches between shortwave and its direct path, and hears only one: centre it below 27.6 MHz, or at 30 MHz or above.",
    ],
    [
      "b",
      6.07,
      "not_reached",
      "Receiver B tunes 24 to 1766 MHz, no lower: below 24 MHz needs a receiver that reaches shortwave, such as an RTL-SDR Blog V4.",
    ],
  ];
  for (const [rx, mhz, code, message] of cases) {
    const b = refusedBar(rx, mhz, { status: 400, code, message, data: { code } });
    assert.equal(barText(b), message, code);
    assert.equal(b.tone, "trouble", code);
    assert.deepEqual(b.acts, [], code);
  }
});

test("a pinned refusal that names no station shows the server's sentence and offers nothing", () => {
  const b = refusedBar("a", 95, pinned([]));
  assert.equal(b.lead, pinned([]).message);
  assert.deepEqual(b.acts, []);
});

test("a receiver a scan or the hand tuner holds shows the server's message and nothing else", () => {
  const held = {
    status: 409,
    code: "held",
    message: "Receiver C is used by the hand tuner: let it go there first.",
    data: { code: "held", holder: "the hand tuner" },
  };
  const b = refusedBar("c", 125, held);
  assert.equal(barText(b), "Receiver C is used by the hand tuner: let it go there first.");
  assert.deepEqual(b.acts, []);
  assert.equal(b.tone, "trouble");
  // any other refusal too, a full stop added where it has none
  assert.equal(
    barText(
      refusedBar("a", 2000, {
        status: 400,
        code: null,
        message: "Receiver A tunes 24 to 1766 MHz: centre it in that range",
        data: {},
      }),
    ),
    "Receiver A tunes 24 to 1766 MHz: centre it in that range.",
  );
  assert.equal(
    barText(refusedBar("a", 95, { status: 500, code: null, message: "", data: {} })),
    "Receiver A didn't move.",
  );
});

// ---- words ----

test("names are listed in plain English, and a centre to the kHz at most", () => {
  assert.equal(andList([]), "");
  assert.equal(andList(["Valley FM"]), "Valley FM");
  assert.equal(andList(["A", "B"]), "A and B");
  assert.equal(andList(["A", "B", "C"]), "A, B and C");
  assert.equal(centreWords(92.35), "92.35 MHz");
  assert.equal(centreWords(446.1), "446.1 MHz");
  assert.equal(centreWords(120.0004), "120 MHz");
});

test("nothing a move says reads as heard, encrypted, or a promise", () => {
  const all = [
    bar({
      stopped: [VALLEY, HARBOUR],
      started: [SEA],
      handed: [{ ...CH1, to: "b" }],
      failed: [{ ...SEA, why: "x" }],
      instead: { id: "c", center_mhz: 92.6 },
      paused: true,
    }),
    bar({}, { undid: true }),
    refusedBar("a", 95, pinned([VALLEY, CH1])),
  ];
  for (const b of all) {
    const s = [barText(b), ...b.acts.map((a) => `${a.label} ${a.title ?? ""}`)].join(" ");
    assert.doesNotMatch(s, /heard|encrypt|safe|secure|guarantee|always/i, s);
  }
});

test("a move's line goes once the server has moved its receiver since: the person moves covering B off its stations, the keeper sends it back to cover", () => {
  // the person's move: B, covering for A at 92.35, goes four steps down to 87.55 and stops both stations
  const r = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 87.55, moved: true },
      stopped: [
        { id: "valley", name: "Valley FM" },
        { id: "harbour", name: "Harbour Talk" },
      ],
      started: [],
      handed: [],
      failed: [],
      instead: { id: "c", center_mhz: 92.4 },
      undo: { center_mhz: 92.35 },
    },
    "b",
    87.55,
  );
  const acts = movedBar(r).acts.map((a) => a.label);
  assert.ok(acts.includes("Undo") && acts.includes("Move C there"), acts.join(", "));
  const line = { rx: "b", at: r.receiver.center_mhz, shown: 10_000 };
  const view = (b, covering = null) => [
    { id: "a", center_mhz: 92 },
    { id: "b", center_mhz: b, covering },
    { id: "c", center_mhz: 120.3 },
  ];
  // a view asked before the line was shown may predate the move: it stays
  assert.equal(lineGone(line, view(92.35, { for: "a", back_to_mhz: 446.1 }), 9_500), false);
  // B where the move left it: it stays
  assert.equal(lineGone(line, view(87.55), 10_400), false);
  assert.equal(lineGone(line, view(87.5502), 10_400), false);
  // the keeper sent B back to cover, from there: the line goes (its Undo would go to 87.55, not 92.35)
  assert.equal(lineGone(line, view(92.35, { for: "a", back_to_mhz: 87.55 }), 12_100), true);
  // and when the cover goes back by itself, the same
  assert.equal(lineGone(line, view(446.1), 30_000), true);
  // a line that knows no place, or a receiver the view doesn't list: it stays
  assert.equal(lineGone({ ...line, at: null }, view(92.35), 12_100), false);
  assert.equal(lineGone({ ...line, rx: "d" }, view(92.35), 12_100), false);
});

test("a move of a covering receiver names the stations it left waiting for their own receiver, after what moved, in one line", () => {
  const S = {
    valley: "Valley FM",
    harbour: "Harbour Talk",
    river: "River Radio",
    sample: "Sample Talk",
  };
  const answer = (waiting, extra = {}) =>
    moveResultOf(
      {
        receiver: { id: "b", center_mhz: 87.55, moved: true },
        stopped: waiting.map((id) => ({ id, name: S[id] })),
        started: [],
        handed: [],
        failed: [],
        instead: null,
        undo: { center_mhz: 92.35 },
        paused: false,
        waiting,
        ...extra,
      },
      "b",
      87.55,
    );
  const opts = { name: (id) => S[id] ?? null, waitsFor: () => "a" };
  // the answer's ids, in its order; none where it says nothing
  assert.deepEqual(answer(["valley", "harbour"]).waiting, ["valley", "harbour"]);
  assert.deepEqual(
    moveResultOf({ receiver: { id: "b", center_mhz: 87.55, moved: true } }, "b").waiting,
    [],
  );
  assert.deepEqual(
    moveResultOf({ receiver: { id: "b", center_mhz: 87.55, moved: true }, waiting: "valley" }, "b")
      .waiting,
    [],
  );
  // one, two, more: right after what moved, and not said to have stopped as well
  let bar = movedBar(answer(["valley"]), opts);
  assert.deepEqual(
    [bar.lead, bar.rest],
    ["Receiver B moved to 87.55 MHz.", ["Valley FM waits for A."]],
  );
  bar = movedBar(answer(["valley", "harbour"]), opts);
  assert.deepEqual(bar.rest, ["Valley FM and Harbour Talk wait for A."]);
  assert.equal(
    barText(bar),
    "Receiver B moved to 87.55 MHz. Valley FM and Harbour Talk wait for A.",
  );
  assert.equal(bar.tone, "trouble");
  assert.equal(
    movedBar(answer(["valley", "harbour", "river"]), opts).rest[0],
    "Valley FM, Harbour Talk and 1 more wait for A.",
  );
  assert.equal(
    movedBar(answer(["valley", "harbour", "river", "sample"]), opts).rest[0],
    "Valley FM, Harbour Talk and 2 more wait for A.",
  );
  // its Undo stays: the person's own move, and it puts B back covering
  assert.deepEqual(
    bar.acts.map((a) => [a.label, a.act.mhz]),
    [["Undo", 92.35]],
  );
  // what else it stopped is still said so
  const more = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 87.55, moved: true },
      stopped: [
        { id: "valley", name: "Valley FM" },
        { id: "sample", name: "Sample Talk" },
      ],
      started: [],
      handed: [],
      failed: [],
      instead: null,
      undo: { center_mhz: 92.35 },
      waiting: ["valley"],
    },
    "b",
    87.55,
  );
  assert.deepEqual(movedBar(more, opts).rest, [
    "Valley FM waits for A.",
    "Sample Talk stopped; still your station, it starts again when a receiver hears it.",
  ]);
  // a name the answer doesn't give comes from the stations view, else the id; each receiver its own sentence
  const named = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 87.55, moved: true },
      stopped: [],
      undo: { center_mhz: 92.35 },
      waiting: ["river", "harbour", "x9"],
    },
    "b",
    87.55,
  );
  assert.deepEqual(
    movedBar(named, {
      name: (id) => S[id] ?? null,
      waitsFor: (id) => (id === "harbour" ? "c" : "a"),
    }).rest,
    ["River Radio and x9 wait for A.", "Harbour Talk waits for C."],
  );
  assert.deepEqual(movedBar(answer(["valley"]), { name: opts.name }).rest, [
    "Valley FM waits for its own receiver.",
  ]);
  // nothing waiting: as before
  assert.deepEqual(movedBar(answer([]), opts).rest, []);
  assert.equal(movedBar(answer([]), opts).tone, "none");
});

test("Undo with no move of the person's own is refused in the server's sentence, with nothing more offered", () => {
  const bar = refusedBar("b", 92.35, {
    status: 400,
    code: null,
    message: "Receiver B has no move of yours to undo",
    data: {},
  });
  assert.deepEqual(
    [bar.lead, bar.rest, bar.acts, bar.tone],
    ["Receiver B has no move of yours to undo.", [], [], "trouble"],
  );
  // after the person's Undo, the answer's own Undo is offered again: theirs, so never refused
  const undone = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 92.35, moved: true },
      stopped: [],
      started: [{ id: "valley", name: "Valley FM" }],
      undo: { center_mhz: 87.55 },
      waiting: [],
    },
    "b",
  );
  assert.deepEqual(
    movedBar(undone, { undid: true }).acts.map((a) => a.label),
    ["Undo"],
  );
  // and none where nothing moved
  assert.deepEqual(
    movedBar(
      moveResultOf({ receiver: { id: "b", center_mhz: 92.35, moved: false }, undo: null }, "b"),
      {},
    ).acts,
    [],
  );
});

test("the waiting sentence names only the stations that still wait, and goes once none do; the line and its Undo stay", () => {
  const S = { valley: "Valley FM", harbour: "Harbour Talk", river: "River Radio" };
  const r = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 87.55, moved: true },
      stopped: [
        { id: "valley", name: "Valley FM" },
        { id: "harbour", name: "Harbour Talk" },
        { id: "river", name: "River Radio" },
      ],
      started: [],
      handed: [],
      failed: [],
      instead: null,
      undo: { center_mhz: 92.35 },
      waiting: ["valley", "harbour", "river"],
    },
    "b",
    87.55,
  );
  // each station's waiting_on, as the stations view says now
  const view = (on) => ({
    name: (id) => S[id] ?? null,
    waitsFor: (id) => on[id] ?? null,
    stillWaits: (id) => !!on[id],
  });
  assert.equal(
    movedBar(r, view({ valley: "a", harbour: "a", river: "a" })).rest[0],
    "Valley FM, Harbour Talk and 1 more wait for A.",
  );
  // Harbour Talk is home: only the others are named
  assert.deepEqual(movedBar(r, view({ valley: "a", river: "a" })).rest, [
    "Valley FM and River Radio wait for A.",
  ]);
  assert.deepEqual(movedBar(r, view({ river: "a" })).rest, ["River Radio waits for A."]);
  // none wait: only the sentence goes; what moved and Undo stay
  const home = movedBar(r, view({}));
  assert.deepEqual(
    [home.lead, home.rest, home.acts.map((a) => a.label), home.tone],
    ["Receiver B moved to 87.55 MHz.", [], ["Undo"], "none"],
  );
  // not known yet (no stations view asked after the line): as the answer said
  assert.equal(
    movedBar(r, { name: (id) => S[id] ?? null, waitsFor: () => "a" }).rest[0],
    "Valley FM, Harbour Talk and 1 more wait for A.",
  );
});

test("the stopped sentence names only the stations that don't run again, on any receiver; Move C there goes with it, Undo stays", () => {
  const { runsNow, waitsNow } = moved;
  const r = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 97.5, moved: true },
      stopped: [
        { id: "valley", name: "Valley FM" },
        { id: "harbour", name: "Harbour Talk" },
      ],
      started: [],
      handed: [],
      failed: [],
      instead: { id: "c", center_mhz: 92.65 },
      undo: { center_mhz: 92.35 },
      waiting: [],
    },
    "b",
    97.5,
  );
  // the stations view now: kept stations as it lists them
  const st = (over) => ({
    id: "x",
    name: "X",
    running: false,
    waiting: null,
    waiting_on: null,
    ...over,
  });
  const bar = (list) =>
    movedBar(r, {
      runsAgain: (id) => runsNow(list.find((k) => k.id === id)),
      stillWaits: (id) => waitsNow(list.find((k) => k.id === id)),
    });
  let b = bar([st({ id: "valley" }), st({ id: "harbour" })]);
  assert.deepEqual(
    [b.rest, b.acts.map((a) => a.label), b.tone],
    [
      [
        "Valley FM and Harbour Talk stopped; still your stations, they start again when a receiver hears them.",
      ],
      ["Move C there", "Undo"],
      "trouble",
    ],
  );
  // Harbour Talk runs again on another receiver (C, sent to cover it): running anywhere counts
  b = bar([st({ id: "valley" }), st({ id: "harbour", running: true, written_by: "c" })]);
  assert.deepEqual(
    [b.rest, b.acts.map((a) => a.title)],
    [
      ["Valley FM stopped; still your station, it starts again when a receiver hears it."],
      [
        "Move receiver C to 92.65 MHz, where it writes Valley FM",
        "Put receiver B back at 92.35 MHz",
      ],
    ],
  );
  // both run again (one on C, one back on B's old home): the sentence and Move C there go; what moved and Undo stay
  b = bar([
    st({ id: "valley", running: true, written_by: "a" }),
    st({ id: "harbour", running: true, written_by: "c" }),
  ]);
  assert.deepEqual(
    [b.lead, b.rest, b.acts.map((a) => a.label), b.tone],
    ["Receiver B moved to 97.5 MHz.", [], ["Undo"], "none"],
  );
  // running but waiting (its receiver stalled) isn't running again; a station gone from the list isn't either
  b = bar([st({ id: "valley", running: true, waiting: "unplugged" })]);
  assert.equal(
    b.rest[0],
    "Valley FM and Harbour Talk stopped; still your stations, they start again when a receiver hears them.",
  );
  // what the move left waiting is said by its own sentence, never as stopped, whatever it does now
  const w = moveResultOf(
    {
      receiver: { id: "b", center_mhz: 87.55, moved: true },
      stopped: [{ id: "valley", name: "Valley FM" }],
      undo: { center_mhz: 92.35 },
      waiting: ["valley"],
    },
    "b",
    87.55,
  );
  assert.deepEqual(
    movedBar(w, {
      waitsFor: () => "a",
      stillWaits: (id) => waitsNow(st({ id, waiting: "unplugged", waiting_on: "a" })),
      runsAgain: () => false,
    }).rest,
    ["Valley FM waits for A."],
  );
  assert.deepEqual(
    movedBar(w, { waitsFor: () => "a", stillWaits: () => false, runsAgain: () => true }).rest,
    [],
  );
  assert.equal(waitsNow(st({ waiting_on: "any" })), false);
});
