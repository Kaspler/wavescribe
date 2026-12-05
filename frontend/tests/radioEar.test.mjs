// The Ear on the Radio screen: one frequency heard live on whichever running receiver covers it.
// Its answers read, the screen's state through every step (idle, opening, playing, its receiver
// taken away, refused, held by a scan or the hand tuner, paused), and what the Selected panel says.
// The player here is a stand-in that records what it was asked: nothing is ever played.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  EAR0,
  NoEar,
  busyWith,
  earActions,
  earBusy,
  earClient,
  earLabel,
  earOf,
  earRefusalOf,
  earStep,
  hearHint,
  hearRule,
  hearView,
  sameMhz,
} from "../src/radio/ear.ts";
import { refusedWords } from "../src/radio/hearAsk.ts";
import { policiesOf } from "../src/radio/words.ts";
import { K, confirmationsWith } from "./kindTable.mjs";

/** A made-up answer: the ear on 94.1 MHz, riding receiver A. */
const EAR = {
  mhz: 94.1,
  mode: "wfm",
  squelch_db: null,
  receiver: "a",
  kept: null,
  privacy: "broadcast",
  band: "fm",
  retention: "not kept until you keep it",
  signal_db: -42.5,
  squelch_open: true,
  rds: { ps: "EXAMPLE" },
  started: 1000,
  stopped: null,
};
const refused = (status, code, message, data = {}) =>
  Object.assign(new Error(message), {
    status,
    code,
    message,
    data: { error: message, code, ...data },
  });
const run = (events, m = EAR0) => events.reduce(earStep, m);

/** A stand-in player: records each start (only once the request said yes, as the page's player
 * asks for the stream only then) and stop; plays nothing. */
function stand() {
  const calls = [];
  let on = false;
  return {
    calls,
    start: async (label, ask) => {
      calls.push(["ready", label]); // in the click: what the browser needs for sound, silent
      if (!(await ask())) return false;
      calls.push(["start", label]);
      on = true;
      return true;
    },
    stop: () => {
      calls.push(["stop"]);
      on = false;
    },
    playing: () => on,
  };
}
/** What was started and stopped, without the silent readying in the click. */
const sounded = (calls) => calls.filter(([c]) => c !== "ready");

/** A stand-in server for the ear, answering from `script` by method; records each request (its
 * /api/v1 path and body). */
function server(script) {
  const asked = [];
  const call = async (method, path, { body } = {}) => {
    asked.push([method, path, body]);
    const a = script[method];
    const r = typeof a === "function" ? a(body) : a;
    if (r instanceof Error) throw r;
    return r;
  };
  return { asked, client: earClient(call) };
}

/** Runs `f` over earActions with a stand-in server and player, keeping the model as the screen
 * would; gives the model after, and what was asked and played. */
async function acted(script, f, m0 = { ...EAR0, missing: false }) {
  let m = m0;
  const s = server(script),
    p = stand();
  const a = earActions(s.client, p, (e) => {
    m = earStep(m, e);
  });
  await f(a, p, () => m);
  return { m, asked: s.asked, played: p.calls };
}

// -- answers ------------------------------------------------------------------------------------

test("an ear is read from the server's answer, with its name off the air", () => {
  const e = earOf({ ear: EAR });
  assert.deepEqual(
    [
      e.mhz,
      e.mode,
      e.receiver,
      e.kept,
      e.privacy,
      e.band,
      e.retention,
      e.signal_db,
      e.squelch_open,
      e.rds,
      e.started,
      e.stopped,
    ],
    [
      94.1,
      "wfm",
      "a",
      null,
      "broadcast",
      "fm",
      "not kept until you keep it",
      -42.5,
      true,
      "EXAMPLE",
      1000,
      null,
    ],
  );
  // the ear itself reads the same, and a plain-text name too
  assert.equal(earOf(EAR).mhz, 94.1);
  assert.equal(earOf({ ear: { ...EAR, rds: "SAMPLE" } }).rds, "SAMPLE");
});

test("no ear, or one without a frequency, is none; a field of the wrong kind is left out", () => {
  for (const v of [
    { ear: null },
    null,
    undefined,
    "x",
    [],
    { ear: { mode: "wfm" } },
    { ear: { ...EAR, mhz: "94.1" } },
  ])
    assert.equal(earOf(v), null, JSON.stringify(v));
  const e = earOf({
    ear: { ...EAR, receiver: 3, signal_db: "loud", squelch_open: "yes", stopped: "" },
  });
  assert.deepEqual([e.receiver, e.signal_db, e.squelch_open, e.stopped], [null, null, null, null]);
});

