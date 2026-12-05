// What Radio asks the server for its stations, what is kept, a receiver set aside, moved or put
// back, and its spectrum: each through /api/v1, read into the shapes the screen keeps; and a
// person's tick confirming the kind of radio the server asks for, once, and only the kind it was
// given for.
import assert from "node:assert/strict";
import { test } from "node:test";

/** Answers each request from `answers` ("METHOD path" → body or a refusal), and keeps them. */
function server(t, answers) {
  const sent = [];
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  globalThis.fetch = async (url, init) => {
    const key = `${init.method} ${url}`;
    sent.push([key, init.body ? JSON.parse(init.body) : null]);
    const a = typeof answers[key] === "function" ? answers[key]() : answers[key];
    if (a === undefined) return new Response('{"code":"no_route"}', { status: 404 });
    return new Response(JSON.stringify(a.refused ?? a), { status: a.refused ? 409 : 200 });
  };
  return sent;
}

test("Radio's stations, what is kept and a receiver's moves ask /api/v1", async (t) => {
  const sent = server(t, {
    "GET /api/v1/stations": {
      stations: [
        {
          id: "w",
          name: "Two metres",
          kind: "sdr",
          running: false,
          device: "a",
          watch: [144, 146],
        },
        { id: "n", name: "News", kind: "stream", running: true },
        { id: "b", name: "Band", kind: "sdr", running: true, watch: "2m", privacy: "amateur" },
      ],
      defaults: { language: null, translate_to: [], translate_state: "unset" },
    },
    "GET /api/v1/health": {
      state: "listening",
      store: {
        retention: { recording: true, audio_days: 2, text_days: "keep", audio_max_gb: 5 },
      },
    },
    "POST /api/v1/receivers/a/set-aside": { ok: true, stopped: [] },
    "POST /api/v1/receivers/a/move": { ok: true, receiver: "a", center_mhz: 145 },
    "POST /api/v1/receivers/a/undo": { ok: true, receiver: "a", center_mhz: 100 },
  });
  const data = await import("../src/radio/data.ts");
  const kept = await data.keptStations();
  // radio stations only, each with the fields every one is read with
  assert.deepEqual(
    kept.map((s) => [s.id, s.device, s.privacy, s.available, s.reason, s.out_of_reach, s.watch]),
    [
      ["w", "a", "", true, null, null, [144, 146]],
      ["b", null, "amateur", true, null, null, "2m"],
    ],
  );
  assert.deepEqual(await data.retention(), {
    recording: true,
    audio_days: 2,
    audio_max_gb: 5,
    text_days: "keep",
    audio_off: null,
  });
  await data.setAside("a", true);
  await data.moveReceiver("a", 145);
  await data.undoMove("a");
  assert.deepEqual(
    sent.map(([k]) => k),
    [
      "GET /api/v1/stations",
      "GET /api/v1/health",
      "POST /api/v1/receivers/a/set-aside",
      "POST /api/v1/receivers/a/move",
      "POST /api/v1/receivers/a/undo",
    ],
  );
  assert.deepEqual(sent[2][1], { on: true });
  assert.deepEqual(sent[3][1], { center_mhz: 145, force: false });
});

test("what is kept, read from the health answer: none where it says none", async () => {
  const { retentionOf } = await import("../src/lib/retention.ts");
  assert.equal(retentionOf({ store: { retention: {} } }), null, "a run with no store");
  assert.equal(retentionOf({}), null);
  assert.equal(retentionOf(null), null);
  assert.deepEqual(
    retentionOf({
      store: {
        retention: { recording: false, audio_days: "never", text_days: 30, audio_off: "x" },
      },
    }),
    { recording: false, audio_days: "never", audio_max_gb: null, text_days: 30, audio_off: "x" },
  );
});

test("a spectrum line, read: none where it leaves out where the receiver is", async () => {
  const { spectrumOf } = await import("../src/radio/waterfall.ts");
  assert.equal(spectrumOf(null), null);
  assert.equal(spectrumOf({ t: 5, db: [1, 2] }), null, "no centre: nothing to draw it at");
  const s = spectrumOf({ t: 5, center_hz: 1e8, sample_rate: 2.4e6, db: [-40, null] });
  assert.deepEqual([s.t, s.center_hz, s.sample_rate, s.db[0]], [5, 1e8, 2.4e6, -40]);
  assert.ok(Number.isNaN(s.db[1]), "a level with no value is drawn dark");
});

