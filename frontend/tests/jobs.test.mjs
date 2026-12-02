// Where models run (lib/jobs.ts, manage/WhereModels.tsx): the one line, the header's mark and its
// true state, the line under an answer made elsewhere, what a test found, the write-only key, the
// kinds that may go online asking their own confirmation, and the journey's another-way line.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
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

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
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

test("the key is written, never read back: only where it is kept and its last four characters", () => {
  const w = src("manage/WhereModels.tsx");
  assert.match(w, /<Input\s+type="password"\s+value=\{key\}/, "typed only");
  assert.doesNotMatch(w, /setKey\(s\.key|value=\{s\.key/, "never filled from the server");
  assert.match(w, /kept\.ends/, "its last four characters");
  assert.match(w, /setKey\(""\)/, "cleared once kept");
  assert.match(w, /Not tested by Wavescribe/);
  assert.match(w, /Its terms, and what it costs, are between you and whoever provides it\./);
});

test("a kind goes online only after its own confirmation, unticked, in the server's words", () => {
  const w = src("manage/WhereModels.tsx");
  assert.match(w, /askFor\(confs, cls, "send_out"\)/, "asked first when it isn't given");
  assert.match(w, /classes\[cls\]\?\.confirmed/, "whether it is given, from the kind's own row");
  assert.match(
    w,
    /row\.waits &&/,
    "switched on but taken back since: it waits, with the tick to give it again",
  );
  assert.match(w, /askOf\(/, "and when the server refuses without it");
  assert.match(w, /<ConfirmTick\s+ask=\{asking\.ask\}\s+then=\{\(\) => send\(cls, true\)\}/);
  assert.match(
    w,
    /<ConfirmedLine\s+kind=\{cls\}\s+act="send_out"/,
    "taken back where it was given",
  );
  assert.match(
    w,
    /kindLabel\(S\.kindNames, cls, confs\?\.kinds\?\.\[cls\]\?\.name\)/,
    "the kinds' names are the server's table's (lib/kinds.ts), the confirmations' as a fallback",
  );
  assert.doesNotMatch(w, /`\$\{cls\} radio`/, "no name made up on the page");
  assert.doesNotMatch(w, /TETRA|DAB/, "no list of systems that would teach something false");
  assert.match(
    w,
    /\{warning && !Object\.values\(classes\)\.some\(\(r\) => r\?\.switchable && r\?\.warning\) &&\s+\(?\s*<p className="jb-kinds-warn">\{warning\}<\/p>\s*\)?\s*\}/,
    "the line for all kinds only where no kind brings its own: said once",
  );
  assert.match(
    w,
    /\{row\.switchable && row\.warning &&\s+\(?\s*<p className="jb-kinds-warn jb-kind-warn">\{row\.warning\}<\/p>\s*\)?\s*\}/,
    "and each kind's own beside its switch",
  );
  assert.match(
    w,
    /\{row\.note && <p className="jb-kind-v jb-kind-note">\{row\.note\}<\/p>\}/,
    "a kind with nothing to send says so as a fact",
  );
  assert.doesNotMatch(w, /Never leaves this Mac|never_online/, "no kind is never");
  assert.doesNotMatch(
    w,
    /against the law|take responsibility/,
    "the page writes neither the warning nor the sentence itself",
  );
});

test("the header shows the mark before the lamp, and it leads to the section", () => {
  const h = src("reading/Header.tsx");
  assert.match(h, /\{!gated && <JobMark \/>\}\n\s*\{!gated && <Conn \/>\}/);
  assert.match(h, /markOf\(b\)/);
  assert.match(h, /href=\{RUN_HASH\}/);
  assert.equal(RUN_HASH, "#/settings/languages/run");
  assert.match(src("manage/WhereModels.tsx"), /location\.hash === RUN_HASH/);
});

test("Ask and summaries say where an answer was made", () => {
  const a = src("reading/Ask.tsx");
  assert.match(
    a,
    /turn\.by = turn\.meta \? answeredBy\(turn\.meta, S\.status\?\.jobs\?\.assistant\) : null/,
    "said when it was answered",
  );
  assert.match(a, /turn\.left = leftOutLine\(/);
  assert.match(
    src("reading/Summary.tsx"),
    /const by = answeredBy\(a\)/,
    "a summary's own place, never today's",
  );
  assert.match(
    src("reading/Alerts.tsx"),
    /\{alertPlace\(a\) && <p className="alert-note">\{alertPlace\(a\)\}<\/p>\}/,
  );
});

test("the journey offers another way only where the server lists more than one", () => {
  assert.equal(anotherWay({ sources: ["built_in"], declined: false }), null);
  assert.equal(anotherWay({ declined: false }), null);
  assert.equal(anotherWay({ sources: ["built_in", "program", "online"], declined: true }), null);
  assert.match(
    anotherWay({ sources: ["built_in", "program", "online"], declined: false }),
    /^It can also run in a model program you already run, or on an online service with your own key: set that up later/,
  );
  // Said once per model card, from the jobs it does (cardWays).
  assert.match(
    src("journey/Journey.tsx"),
    /\{ways && <p className="jy-opt-x jy-job-way">\{ways\}<\/p>\}/,
  );
});
