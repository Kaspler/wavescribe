// Where models run (lib/jobs.ts, manage/WhereModels.tsx): the one line, the header's mark and its
// true state, the line under an answer made elsewhere, what a test found, the write-only key, the
// kinds that may go online asking their own confirmation, and the journey's another-way line.
import assert from "node:assert/strict";
import { test } from "node:test";
import { elements, hasClass, inside, page, render, text } from "./render.mjs";
import {
  RUN_HASH,
  alertPlace,
  answeredBy,
  hostOf,
  isPlain,
  keyWhere,
  leftOutLine,
  lineOf,
  markOf,
  placeOf,
  testWords,
} from "../src/lib/jobs.ts";
import { anotherWay } from "../src/journey/words.ts";

const base = {
  job: "assistant",
  source: "built_in",
  where: "built_in",
  online: false,
  leaves: false,
  state: "built_in",
  built_in_available: true,
};

test("the four places come from the source and mine", () => {
  assert.equal(placeOf({ source: "built_in" }), "built_in");
  assert.equal(placeOf({ source: "program", mine: false }), "program");
  assert.equal(placeOf({ source: "program", mine: true }), "mine");
  assert.equal(placeOf({ source: "online" }), "online");
  assert.equal(placeOf(null), "built_in");
});

test("a host is read from the address, never anything after it", () => {
  assert.equal(hostOf("https://api.example.net/v1?key=abc"), "api.example.net");
  assert.equal(
    hostOf("http://user:pw@host:8080/v1"),
    "host",
    "never the user or password before it",
  );
  assert.equal(hostOf("http://[::1]:11434/v1"), "::1");
  assert.equal(hostOf(""), "");
  assert.equal(isPlain("http://192.168.1.20:1234/v1"), true);
  assert.equal(
    isPlain("http://127.0.0.1:11434/v1"),
    false,
    "this Mac's own address is not the network",
  );
  assert.equal(isPlain("https://192.168.1.20/v1"), false);
});

test("the one line says where it runs and how it fares", () => {
  assert.deepEqual(lineOf(base, "Qwen3.5 9B").head, "Runs on this Mac");
  assert.match(lineOf(base, "Qwen3.5 9B").rest, /built-in model, Qwen3\.5 9B/);
  assert.equal(lineOf(base, null).head, "Nothing answers yet.");
  const online = {
    ...base,
    source: "online",
    where: "online",
    online: true,
    leaves: true,
    state: "ready",
    address: "https://api.example.net/v1",
    model: "m-1",
  };
  assert.equal(lineOf(online, null).head, "Runs online");
  assert.match(lineOf(online, null).rest, /api\.example\.net: m-1/);
  assert.equal(lineOf(online, null).untested, true, "Not tested by Wavescribe");
  const mine = {
    ...online,
    source: "program",
    where: "program",
    online: false,
    mine: true,
    address: "https://192.168.1.20:1234/v1",
    program_name: "LM Studio",
  };
  assert.equal(lineOf(mine, null).head, "Runs on another computer of yours");
  assert.equal(lineOf(mine, null).icon, "network");
  const failing = { ...online, state: "on_built_in", why: "it answered 503", since: 1700000000 };
  assert.equal(lineOf(failing, null).head, "On this Mac for now.");
  assert.equal(lineOf(failing, null).trouble, true);
  assert.match(
    lineOf(failing, null).rest,
    /^ At \d\d:\d\d, it answered 503\. For a minute the built-in model answers and nothing is sent/,
  );
  assert.equal(
    lineOf({ ...online, state: "not_running", built_in_available: false }, null).head,
    "Not answering.",
  );
  assert.match(
    lineOf({ ...online, state: "not_running", built_in_available: false }, null).rest,
    /jobs fail and say so/,
  );
  const remote = {
    ...base,
    source: "program",
    where: "program",
    online: true,
    leaves: true,
    remote: true,
    remote_why: "couldn't confirm this model runs on this Mac",
    program_name: "Ollama",
    model: "x:cloud",
    state: "ready",
  };
  assert.equal(lineOf(remote, null).head, "Counts as online.");
  assert.match(
    lineOf(remote, null).rest,
    /couldn't confirm this model runs on this Mac/,
    "the server's own reason",
  );
});