test("a refusal keeps the server's code and sentence, and the nearest receiver for no_receiver", () => {
  const r = earRefusalOf(
    97.5,
    refused(400, "no_receiver", "No receiver hears 97.5 MHz.", {
      nearest: { id: "b", center_mhz: 97.2 },
    }),
  );
  assert.deepEqual(r, {
    mhz: 97.5,
    status: 400,
    code: "no_receiver",
    message: "No receiver hears 97.5 MHz.",
    nearest: { id: "b", center_mhz: 97.2 },
  });
  assert.equal(
    earRefusalOf(97.5, refused(400, "no_receiver", "x", { nearest: null })).nearest,
    null,
  );
  assert.equal(
    earRefusalOf(97.5, refused(400, "no_receiver", "x", { nearest: { id: "b" } })).nearest,
    null,
  );
});

// -- the requests -------------------------------------------------------------------------------

test("Hear asks POST /api/v1/radio/ear with the frequency, its mode", async () => {
  const s = server({ POST: { ear: EAR }, GET: { ear: EAR }, DELETE: { ear: null } });
  assert.equal((await s.client.hear({ mhz: 94.1, mode: "wfm", acknowledge: true })).mhz, 94.1);
  assert.equal((await s.client.now()).receiver, "a");
  await s.client.stop();
  assert.deepEqual(s.asked, [
    ["POST", "/api/v1/radio/ear", { mhz: 94.1, mode: "wfm" }],
    ["GET", "/api/v1/radio/ear", undefined],
    ["DELETE", "/api/v1/radio/ear", undefined],
  ]);
  // no mode is left out; the tick is never part of the request (it confirms by its own call)
  await s.client.hear({ mhz: 120.5 });
  assert.deepEqual(s.asked.at(-1)[2], { mhz: 120.5, mode: undefined });
});

test("Hear it ticked: the kind refused is confirmed once, then asked again", async () => {
  const asked = [],
    was = globalThis.fetch;
  const answer = (status, body) => Response.json(body, { status });
  const serve = (script) => {
    asked.length = 0;
    globalThis.fetch = async (url, init) => {
      asked.push([init.method, String(url), init.body ? JSON.parse(init.body) : undefined]);
      return script.shift() ?? answer(500, {});
    };
  };
  const unconfirmed = (privacy) =>
    answer(409, { code: "acknowledge", error: "Confirm first.", privacy, says: "I may." });
  const ask = { mhz: 156.8, mode: "nfm" };
  const client = earClient();
  try {
    serve([unconfirmed("utility"), answer(200, {}), answer(200, { ear: { ...EAR, mhz: 156.8 } })]);
    assert.equal((await client.hear({ ...ask, acknowledge: "utility" })).mhz, 156.8);
    assert.deepEqual(asked, [
      ["POST", "/api/v1/radio/ear", ask],
      ["POST", "/api/v1/radio/confirmations/utility/listen", undefined],
      ["POST", "/api/v1/radio/ear", ask],
    ]);
    // without the tick nothing is confirmed: the refusal shows its sentence to tick
    serve([unconfirmed("utility")]);
    await assert.rejects(client.hear(ask), (e) => e.code === "acknowledge");
    assert.equal(asked.length, 1);
    // confirmed, and still refused: no second confirmation, the refusal shows
    serve([unconfirmed("utility"), answer(200, {}), unconfirmed("private")]);
    await assert.rejects(
      client.hear({ ...ask, acknowledge: "utility" }),
      (e) => e.code === "acknowledge" && e.data.privacy === "private",
    );
    assert.equal(asked.length, 3);
  } finally {
    globalThis.fetch = was;
  }
});

test("a tick shown for one kind never confirms another: its ask is shown", async () => {
  const asked = [],
    was = globalThis.fetch;
  const mine = { kind: "private", privacy: "private", says: "Mine." };
  globalThis.fetch = async (url, init) => {
    asked.push([init.method, String(url)]);
    return Response.json(
      { code: "acknowledge", error: "Confirm first.", ...mine },
      { status: 409 },
    );
  };
  try {
    await assert.rejects(
      earClient().hear({ mhz: 446.1, mode: "nfm", acknowledge: "utility" }),
      (e) => e.code === "acknowledge" && e.data.kind === "private",
    );
    assert.deepEqual(asked, [["POST", "/api/v1/radio/ear"]]); // nothing confirmed
    // the page shows the kind the server names: its own sentence, to tick
    const r = await acted({ POST: refused(409, "acknowledge", "Confirm first.", mine) }, (a) =>
      a.hear({ mhz: 446.1, mode: "nfm", acknowledge: "utility", label: "446.1 MHz" }),
    );
    assert.deepEqual([r.m.refusal.kind, r.m.refusal.says], ["private", "Mine."]);
    assert.equal(hearView(r.m, 446.1, "446.1").state, "confirm");
    assert.equal(asked.length, 1);
  } finally {
    globalThis.fetch = was;
  }
});