test("a tick confirms the kind the server asks for, once, and no other", async (t) => {
  const sent = server(t, { "POST /api/v1/radio/confirmations/private/listen": { ok: true } });
  const { confirmingOnce } = await import("../src/lib/confirmations.ts");
  const asks = (kind) => ({ code: "acknowledge", status: 409, data: { kind, privacy: kind } });
  // refused for the ticked kind: confirmed by its own call, and sent again
  let tries = 0;
  const made = await confirmingOnce("private", async () => {
    if (tries++ === 0) throw asks("private");
    return "made";
  });
  assert.equal(made, "made");
  assert.deepEqual(
    sent.map(([k]) => k),
    ["POST /api/v1/radio/confirmations/private/listen"],
  );
  // a refusal that names the kind by its privacy alone, as adding a station's does
  tries = 0;
  sent.length = 0;
  const alone = { code: "acknowledge", status: 409, data: { privacy: "private" } };
  await confirmingOnce("private", async () => {
    if (tries++ === 0) throw alone;
  });
  assert.deepEqual(
    sent.map(([k]) => k),
    ["POST /api/v1/radio/confirmations/private/listen"],
  );
  // another kind than the one ticked, no tick, or asked again: the refusal itself, nothing confirmed
  sent.length = 0;
  for (const [ticked, kind] of [
    ["private", "utility"],
    [null, "private"],
  ]) {
    await assert.rejects(
      confirmingOnce(ticked, async () => {
        throw asks(kind);
      }),
      (e) => e.data.kind === kind,
    );
  }
  assert.deepEqual(sent, []);
  await assert.rejects(
    confirmingOnce("private", async () => {
      throw asks("private");
    }),
  );
  assert.equal(sent.length, 1, "confirmed once, not again");
});

test("a watch whose kind asks first: the kind ticked is confirmed, then it is added", async (t) => {
  let tries = 0;
  const sent = server(t, {
    // as the server refuses adding a watch: its kind (and privacy), the act and the call
    "POST /api/v1/stations": () =>
      tries++ === 0
        ? {
            refused: {
              error: "Confirm first.",
              code: "acknowledge",
              privacy: "private",
              kind: "private",
              act: "listen",
              confirm: "POST /api/v1/radio/confirmations/private/listen (an admin token)",
            },
          }
        : { id: "w", name: "Walkie-talkies" },
    "POST /api/v1/radio/confirmations/private/listen": { ok: true },
  });
  const { addWatch } = await import("../src/radio/addWatch.ts");
  const want = { dev: "b", spec: "pmr446" };
  assert.equal((await addWatch("Walkie-talkies", want, false, "private")).id, "w");
  assert.deepEqual(
    sent.map(([k]) => k),
    [
      "POST /api/v1/stations",
      "POST /api/v1/radio/confirmations/private/listen",
      "POST /api/v1/stations",
    ],
  );
  assert.deepEqual(sent[0][1], {
    name: "Walkie-talkies",
    device: "b",
    watch: "pmr446",
    language: "auto",
    start: true,
    retune: false,
  });
  // not ticked, or ticked for another kind: the refusal itself, nothing confirmed
  for (const ticked of [null, "utility"]) {
    tries = 0;
    sent.length = 0;
    await assert.rejects(
      addWatch("Walkie-talkies", want, false, ticked),
      (e) => e.code === "acknowledge",
    );
    assert.deepEqual(
      sent.map(([k]) => k),
      ["POST /api/v1/stations"],
    );
  }
});

test("a watch's tick: the band's own kind ticked outside, any other in the panel", async () => {
  const { watchTick } = await import("../src/radio/addWatch.ts");
  // [asked, band's kind, tick outside, tick in the panel] → [outside, ticked, kind confirmed]
  for (const [ackFor, acked, ack, want] of [
    ["private", true, false, [true, true, "private"]],
    ["private", false, true, [true, false, null]],
    ["utility", true, true, [false, true, "utility"]],
    ["utility", true, false, [false, false, null]],
    ["private", undefined, true, [false, true, "private"]],
    [null, true, true, [false, true, null]],
  ]) {
    const t = watchTick(ackFor, "private", acked, ack);
    assert.deepEqual([t.outside, t.ticked, t.kind], want, JSON.stringify([ackFor, acked, ack]));
  }
});