test("the header's mark shows only when something leaves, and says the true state in a word", () => {
  assert.equal(markOf(null), null);
  assert.equal(
    markOf({ where: "built_in", online: false, leaves: false, state: "built_in" }),
    null,
  );
  assert.equal(
    markOf({ where: "program", online: false, leaves: false, state: "ready" }),
    null,
    "a program on this Mac sends nothing off it",
  );
  assert.equal(
    markOf({ where: "online", online: true, leaves: true, state: "ready" }).label,
    "Online",
  );
  assert.equal(
    markOf({ where: "program", online: false, leaves: true, state: "ready" }).label,
    "Another computer",
  );
  const paused = markOf({ where: "online", online: true, leaves: true, state: "on_built_in" });
  assert.equal(paused.label, "Online · paused");
  assert.equal(paused.trouble, true);
  assert.match(paused.aria, /paused: the built-in model answers for now/);
  assert.equal(
    markOf({ where: "online", online: true, leaves: true, state: "not_running" }).label,
    "Online · not answering",
  );
  assert.equal(
    markOf({ where: "program", online: false, leaves: false, state: "not_running" }),
    null,
    "only while something leaves",
  );
  assert.equal(
    markOf({ where: "program", online: true, leaves: true, state: "ready" }).label,
    "Online",
    "a program's model run elsewhere counts as online",
  );
});

test("an answer says where its model ran in the server's words, kept as it was then; nothing for the built-in model as set or an older answer", () => {
  const on = { where: "online", online: true, leaves: true, state: "ready" };
  assert.equal(
    answeredBy({ model: "q" }),
    null,
    "an older answer carries nothing and says nothing",
  );
  assert.equal(
    answeredBy({ place: "built_in", place_words: "on this Mac", model: "q" }, null),
    null,
  );
  assert.equal(
    answeredBy(
      { place: "built_in", place_words: "on this Mac", model: "q" },
      { where: "built_in", online: false, leaves: false, state: "built_in" },
    ),
    null,
  );
  assert.deepEqual(answeredBy({ place: "online", place_words: "online", model: "m-1" }), {
    icon: "globe",
    text: "Answered online by",
    model: "m-1",
  });
  assert.deepEqual(
    answeredBy(
      { place: "own_computer", place_words: "on another computer of yours", model: "m" },
      on,
    ),
    { icon: "network", text: "Answered on another computer of yours by", model: "m" },
    "the answer's own place, not today's setting",
  );
  assert.equal(
    answeredBy({ place: "this_mac", place_words: "in a model program on this Mac", model: "m" })
      .text,
    "Answered in a model program on this Mac by",
  );
  assert.equal(
    answeredBy(
      { place: "built_in", place_words: "on this Mac", model: "q" },
      { ...on, state: "on_built_in" },
    ).text,
    "Answered on this Mac, as the online model didn't answer, by",
  );
  assert.equal(
    alertPlace({ kind: "llm", place: "online", place_words: "online" }),
    "Found by the assistant online.",
  );
  assert.equal(
    alertPlace({
      kind: "keyword",
      place: "own_computer",
      place_words: "on another computer of yours",
    }),
    "Checked by the assistant on another computer of yours.",
  );
  assert.equal(alertPlace({ kind: "llm", place: "built_in", place_words: "on this Mac" }), null);
  assert.equal(alertPlace({ kind: "keyword" }), null, "a keyword-only or older alert says nothing");
  assert.equal(leftOutLine([]), null);
  assert.equal(
    leftOutLine(["Harbour VHF"]),
    "Didn't read Harbour VHF: its kind of radio doesn't go online.",
  );
  assert.equal(
    leftOutLine(["A", "B", "C"]),
    "Didn't read A, B and C: their kinds of radio don't go online.",
  );
});

test("what a test found, in a sentence; terms first", () => {
  assert.match(
    testWords({ ok: true, where: "online", model: "m", models: 3, ms: 840 }),
    /^It answered in 0\.8 s, and lists m among its 3 models\.$/,
  );
  assert.match(
    testWords({ ok: true, where: "online", model: "m", models: 3, model_listed: false }),
    /doesn't list m/,
  );
  assert.match(
    testWords({ ok: false, where: "online", code: "terms", error: "x" }),
    /until you accept the terms of use/,
  );
  assert.equal(
    testWords({ ok: false, where: "online", error: "it answered 401" }),
    "No answer: it answered 401.",
  );
  assert.equal(keyWhere({ where: "keychain", ends: "4f2a" }), "in the Keychain");
});

const online = {
  ...base,
  source: "online",
  where: "online",
  online: true,
  leaves: true,
  state: "ready",
  address: "https://api.example.net/v1",
  model: "m-1",
};
const setting = (s) => ({ s, v: { jobs: [s], classes: {} }, confs: null, builtIn: "Q" });

/** The page's shared state (lib/live's S, lib/view's V), its fields as they were put back after the
 * test, so that no test leans on another's or on their order. */
async function shared(t) {
  const { S } = await import("../src/lib/live.ts");
  const { V } = await import("../src/lib/view.ts");
  const was = {
    status: S.status,
    kindNames: S.kindNames,
    byId: S.byId,
    alerts: [...S.alerts],
    alert: V.alert,
  };
  S.byId = { ...was.byId };
  t.after(() => {
    S.status = was.status;
    S.kindNames = was.kindNames;
    S.byId = was.byId;
    S.alerts.clear();
    for (const [id, a] of was.alerts) S.alerts.set(id, a);
    V.alert = was.alert;
  });
  return { S, V };
}