test("a server without the ear (404, no code) is NoEar; stopping one there is nothing; other refusals go through", async () => {
  for (const gone of [refused(404, null, "Not found"), refused(404, "no_route", "No route.")]) {
    const s = server({ POST: gone, GET: gone, DELETE: gone });
    await assert.rejects(s.client.hear({ mhz: 94.1 }), NoEar);
    await assert.rejects(s.client.now(), NoEar);
    await s.client.stop();
  }
  const t = server({ POST: refused(400, "acknowledge", "Confirm first.") });
  await assert.rejects(
    t.client.hear({ mhz: 94.1 }),
    (e) => e.code === "acknowledge" && !(e instanceof NoEar),
  );
});

test("one act, one request: the same Hear asked again while it is on its way is that one, whichever client asks", async () => {
  const asked = [],
    waiting = [];
  const call = (method, path, { body }) => {
    asked.push(body);
    return new Promise((ok) => waiting.push(() => ok({ ear: { ...EAR, mhz: body.mhz } })));
  };
  const answer = () => waiting.splice(0).forEach((f) => f());
  const bar = earClient(call),
    screen = earClient(call);
  const req = { mhz: 94.1, mode: "wfm", acknowledge: false };
  const all = [bar.hear(req), screen.hear(req), screen.hear({ ...req })];
  assert.equal(asked.length, 1, "sent once: each one sent would start a borrowed receiver again");
  answer();
  const got = await Promise.all(all);
  assert.ok(got.every((e) => e.mhz === 94.1));
  // asked again once answered: a new act, a new request; anything else asked is its own
  const again = screen.hear(req);
  const other = screen.hear({ ...req, mhz: 94.5 });
  assert.equal(asked.length, 3);
  answer();
  assert.equal((await other).mhz, 94.5);
  assert.equal((await again).mhz, 94.1);
  // a refusal is shared alike, and the next act asks afresh
  const refuse = (method, path, { body }) => {
    asked.push(body);
    return new Promise((_, no) =>
      setTimeout(() => no(refused(400, "no_receiver", "No receiver.")), 5),
    );
  };
  const c = earClient(refuse);
  const n = asked.length;
  await Promise.all([assert.rejects(c.hear({ mhz: 97.5 })), assert.rejects(c.hear({ mhz: 97.5 }))]);
  assert.equal(asked.length, n + 1);
});