test("Radio's view, marks, notes, events, achievements and waterfall ask /api/v1", async (t) => {
  const sent = server(t, {
    "GET /api/v1/radio": {
      region: "cept",
      bands: [],
      receivers: [],
      heard: [{ freq_hz: 100_100_000, last_seen: 5 }],
    },
    "GET /api/v1/radio?dongles=true": { region: "cept", bands: [], receivers: [], heard: [] },
    "GET /api/v1/radio/marks?lo=24&hi=1766": { marks: [] },
    "POST /api/v1/radio/marks/7/ignore": { ignored: true },
    "DELETE /api/v1/radio/marks/7/ignore": { ignored: false },
    "DELETE /api/v1/radio/marks/7": { dismissed: 7 },
    "GET /api/v1/radio/notes": { notes: [{ freq_hz: 92400000, name: "Valley", tags: [] }] },
    "POST /api/v1/radio/notes/92400000": { freq_hz: 92400000, name: "Valley" },
    "GET /api/v1/radio/events?hours=24": { since: 1, until: 2, bucket_s: 0, bands: [] },
    "GET /api/v1/radio/achievements": {
      achievements: [{ id: "first", title: "First", takes: "a find", reached_at: null }],
    },
    "GET /api/v1/receivers/a/waterfall": { rows: [] },
  });
  const data = await import("../src/radio/data.ts");
  const view = await data.radioView();
  assert.equal(view.region, "cept");
  // what was heard, read: no band, mode or ladder where the server gives none
  assert.deepEqual(
    [view.heard[0].freq_hz, view.heard[0].band, view.heard[0].mode, view.heard[0].ladder],
    [100_100_000, null, null, null],
  );
  await data.radioView(true);
  assert.equal((await data.marksSource(24, 1766)).available, true);
  assert.equal(await data.ignoreMark(7, true), true);
  assert.equal(await data.ignoreMark(7, false), false);
  await data.dismissMark(7);
  assert.deepEqual(await data.radioNotes(), [{ freq_hz: 92400000, name: "Valley", tags: [] }]);
  await data.saveNote(92400000, { name: "Valley", note: "", tags: [] });
  assert.equal((await data.radioEvents(24)).bucket_s, 0);
  assert.deepEqual(
    (await data.achievementsNow()).map((a) => a.id),
    ["first"],
  );
  // the waterfall asks while the page is in sight: a document that is
  const docWas = globalThis.document;
  globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
  t.after(() => {
    globalThis.document = docWas;
  });
  const fall = data.waterfallSource(
    "a",
    () => {},
    () => {},
    60_000,
    60_000,
  );
  await new Promise((r) => setTimeout(r, 20));
  fall.stop();
  assert.deepEqual(
    sent.map(([k]) => k),
    [
      "GET /api/v1/radio",
      "GET /api/v1/radio?dongles=true",
      "GET /api/v1/radio/marks?lo=24&hi=1766",
      "POST /api/v1/radio/marks/7/ignore",
      "DELETE /api/v1/radio/marks/7/ignore",
      "DELETE /api/v1/radio/marks/7",
      "GET /api/v1/radio/notes",
      "POST /api/v1/radio/notes/92400000",
      "GET /api/v1/radio/events?hours=24",
      "GET /api/v1/radio/achievements",
      "GET /api/v1/receivers/a/waterfall",
    ],
  );
  assert.deepEqual(sent[7][1], { name: "Valley", note: "", tags: [] });
});

test("Radio's look around, its scans and the plan ask /api/v1; a tick is its own call", async (t) => {
  const sent = server(t, {
    "GET /api/v1/radio/look": { look: null },
    "POST /api/v1/radio/look": { look: null },
    "DELETE /api/v1/radio/look": { look: null },
    "DELETE /api/v1/radio/scan": { scan: null },
    "POST /api/v1/radio/scan": { scan: null },
    "GET /api/v1/radio/plan": {},
    "GET /api/v1/radio/plan?finds=a1%2Ca3": {},
    "GET /api/v1/radio/plan?finds=none": {},
    "POST /api/v1/radio/confirmations/private/listen": { ok: true },
    // no refused rows: this stub's refused (above) is a refusal
    "POST /api/v1/radio/plan": { started: [], waiting: [], moved: [], words: "Added." },
  });
  const data = await import("../src/radio/data.ts");
  await data.lookNow();
  await data.startLook(["fm"], ["b"]);
  await data.stopLook();
  await data.stopLookAlone();
  await data.learnOwnSignals("b", true);
  await data.planNow();
  await data.planNow(["a1", "a3"]);
  await data.planNow([]);
  await data.followPlan({ finds: ["a1"], acknowledge: ["private"], plan: "p1" });
  assert.deepEqual(
    sent.map(([k]) => k),
    [
      "GET /api/v1/radio/look",
      "POST /api/v1/radio/look",
      "DELETE /api/v1/radio/look",
      "DELETE /api/v1/radio/scan",
      "POST /api/v1/radio/scan",
      "GET /api/v1/radio/plan",
      "GET /api/v1/radio/plan?finds=a1%2Ca3",
      "GET /api/v1/radio/plan?finds=none",
      "POST /api/v1/radio/confirmations/private/listen",
      "POST /api/v1/radio/plan",
    ],
  );
  assert.deepEqual(sent[1][1], { groups: ["fm"], rds: true, walk: true, receivers: ["b"] });
  assert.deepEqual(sent[4][1], { device: "b", band: "all", learn_spurs: true, pause: true });
  // the kind ticked is confirmed by its own call; the plan's body never carries it
  assert.deepEqual(sent[9][1], { finds: ["a1"], plan: "p1" });
});