test("the key is written, never read back: only where it is kept and its last four characters", async () => {
  const { Change } = await page("manage/WhereModels.tsx");
  const draw = (s) => render(Change, { ...setting(s), reload: async () => {}, close() {} });
  const keys = (html) => elements(html, "input").filter((i) => i.type === "password");
  assert.deepEqual(
    keys(draw(online)).map((k) => k.value),
    [""],
    "typed only, starting empty",
  );
  const kept = draw({ ...online, key: { where: "keychain", ends: "4f2a" } });
  assert.deepEqual(keys(kept), [], "a key kept is never put back in a field");
  assert.deepEqual(inside(kept, "span", "mono").map(text), ["4f2a"], "only its last four");
});

test("the online place carries its own line on terms and costs, there before it is chosen", async () => {
  const { Change } = await page("manage/WhereModels.tsx");
  // Each place drawn as a choice: its radio's value, and its description, picked by class.
  const places = (s) =>
    Object.fromEntries(
      inside(
        render(Change, { ...setting(s), reload: async () => {}, close() {} }),
        "label",
        "jb-place",
      ).map((choice) => [
        elements(choice, "input")[0].value,
        inside(choice, "span", "jb-place-d").map(text),
      ]),
    );
  const set = places(online);
  assert.equal(set.online.length, 1, "the online place's description is drawn");
  assert.ok(set.online[0].trim(), "and says something");
  assert.deepEqual(
    places(base).online,
    set.online,
    "the same while the built-in model is set: read before choosing online",
  );
  for (const [place, said] of Object.entries(set)) {
    if (place !== "online") assert.ok(!said.includes(set.online[0]), `not ${place}'s`);
  }
});

test("a service Wavescribe hasn't tried is marked so beside where it runs; the built-in model isn't", async () => {
  const { AssistantRow } = await page("manage/WhereModels.tsx");
  const tags = (s) =>
    inside(render(AssistantRow, { ...setting(s), reload: async () => {} }), "p", "jb-line")
      .flatMap((line) => elements(line, "span"))
      .filter((e) => hasClass(e, "tag"));
  assert.equal(tags(online).length, 1);
  assert.equal(tags(base).length, 0);
});

test("a kind goes online only by its own switch and confirmation, in the server's words", async (t) => {
  const { KindsOnline } = await page("manage/WhereModels.tsx");
  const { S } = await shared(t);
  S.kindNames = { utility: { label: "Utility, as the server names it" } };
  const confs = {
    kinds: {
      utility: { name: "u", acts: { send_out: null }, says: { send_out: "S-u, the server's." } },
      amateur: { name: "a", acts: { send_out: { at: 1764417600, by: "page" } }, says: {} },
    },
    waiting: [],
  };
  const classes = {
    broadcast: { switchable: false, online: true },
    utility: { switchable: true, online: false, waits: true, warning: "W-u, the server's." },
    amateur: { switchable: true, online: true, note: "N-a, the server's." },
  };
  const draw = (rows) =>
    render(KindsOnline, { classes: rows, warning: "W, all kinds.", confs, reload: async () => {} });
  const html = draw(classes);
  assert.deepEqual(
    inside(html, "span", "jb-kind-n").map(text),
    ["Broadcast", "Utility, as the server names it", "A"],
    "the server's table's names, the confirmations' as a fallback; none made up",
  );
  const fixed = inside(html, "li", "jb-kind").find(
    (row) => text(inside(row, "span", "jb-kind-n")[0]) === "Broadcast",
  );
  assert.deepEqual(elements(fixed, "input"), [], "a kind the server fixes has no switch or tick");
  assert.deepEqual(elements(fixed, "p"), [], "nor a sentence of the page's own");
  assert.deepEqual(
    inside(html, "p", "jb-kinds-warn").map(text),
    ["W-u, the server's."],
    "a kind's own warning beside its switch, and then no line for all kinds",
  );
  const { utility, ...others } = classes;
  assert.deepEqual(
    inside(
      draw({ ...others, utility: { ...utility, warning: undefined } }),
      "p",
      "jb-kinds-warn",
    ).map(text),
    ["W, all kinds."],
    "the line for all kinds, said once, where no kind brings its own",
  );
  assert.deepEqual(inside(html, "p", "jb-kind-note").map(text), ["N-a, the server's."]);
  // switched on but taken back since: it waits, with the tick to give it again, unticked
  assert.deepEqual(inside(html, "label", "check").map(text), ["S-u, the server's."]);
  const tick = inside(html, "label", "check")[0];
  assert.equal("checked" in elements(tick, "input")[0], false);
  assert.equal(
    elements(html, "li").filter((li) => hasClass(li, "cf-given")).length,
    1,
    "the confirmation given, with Take back, where it was given",
  );
});