test("one act, one sound: the same Hear asked twice at once readies the page's player once", async () => {
  const r = await acted(
    { POST: () => new Promise((ok) => setTimeout(() => ok({ ear: EAR }), 5)) },
    async (a) => {
      const req = { mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" };
      const [x, y] = await Promise.all([a.hear(req), a.hear({ ...req })]);
      assert.deepEqual([x, y], [null, null]);
    },
  );
  assert.deepEqual(r.played, [
    ["ready", "94.1 MHz"],
    ["start", "94.1 MHz"],
  ]);
  assert.equal(r.asked.length, 1);
});

// -- the screen's state, step by step ------------------------------------------------------------

test("idle: nothing asked, nothing playing; a server without the ear hides Hear", async () => {
  assert.deepEqual(EAR0, { missing: null, ear: null, asking: null, refusal: null, sound: false });
  assert.equal(earBusy(EAR0), false);
  const r = await acted({ GET: refused(404, null, "Not found") }, (a) => a.ask(), EAR0);
  assert.equal(r.m.missing, true);
  const ok = await acted({ GET: { ear: null } }, (a) => a.ask(), EAR0);
  assert.deepEqual([ok.m.missing, ok.m.ear], [false, null]);
  assert.equal(hearView(ok.m, 94.1, "94.1").state, "idle");
});

test("opening: asked, not yet answered; the sound starts only once the server answers", async () => {
  let during;
  const r = await acted(
    {
      POST: () => {
        during = "asked";
        return { ear: EAR };
      },
    },
    async (a, p, m) => {
      const going = a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
      assert.equal(m().asking, 94.1);
      assert.equal(hearView(m(), 94.1, "94.1").state, "opening");
      assert.equal(hearView(m(), 94.1, "94.1").words, "Tuning in to 94.1 MHz…");
      assert.deepEqual(p.calls, [["ready", "94.1 MHz"]]); // made ready in the click; nothing plays before the answer
      assert.equal(earBusy(m()), true);
      await going;
    },
  );
  assert.equal(during, "asked");
  assert.deepEqual(r.played, [
    ["ready", "94.1 MHz"],
    ["start", "94.1 MHz"],
  ]);
  assert.equal(r.m.asking, null);
});

test("playing where voice is single sideband: Hear it says the server's note beside where it plays; nowhere else", async () => {
  const note =
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled hiss, not words.";
  const ssb = { ...EAR, mhz: 14.2, mode: "am", band: "20m", privacy: "amateur", note };
  const m = run(
    [
      { t: "ask", mhz: 14.2 },
      { t: "answer", ear: earOf({ ear: ssb }) },
      { t: "sound", on: true },
    ],
    { ...EAR0, missing: false },
  );
  assert.equal(earOf({ ear: ssb }).note, note);
  const v = hearView(m, 14.2, "14.200");
  assert.equal(v.state, "playing");
  assert.equal(v.note, note);
  // the server's null outside such bands, or a blank one: no note at all
  for (const none of [null, "", "  "])
    assert.equal("note" in earOf({ ear: { ...ssb, note: none } }), false, String(none));
  // only while it plays: asked for, nothing yet to say
  assert.equal(hearView({ ...m, sound: false }, 14.2, "14.200").note, undefined);
  // the panel's line shows it after what it hears
  const hear = readFileSync(new URL("../src/radio/Hear.tsx", import.meta.url), "utf8");
  assert.match(
    hear,
    /\{v\.hears && [^\n]*\n\s*\{v\.note && <span className="rd-hear-q"> \{v\.note\}<\/span>\}/,
  );
});

test("playing: the server's ear at this frequency, sounding here, on which receiver and what is kept of it", () => {
  const m = run(
    [
      { t: "ask", mhz: 94.1 },
      { t: "answer", ear: earOf({ ear: EAR }) },
      { t: "sound", on: true },
    ],
    { ...EAR0, missing: false },
  );
  assert.deepEqual(hearView(m, 94.1, "94.1"), {
    state: "playing",
    words: "You hear it on A",
    hears: null,
    nearest: null,
    kept: "· not kept",
    move: null,
  });
  // a few kHz off is the same channel; another frequency is idle
  assert.equal(hearView(m, 94.104, "94.1").state, "playing");
  assert.equal(hearView(m, 92.4, "92.4").state, "idle");
  // the server's ear without this page's sound (another sound took its place) isn't "you hear it"
  assert.equal(hearView({ ...m, sound: false }, 94.1, "94.1").state, "idle");
  // private radio: its own line, as the server words it
  const pv = run(
    [
      {
        t: "answer",
        ear: earOf({
          ear: { ...EAR, privacy: "private", retention: "words shown live, never kept" },
        }),
      },
      { t: "sound", on: true },
    ],
    m,
  );
  assert.equal(hearView(pv, 94.1, "94.1").kept, "· words shown live, never kept");
});

test("a receiver taken away: moved away or unplugged, the panel says no receiver is on it now", async () => {
  const moved = run([{ t: "told", ear: earOf({ ear: { ...EAR, stopped: "moved" } }) }], {
    ...EAR0,
    missing: false,
    sound: true,
  });
  assert.deepEqual(hearView(moved, 94.1, "94.1"), {
    state: "away",
    words: "No receiver on 94.1 now: receiver A moved away.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  const out = run([{ t: "told", ear: earOf({ ear: { ...EAR, stopped: "unplugged" } }) }], moved);
  assert.equal(
    hearView(out, 94.1, "94.1").words,
    "No receiver on 94.1 now: receiver A was unplugged.",
  );
  assert.equal(
    hearView(
      run(
        [{ t: "told", ear: earOf({ ear: { ...EAR, receiver: null, stopped: "moved" } }) }],
        moved,
      ),
      94.1,
      "94.1",
    ).words,
    "No receiver on 94.1 now: its receiver moved away.",
  );
  // another ear asked for elsewhere: this frequency is simply not heard any more
  assert.equal(
    hearView(run([{ t: "told", ear: earOf({ ear: { ...EAR, mhz: 97.5 } }) }], moved), 94.1, "94.1")
      .state,
    "idle",
  );
  // the stream ends when its receiver goes: the page asks why, and keeps the reason, stopping nothing
  const r = await acted(
    { POST: { ear: EAR }, GET: { ear: { ...EAR, stopped: "moved" } } },
    async (a, p) => {
      await a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
      p.stop();
      await a.soundEnded();
    },
  );
  assert.equal(r.m.ear.stopped, "moved");
  assert.ok(!r.asked.some(([meth]) => meth === "DELETE"));
});

test("a sound ended some other way (a recording took it, Stop elsewhere) leaves the server's ear: only the person's Stop ends it", async () => {
  const r = await acted(
    { POST: { ear: EAR }, GET: { ear: EAR }, DELETE: { ear: null } },
    async (a) => {
      await a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
      await a.soundEnded();
    },
  );
  assert.equal(r.m.ear.mhz, 94.1);
  assert.deepEqual(
    r.asked.map(([meth]) => meth),
    ["POST", "GET"],
  );
});

test("unheard: the server ended an ear nothing read, and the panel says so", () => {
  const m = run([{ t: "told", ear: earOf({ ...EAR, stopped: "unheard" }) }], {
    ...EAR0,
    missing: false,
  });
  assert.deepEqual(hearView(m, 94.1, "94.1"), {
    state: "away",
    words: "Stopped: nothing was listening.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
});

test("Stop: the sound stops, then the server's ear, and the panel is idle", async () => {
  const r = await acted({ POST: { ear: EAR }, DELETE: { ear: null } }, async (a) => {
    await a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
    await a.stop();
  });
  assert.deepEqual(sounded(r.played), [["start", "94.1 MHz"], ["stop"]]);
  assert.deepEqual(
    r.asked.map(([meth]) => meth),
    ["POST", "DELETE"],
  );
  assert.deepEqual([r.m.ear, r.m.sound, r.m.asking], [null, false, null]);
  assert.equal(hearView(r.m, 94.1, "94.1").state, "idle");
});

test("refused for confirmation: the panel asks for the tick, and nothing plays", async () => {
  const says =
    "I may listen to aircraft and ship radio where I am, and I take responsibility for doing so.";
  const r = await acted(
    {
      POST: refused(409, "acknowledge", "Listening waits until you confirm.", {
        kind: "utility",
        act: "listen",
        says,
      }),
    },
    (a) => a.hear({ mhz: 120.5, mode: "am", acknowledge: false, label: "120.5 MHz" }),
  );
  assert.deepEqual(sounded(r.played), []);
  // the refusal carries the server's sentence, which the tick then shows as it is
  assert.equal(r.m.refusal.says, says);
  const v = hearView(r.m, 120.5, "120.500");
  assert.equal(v.state, "confirm");
  assert.equal(
    v.words,
    "Listening to this kind of radio asks you first: tick the sentence above if it's true for you, then Hear it again.",
  );
  assert.doesNotMatch(v.words, /may receive/);
});

test("refused for no receiver: none tunes there (one that can goes by itself, a loan), said in the server's words, with no move offered", async () => {
  const r = await acted(
    {
      POST: refused(
        400,
        "no_receiver",
        "No receiver can hear 97.5 MHz: none of them tunes there.",
        { nearest: null },
      ),
    },
    (a) => a.hear({ mhz: 97.5, mode: "wfm", acknowledge: false, label: "97.5 MHz" }),
  );
  assert.deepEqual(hearView(r.m, 97.5, "97.5"), {
    state: "no_receiver",
    words: "No receiver can hear 97.5 MHz: none of them tunes there.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  // an older server's nearest is no offer any more
  const old = run(
    [
      {
        t: "refused",
        refusal: earRefusalOf(
          97.5,
          refused(400, "no_receiver", "No receiver hears 97.5 MHz.", {
            nearest: { id: "b", center_mhz: 97.2 },
          }),
        ),
      },
    ],
    r.m,
  );
  assert.equal(hearView(old, 97.5, "97.5").move, null);
  assert.deepEqual(sounded(r.played), []);
});

test("refused beyond every receiver's reach (not_reached): refused, never busy, the panel and the bar saying the server's sentence", async () => {
  // Hear it below what any receiver tunes: not_reached, check_tunable's words (radio/ear.py
  // play); /api/v1 answers 409, an older server 400: the same refusal, never busy
  const says = "No receiver tunes below 0.5 MHz: long wave isn't received.";
  for (const status of [400, 409]) {
    const r = await acted({ POST: refused(status, "not_reached", says) }, (a) =>
      a.hear({ mhz: 0.2, mode: "am", acknowledge: false, label: "0.200 MHz" }),
    );
    const v = hearView(r.m, 0.2, "0.200");
    assert.equal(r.m.refusal.code, "not_reached", String(status));
    assert.equal(v.state, "refused", String(status));
    assert.equal(v.words, says, String(status));
    assert.equal(refusedWords(r.m.refusal, "0.200"), says, String(status));
    assert.deepEqual(sounded(r.played), [], String(status));
  }
});

test("what can't be heard as asked (bad_…) is refused, never busy", async () => {
  const says = "Not as asked.";
  for (const code of ["bad_frequency", "bad_mode", "bad_channel", "bad_squelch"])
    for (const status of [400, 409]) {
      const r = await acted({ POST: refused(status, code, says) }, (a) =>
        a.hear({ mhz: 0, mode: "am", acknowledge: null, label: "0 MHz" }),
      );
      const v = hearView(r.m, 0, "0");
      assert.deepEqual([v.state, v.words], ["refused", says], `${code} ${status}`);
    }
  // another of Wavescribe's own refusals (409) is something busy, as before
  const r = await acted({ POST: refused(409, "terms", "Waits for the terms.") }, (a) =>
    a.hear({ mhz: 94.1, mode: "wfm", acknowledge: null, label: "94.1 MHz" }),
  );
  assert.equal(hearView(r.m, 94.1, "94.1").state, "held");
});

// what the page knows each receiver is busy with (its job): C scans, B is tuned by hand
const BUSY = { c: "scanning", b: "tuned by hand" };
const busy = (rx) => BUSY[rx] ?? null;

test("held by a scan or the hand tuner: before Hear, while it plays, and when the server refuses", () => {
  // the server rides no receiver a scan or the hand tuner has: it answers no_receiver; the page says why
  const nr = (nearest) =>
    run([
      {
        t: "refused",
        refusal: earRefusalOf(
          120.5,
          refused(
            400,
            "no_receiver",
            "No receiver holds 120.5 MHz where it is now: move one there first.",
            { nearest },
          ),
        ),
      },
    ]);
  assert.deepEqual(hearView(nr(null), 120.5, "120.500", { cover: "c", busy }), {
    state: "held",
    words: "Receiver C is scanning just now: Hear it once it's free.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  assert.deepEqual(
    hearView(nr({ id: "a", center_mhz: 120.3 }), 120.5, "120.500", { cover: "c", busy }),
    {
      state: "held",
      words: "Receiver C is scanning just now: Hear it once it's free.",
      hears: null,
      nearest: null,
      kept: null,
      move: null,
    },
  );
  // the receiver offered is the one covering it, busy: no move, it waits
  assert.deepEqual(
    hearView(nr({ id: "c", center_mhz: 120.25 }), 120.5, "120.500", { cover: "c", busy }),
    {
      state: "held",
      words: "Receiver C is scanning just now: Hear it once it's free.",
      hears: null,
      nearest: null,
      kept: null,
      move: null,
    },
  );
  assert.deepEqual(
    hearView(nr({ id: "c", center_mhz: 120.25 }), 120.5, "120.500", { cover: "c" }),
    {
      state: "held",
      words: "Receiver C covers 120.500 MHz but can't take it just now: Hear it again in a moment.",
      hears: null,
      nearest: null,
      kept: null,
      move: null,
    },
  );
  // a receiver that isn't busy: plainly no receiver
  assert.equal(
    hearView(nr(null), 120.5, "120.500", { cover: null, busy }).words,
    "No receiver holds 120.5 MHz where it is now: move one there first.",
  );
  // playing, and a scan or the hand tuner takes its receiver ("replaced")
  const took = run(
    [{ t: "told", ear: earOf({ ear: { ...EAR, receiver: "b", stopped: "replaced" } }) }],
    { ...EAR0, missing: false, sound: true },
  );
  assert.deepEqual(hearView(took, 94.1, "94.1", { busy }), {
    state: "held",
    words: "No receiver on 94.1 now: receiver B is tuned by hand.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  assert.equal(
    hearView(took, 94.1, "94.1").words,
    "No receiver on 94.1 now: a look around, tuning by hand or another program took receiver B.",
  );
  // before Hear: the hint says so, and offers another receiver where one could go
  assert.equal(
    hearHint("c", false, "scanning"),
    "Receiver C is scanning just now: Hear it once it's free.",
  );
  assert.equal(
    hearHint("c", true, "scanning"),
    "Receiver C is scanning just now: Hear it borrows another.",
  );
  // what a receiver is busy with comes from its job: only when it can't be moved and isn't free
  assert.equal(busyWith({ words: "scanning", movable: false, free: false }), "scanning");
  assert.equal(busyWith({ words: "writing Example FM", movable: true, free: false }), null);
  assert.equal(busyWith({ words: "free", movable: true, free: true }), null);
  assert.equal(busyWith(undefined), null);
});

test("a 409 or the code held: the server's own sentence, or what the page knows", () => {
  const held = run([
    {
      t: "refused",
      refusal: earRefusalOf(
        120.5,
        refused(409, "held", "Receiver C is scanning: Hear it once the scan ends"),
      ),
    },
  ]);
  assert.deepEqual(hearView(held, 120.5, "120.500"), {
    state: "held",
    words: "Receiver C is scanning: Hear it once the scan ends.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  assert.equal(
    hearView(held, 120.5, "120.500", { cover: "c", busy }).words,
    "Receiver C is scanning just now: Hear it once it's free.",
  );
  // a 409 without the code reads the same
  const tuner = run([
    {
      t: "refused",
      refusal: earRefusalOf(120.5, refused(409, null, "Receiver C is tuned by hand in Listen.")),
    },
  ]);
  assert.equal(hearView(tuner, 120.5, "120.500").state, "held");
  assert.equal(hearView(tuner, 120.5, "120.500").words, "Receiver C is tuned by hand in Listen.");
});

test("paused: refused, or paused while it plays, it says listening is paused; a pause ends the ear", () => {
  const words = "Listening is paused: nothing plays until you resume.";
  assert.deepEqual(
    hearView(
      run([
        {
          t: "refused",
          refusal: earRefusalOf(
            94.1,
            refused(400, "paused", "Listening is paused: resume it to hear anything."),
          ),
        },
      ]),
      94.1,
      "94.1",
    ),
    { state: "paused", words, hears: null, nearest: null, kept: null, move: null },
  );
  // the server's pause ends the ear and leaves nothing: idle (the panel's hint says paused)
  assert.equal(
    hearView(run([{ t: "told", ear: null }], { ...EAR0, ear: earOf(EAR) }), 94.1, "94.1", {
      paused: true,
    }).state,
    "idle",
  );
  const playing = run([
    { t: "answer", ear: earOf({ ear: EAR }) },
    { t: "sound", on: true },
  ]);
  assert.equal(hearView(playing, 94.1, "94.1", { paused: true }).state, "paused");
  assert.equal(hearView(playing, 94.1, "94.1", { paused: false }).state, "playing");
});

test("any other refusal is the server's sentence; a request that failed outright says why", async () => {
  const r = await acted(
    { POST: refused(400, "range", "120 kHz is below what the receivers tune") },
    (a) => a.hear({ mhz: 0.12, mode: null, acknowledge: false, label: "x" }),
  );
  assert.deepEqual(hearView(r.m, 0.12, "0.120"), {
    state: "refused",
    words: "120 kHz is below what the receivers tune.",
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  const off = await acted({ POST: new TypeError("Failed to fetch") }, (a) =>
    a.hear({ mhz: 94.1, mode: null, acknowledge: false, label: "x" }),
  );
  assert.equal(hearView(off.m, 94.1, "94.1").words, "Failed to fetch.");
});

test("a refusal leaves what plays playing; asking again clears it", () => {
  const playing = run([
    { t: "answer", ear: earOf({ ear: EAR }) },
    { t: "sound", on: true },
  ]);
  const r = run(
    [{ t: "refused", refusal: earRefusalOf(120.5, refused(400, "acknowledge", "x")) }],
    playing,
  );
  assert.equal(hearView(r, 94.1, "94.1").state, "playing");
  assert.equal(hearView(r, 120.5, "120.500").state, "confirm");
  assert.equal(run([{ t: "ask", mhz: 120.5 }], r).refusal, null);
});

test("a GET sent before Hear's answer doesn't wipe the frequency asked for", () => {
  const m = run([
    { t: "ask", mhz: 94.1 },
    { t: "told", ear: null },
  ]);
  assert.equal(m.asking, 94.1);
  assert.equal(hearView(m, 94.1, "94.1").state, "opening");
});

test("the ear is watched while it is asked for, plays, or sounds here", () => {
  assert.equal(earBusy({ ...EAR0, asking: 94.1 }), true);
  assert.equal(earBusy({ ...EAR0, sound: true }), true);
  assert.equal(earBusy({ ...EAR0, ear: earOf(EAR) }), true);
  assert.equal(earBusy({ ...EAR0, ear: earOf({ ...EAR, stopped: "moved" }) }), false);
  assert.equal(sameMhz(94.1, 94.106), true);
  assert.equal(sameMhz(94.1, 94.107), false);
});

// -- when Hear is offered, and what it says first --------------------------------------------------

// as the radio view reads them (words.ts policiesOf): the server's table folded into each kind,
// with the sentence of each confirmation not given yet and the kind's warning
const SAYS = { utility: K.says.utility.listen, private: K.says.private.listen };
const P = policiesOf(K.policies, confirmationsWith());

test("Hear is offered for digital radio, as for any kind; a kind not confirmed yet has the tick, in the server's words, with its warning", () => {
  assert.deepEqual(hearRule("digital", P), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
    note: K.defaults.digital.offers.hear.note,
  });
  assert.deepEqual(hearRule("broadcast", P), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
    note: null,
  });
  assert.deepEqual(hearRule("utility", P), {
    offer: true,
    tick: SAYS.utility,
    warning: K.kind_names.utility.warning,
    fact: null,
    note: null,
  });
  assert.deepEqual(hearRule("private", P), {
    offer: true,
    tick: SAYS.private,
    warning: K.kind_names.private.warning,
    fact: null,
    note: null,
  });
  // off the band plan: as what no band plan lists (private radio)
  assert.deepEqual(hearRule(null, P), {
    offer: true,
    tick: SAYS.private,
    warning: K.kind_names.private.warning,
    fact: null,
    note: null,
  });
  // once confirmed, never again for that kind
  assert.deepEqual(hearRule("utility", policiesOf(K.policies, confirmationsWith(["utility"]))), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
    note: null,
  });
  // no table, or a kind it doesn't carry: offered, never withheld in silence; the server answers
  // when it is pressed (its tick, or its fact)
  assert.deepEqual(hearRule("broadcast", {}), {
    offer: true,
    tick: null,
    warning: null,
    fact: null,
    note: null,
  });
});

test("before it is pressed, Hear says which receiver it rides, or that the person is asked before one moves", () => {
  assert.equal(hearHint("a", true), "Hear it uses A.");
  assert.equal(hearHint(null, true), "Hear it borrows a receiver.");
  assert.equal(hearHint(null, false), null);
  assert.equal(earLabel("Example FM", "94.1"), "Example FM · 94.1 MHz");
  assert.equal(earLabel(null, "120.500"), "120.500 MHz");
});

test("nothing the ear says reads as a promise, as encrypted, or as recording", () => {
  const all = [];
  const add = (m, f = 94.1, o = {}) => {
    const v = hearView(m, f, "94.1", o);
    all.push(v.words ?? "", v.kept ?? "");
  };
  add(run([{ t: "ask", mhz: 94.1 }]));
  add(
    run([
      { t: "answer", ear: earOf(EAR) },
      { t: "sound", on: true },
    ]),
  );
  for (const s of ["moved", "unplugged", "replaced"])
    for (const o of [{}, { busy }])
      add(run([{ t: "told", ear: earOf({ ...EAR, receiver: "c", stopped: s }) }]), 94.1, o);
  for (const [st, c] of [
    [400, "acknowledge"],
    [400, "no_receiver"],
    [400, "paused"],
    [409, "held"],
  ])
    for (const o of [{}, { cover: "c", busy }])
      add(run([{ t: "refused", refusal: earRefusalOf(94.1, refused(st, c, "x")) }]), 94.1, o);
  all.push(
    hearHint("a", true),
    hearHint(null, true),
    hearHint("c", true, "scanning"),
    hearHint("c", false, "scanning"),
  );
  for (const s of all) assert.doesNotMatch(s, /encrypt|safe|secure|guarantee|always|record/i, s);
});

test("an ear the server stopped while it sounds here stops the sound too, and keeps its reason", async () => {
  let state = EAR;
  const r = await acted({ POST: { ear: EAR }, GET: () => ({ ear: state }) }, async (a) => {
    await a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
    await a.ask();
    state = { ...EAR, stopped: "unplugged" };
    await a.ask();
    await a.ask(); // once is enough
  });
  assert.deepEqual(sounded(r.played), [["start", "94.1 MHz"], ["stop"]]);
  assert.equal(r.m.ear.stopped, "unplugged");
  assert.ok(!r.asked.some(([meth]) => meth === "DELETE"));
});

test("the status event's ear is taken as told: one stopped while it sounds here stops the sound", async () => {
  const r = await acted({ POST: { ear: EAR } }, async (a) => {
    await a.hear({ mhz: 94.1, mode: "wfm", acknowledge: false, label: "94.1 MHz" });
    a.told(earOf({ ...EAR, signal_db: -38 }));
    a.told(earOf({ ...EAR, stopped: "moved" }));
  });
  assert.deepEqual(sounded(r.played), [["start", "94.1 MHz"], ["stop"]]);
  assert.equal(r.m.ear.stopped, "moved");
  assert.deepEqual(
    r.asked.map(([meth]) => meth),
    ["POST"],
  ); // nothing asked: the event said it
});

test("a kept station heard says it is kept, under its name", () => {
  const m = run([
    { t: "answer", ear: earOf({ ...EAR, kept: "example-fm", retention: "kept as Example FM" }) },
    { t: "sound", on: true },
  ]);
  assert.equal(hearView(m, 94.1, "94.1").kept, "· kept as Example FM");
});

test("Selected asks for the kind the server names, not the rule's, once it differs", async () => {
  const { page } = await import("./render.mjs");
  const { hearHere } = await page("radio/Hear.tsx");
  const at = (refusal, ticked = null) =>
    hearHere({
      ear: { m: { ...EAR0, missing: false, refusal }, paused: false },
      mhz: 446.1,
      f: "446.1",
      mode: "nfm",
      name: null,
      cover: null,
      cls: "utility",
      policies: P,
      receivers: [],
      jobs: {},
      ticked,
    });
  // nothing asked yet: the rule's own sentence, for its kind
  const ruled = at(null);
  assert.ok(ruled.tick);
  assert.equal(ruled.hp.tickKind, "utility");
  // the server asked for the same kind: still the rule's
  const same = { mhz: 446.1, status: 409, code: "acknowledge", message: "x", nearest: null };
  assert.equal(at({ ...same, kind: "utility", says: "Theirs." }).hp.tickKind, "utility");
  // for another kind: its sentence and its kind, so a tick confirms what the server asks
  const other = at({ ...same, kind: "private", says: "Mine." });
  assert.deepEqual([other.tick, other.hp.tickKind], ["Mine.", "private"]);
  // a tick given to the rule's sentence holds for it, never for the new one: nothing pre-ticked
  assert.equal(at(null, ruled.tick).hp.tick, true);
  assert.equal(at({ ...same, kind: "private", says: "Mine." }, ruled.tick).hp.tick, false);
  assert.equal(other.warning, P.private?.warning ?? null);
});