test("a look with no group chosen sends none, so it looks where chosen", async (t) => {
  const sent = server(t, { "POST /api/v1/radio/look": { look: null } });
  const data = await import("../src/radio/data.ts");
  await data.lookAlone("b", []);
  assert.deepEqual(sent[0][1], { rds: true, walk: true, receivers: ["b"] });
});

test("following the plan with no kind ticked confirms nothing", async (t) => {
  const sent = server(t, {
    "POST /api/v1/radio/plan": { started: [], waiting: [], moved: [], words: "Added." },
  });
  const data = await import("../src/radio/data.ts");
  await data.followPlan({ finds: ["a1", "a2"], acknowledge: [], plan: "p1" });
  assert.deepEqual(sent, [["POST /api/v1/radio/plan", { finds: ["a1", "a2"], plan: "p1" }]]);
});

test("a moment's listening is asked, read, and refused in the server's words", async (t) => {
  const heard = {
    mhz: 6.1,
    receiver: "a",
    state: "heard",
    words: "Speech; it sounds like French.",
    speech: true,
    music: false,
    sounds_like: "fr",
    telling: false,
    offer: { language: "fr", words: "Sounds like French. Add it as a station in French?" },
  };
  let tries = 0;
  const sent = server(t, {
    "POST /api/v1/radio/moment": () =>
      tries++ === 0
        ? {
            refused: {
              error: "Listening to it asks you first.",
              code: "acknowledge",
              kind: "utility",
              privacy: "utility",
              says: "I may listen to business radio where I am.",
            },
          }
        : { moment: { ...heard, state: "waiting", words: "Soon." } },
    "POST /api/v1/radio/confirmations/utility/listen": { ok: true },
    "GET /api/v1/radio/moment?mhz=6.1": { moment: heard },
  });
  const { askMoment, readMoment } = await import("../src/radio/momentAsk.ts");
  // not ticked: the refusal, with the sentence to tick; nothing confirmed
  const first = await askMoment(6.1, null);
  assert.equal(first.refused.code, "acknowledge");
  assert.equal(first.refused.says, "I may listen to business radio where I am.");
  // ticked: its kind confirmed by its own call, then asked again
  tries = 0;
  const second = await askMoment(6.1, "utility");
  assert.equal(second.moment.state, "waiting");
  assert.deepEqual(
    sent.map(([k]) => k),
    [
      "POST /api/v1/radio/moment",
      "POST /api/v1/radio/moment",
      "POST /api/v1/radio/confirmations/utility/listen",
      "POST /api/v1/radio/moment",
    ],
  );
  assert.deepEqual(sent[0][1], { mhz: 6.1 }, "the body is the frequency only");
  const read = await readMoment(6.1);
  assert.deepEqual([read.state, read.offer.language], ["heard", "fr"]);
});

test("a moment whose kind was taken back ends at once, in the server's words", async (t) => {
  const words =
    "Not listened to: listening to business radio was taken back. Confirm it to ask again.";
  const ended = {
    mhz: 6.1,
    receiver: "a",
    state: "taken_back",
    words,
    speech: null,
    music: null,
    sounds_like: null,
    telling: false,
    offer: null,
  };
  server(t, { "GET /api/v1/radio/moment?mhz=6.1": { moment: ended } });
  const { NONE, afterRead, follows, readMoment } = await import("../src/radio/momentAsk.ts");
  const read = await readMoment(6.1);
  assert.equal(read?.state, "taken_back");
  const s = afterRead({ ...NONE, since: 0 }, read, 1);
  assert.equal(follows(s), false, "not asked about again");
  assert.equal(s.answer?.words, words);
});

test("a moment waiting for the terms says nothing there; the one panel asks", async (t) => {
  server(t, {
    "POST /api/v1/radio/moment": { refused: { error: "Accept the terms.", code: "terms" } },
  });
  const { askMoment } = await import("../src/radio/momentAsk.ts");
  assert.deepEqual(await askMoment(6.1, null), { terms: true });
});