test("the header shows the mark before the lamp, in the mark's word, only while something leaves", async (t) => {
  const { S } = await shared(t);
  const { Header } = await page("reading/Header.tsx");
  const leaving = { where: "online", online: true, leaves: true, state: "on_built_in" };
  S.status = { jobs: { assistant: leaving } };
  const html = render(Header, { here: "read" });
  const spans = elements(html, "span");
  const at = (name) => spans.findIndex((e) => hasClass(e, name));
  assert.ok(at("job-mark") >= 0 && at("job-mark") < at("conn"), "the mark, then the lamp");
  assert.deepEqual(inside(html, "span", "job-mark-t").map(text), [markOf(leaving).label]);
  S.status = { jobs: { assistant: { ...base } } };
  assert.equal(
    elements(render(Header, { here: "read" }), "span").some((e) => hasClass(e, "job-mark")),
    false,
  );
  assert.equal(RUN_HASH, "#/settings/languages/run");
});

test("while a station on a microphone listens, the header says so on every page, before the lamp", async (t) => {
  const { S } = await shared(t);
  const { Header } = await page("reading/Header.tsx");
  const { MICROPHONE_ON } = await import("../src/lib/inputs.ts");
  const said = (here) => inside(render(Header, { here }), "span", "mic-on-t").map(text);
  S.status = { microphone_on: true };
  for (const here of ["read", "radio", "internet", "settings"])
    assert.deepEqual(said(here), [MICROPHONE_ON], here);
  const spans = elements(render(Header, { here: "radio" }), "span");
  const at = (name) => spans.findIndex((e) => hasClass(e, name));
  assert.ok(at("mic-on") >= 0 && at("mic-on") < at("conn"), "it, then the lamp");
  S.status = { microphone_on: false };
  assert.deepEqual(said("read"), [], "gone once the last one stops");
  S.status = {};
  assert.deepEqual(said("read"), [], "an older server says nothing");
});

test("an answer says where its model ran, as it was made, and which stations it didn't read", async (t) => {
  const { S } = await shared(t);
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  S.status = { jobs: { assistant: { ...base } } }; // today's setting: the built-in model
  S.byId.harbour = { id: "harbour", name: "Harbour VHF" };
  const meta = { place: "online", place_words: "online", model: "m-1", left_out: ["harbour"] };
  const events = `event: text\ndata: {"text":"An answer."}\n\nevent: done\ndata: ${JSON.stringify(meta)}\n\n`;
  globalThis.fetch = async () => new Response(events, { status: 200 });
  const { Ask, sendQuestion } = await page("reading/Ask.tsx");
  sendQuestion("What was said?");
  let html = render(Ask);
  for (let i = 0; i < 100 && !/turn-(where|err)/.test(html); i++) {
    await new Promise(setImmediate); // the answer's stream, read in turn
    html = render(Ask);
  }
  const by = answeredBy(meta, S.status.jobs.assistant);
  assert.deepEqual(inside(html, "p", "turn-where").map(text), [`${by.text} ${by.model}`]);
  assert.deepEqual(inside(html, "p", "turn-left").map(text), [leftOutLine(["Harbour VHF"])]);
});

test("a summary and an alert say where their model ran, each its own place, never today's", async (t) => {
  const { S, V } = await shared(t);
  S.status = { jobs: { assistant: { ...base } } };
  const { AnswerView } = await page("reading/Summary.tsx");
  const made = { place: "online", place_words: "online", model: "m-1" };
  const sum = render(AnswerView, {
    a: { ...made, text: "Said.", sources: [], alerts: [] },
    took: null,
  });
  assert.deepEqual(inside(sum, "p", "sum-foot").map(text), [`answered online by m-1`]);
  const { AlertList } = await page("reading/Alerts.tsx");
  const alert = {
    ...made,
    id: 7,
    kind: "llm",
    rule: "r1",
    terms: [],
    stations: ["harbour"],
    first_at: 1764417600,
    last_at: 1764417600,
    severity: "high",
    status: "new",
    reason: "R.",
    language: "es",
  };
  S.alerts.set(alert.id, alert);
  V.alert = alert; // opened, as from a link to it
  assert.deepEqual(inside(render(AlertList, {}), "p", "alert-note").map(text), [alertPlace(alert)]);
});

test("the journey offers another way only where the server lists more than one", () => {
  assert.equal(anotherWay({ sources: ["built_in"], declined: false }), null);
  assert.equal(anotherWay({ declined: false }), null);
  assert.equal(anotherWay({ sources: ["built_in", "program", "online"], declined: true }), null);
  assert.match(
    anotherWay({ sources: ["built_in", "program", "online"], declined: false }),
    /^It can also run in a model program you already run, or on an online service with your own key: set that up later/,
  );
});
