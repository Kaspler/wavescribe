// A refusal is read by its code and the fields that go with it, never by its words.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import * as L from "../src/lib/limits.ts";
import { refused } from "../src/manage/refusals.ts";

test("a form keeps what is typed within what /api/v1 takes, so the page is never refused for a length", () => {
  const api = JSON.parse(readFileSync(new URL("../../docs/openapi.json", import.meta.url), "utf8"));
  const most = (path, method, field) =>
    method === "get" // a search's words are a parameter, not a body
      ? api.paths[path].get.parameters.find((p) => p.name === field).schema.maxLength
      : api.paths[path][method].requestBody.content["application/json"].schema.properties[field]
          .maxLength;
  // each limit is the API's own, or less where the place it is kept takes less
  const rows = [
    ["NODE_NAME_MAX", "/api/v1/node", "post", "name"],
    ["PUBLIC_URL_MAX", "/api/v1/node", "post", "public_url"],
    ["TOKEN_LABEL_MAX", "/api/v1/tokens", "post", "label"],
    ["TRY_TEXT_MAX", "/api/v1/rules/try", "post", "text"],
    ["JOB_ADDRESS_MAX", "/api/v1/jobs/{job}", "post", "address"],
    ["JOB_MODEL_MAX", "/api/v1/jobs/{job}", "post", "model"],
    ["JOB_KEY_MAX", "/api/v1/jobs/{job}/key", "post", "key"],
    ["ANTENNA_NAME_MAX", "/api/v1/radio/antennas", "post", "name"],
    ["RECEIVER_ID_MAX", "/api/v1/receivers", "post", "id"],
    ["SERIAL_MAX", "/api/v1/receivers", "post", "serial"],
    ["STATION_NAME_MAX", "/api/v1/stations", "post", "name"],
    ["STATION_NAME_MAX", "/api/v1/stations/{id}", "post", "name"],
    ["DIRECTORY_SEARCH_MAX", "/api/v1/catalog/stations", "get", "q"],
    ["MODEL_SEARCH_MAX", "/api/v1/catalog/models", "get", "q"],
    ["TRIAL_NAME_MAX", "/api/v1/hear", "post", "name"],
    ["ADDRESS_MAX", "/api/v1/probe", "post", "url"],
    ["ADDRESS_MAX", "/api/v1/playlist", "post", "url"],
    ["ADDRESS_MAX", "/api/v1/hear", "post", "url"],
    ["REMOTE_URL_MAX", "/api/v1/remote/probe", "post", "url"],
  ];
  for (const [name, path, method, field] of rows) {
    const theirs = most(path, method, field);
    assert.ok(Number.isInteger(theirs), `${path} ${field} has a maxLength`);
    if (name === "ANTENNA_NAME_MAX") assert.ok(L[name] <= theirs, name);
    else assert.equal(L[name], theirs, name);
  }
  assert.deepEqual(
    Object.keys(L)
      .filter((k) => k.endsWith("_MAX"))
      .sort(),
    [...new Set(rows.map(([n]) => n))].sort(),
  );
  // and every field that sends one carries it, as many times as the form has it; a field a person
  // pastes into carries none, since a paste cut there would be kept cut, so wrong, without a word
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  const uses = (f, name) => src(f).split(`maxLength={${name}}`).length - 1;
  for (const [f, name, n] of [
    ["manage/FeedApi.tsx", "NODE_NAME_MAX", 1],
    ["manage/FeedApi.tsx", "PUBLIC_URL_MAX", 0],
    ["manage/FeedApi.tsx", "TOKEN_LABEL_MAX", 1],
    ["manage/AlertRules.tsx", "TRY_TEXT_MAX", 1],
    ["manage/WhereModels.tsx", "JOB_ADDRESS_MAX", 0],
    ["manage/WhereModels.tsx", "JOB_MODEL_MAX", 0],
    ["manage/WhereModels.tsx", "JOB_KEY_MAX", 0],
    ["radio/setup/Picker.tsx", "ANTENNA_NAME_MAX", 1],
    ["manage/Receivers.tsx", "RECEIVER_ID_MAX", 1],
    ["manage/Receivers.tsx", "SERIAL_MAX", 1],
    ["manage/Stations.tsx", "STATION_NAME_MAX", 1],
    ["shell/KeepDialog.tsx", "STATION_NAME_MAX", 1],
    ["shell/InternetPage.tsx", "DIRECTORY_SEARCH_MAX", 0],
    ["manage/Models.tsx", "MODEL_SEARCH_MAX", 0],
    ["shell/InternetPage.tsx", "ADDRESS_MAX", 0],
    ["manage/Internet.tsx", "REMOTE_URL_MAX", 0],
  ])
    assert.equal(uses(f, name), n, `${f}: maxLength={${name}}`);
});

test("a pasted address, key or model's name longer than /api/v1 takes is said so on Save, with nothing sent, never cut", () => {
  const x = (n, c = "a") => c.repeat(n);
  // the public URL: the most is sent, one more is said
  assert.equal(L.publicUrlLong(x(300)), null);
  assert.equal(L.remoteUrlLong(x(2000)), null);
  assert.equal(L.directorySearchLong(x(200)), null);
  assert.equal(L.directorySearchLong(x(200, "😀")), null, "an emoji is one character");
  assert.equal(L.directorySearchLong(x(201)), L.DIRECTORY_SEARCH_LONG);
  assert.match(L.DIRECTORY_SEARCH_LONG, /longer than 200 characters, so nothing was searched/);
  const inet = readFileSync(new URL("../src/shell/InternetPage.tsx", import.meta.url), "utf8");
  assert.match(
    inet,
    /const long = directorySearchLong\(q\);\s+if \(long\) throw new Error\(long\);\s+const r: Any = await v1\("GET", "\/api\/v1\/catalog\/stations"/,
  );
  assert.equal(L.modelSearchLong(x(200)), null);
  assert.equal(L.modelSearchLong(x(200, "😀")), null, "an emoji is one character");
  assert.equal(L.modelSearchLong(x(201)), L.MODEL_SEARCH_LONG);
  assert.match(L.MODEL_SEARCH_LONG, /longer than 200 characters, so nothing was searched/);
  // a pasted playlist is measured as it is sent: its JSON body, in bytes, against /api/v1's
  const api = JSON.parse(readFileSync(new URL("../../docs/openapi.json", import.meta.url), "utf8"));
  const text =
    api.paths["/api/v1/playlist"].post.requestBody.content["application/json"].schema.properties
      .text;
  assert.match(JSON.stringify(text), new RegExp(`\\(${L.BODY_BYTES} bytes\\)`));
  const room = L.BODY_BYTES - JSON.stringify({ text: "" }).length;
  assert.equal(L.playlistLong(x(room)), null);
  assert.equal(L.playlistLong(x(room + 1)), L.PLAYLIST_LONG);
  assert.equal(L.playlistLong(x(Math.floor(room / 2), "é")), null, "two bytes each");
  assert.equal(L.playlistLong(x(Math.floor(room / 2) + 1, "é")), L.PLAYLIST_LONG);
  assert.equal(L.playlistLong(x(room - 1) + "\n"), L.PLAYLIST_LONG, "a line's end is sent as \\n");
  assert.equal(L.remoteUrlLong(x(2001)), L.REMOTE_URL_LONG);
  assert.match(L.REMOTE_URL_LONG, /longer than 2,000 characters, so nothing was sent/);
  assert.equal(L.publicUrlLong(""), null, "empty: this machine's address on the network");
  assert.equal(
    L.publicUrlLong(x(301)),
    "The public URL is longer than 300 characters, so nothing was saved. Give only the address other machines use for this one.",
  );
  // counted as the server counts: a character outside the basic plane is one
  assert.equal(L.publicUrlLong(x(300, "😀")), null);
  assert.equal(L.publicUrlLong(x(301, "😀")), L.PUBLIC_URL_LONG);
  // the assistant: its address, then its model, then its key where one is sent
  assert.equal(L.jobLong(x(300), x(200), x(512)), null);
  assert.equal(L.jobLong(x(300), x(200), null), null);
  assert.equal(
    L.jobLong(x(301), x(201), x(513)),
    "The address is longer than 300 characters, so nothing was saved. Paste only the address it answers at.",
  );
  assert.equal(
    L.jobLong(x(300), x(201), x(513)),
    "The model's name is longer than 200 characters, so nothing was saved. Give its name as the program or service lists it.",
  );
  assert.equal(
    L.jobLong(x(300), x(200), x(513)),
    "The key is longer than 512 characters, so nothing was saved. Paste the key again, by itself.",
  );
  assert.equal(L.jobLong(x(300), x(200), null), null, "no key sent: none is measured");
  // Save asks before anything is sent, and says it where its other troubles are said
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  const node = src("manage/FeedApi.tsx");
  assert.match(
    node,
    /run=\{async \(\) => \{\s+const long = publicUrlLong\(pub\);\s+if \(long\) throw new Error\(long\);\s+return v1\("POST", "\/api\/v1\/node", \{ body: \{ name, public_url: pub \} \}\);/,
  );
  const job = src("manage/WhereModels.tsx");
  assert.match(
    job,
    /const sendsKey = !!key\.trim\(\) && place !== "built_in" && !plainHere;\s+const long =\s+place === "built_in"\s+\? null\s+: jobLong\(address\.trim\(\), model\.trim\(\), sendsKey \? key\.trim\(\) : null\);\s+if \(long\) \{\s+setResult\(long\);\s+return;\s+\}/,
  );
  assert.ok(job.indexOf("const long =") < job.indexOf('v1("POST", "/api/v1/jobs/{job}"'));
  assert.match(job, /if \(sendsKey\) \{\s+await v1\("POST", "\/api\/v1\/jobs\/\{job\}\/key"/);
});

test("a band too wide for one receiver offers the slice the server gives", () => {
  const r = refused("Airband is 19.00 MHz wide…", {
    error: "…",
    code: "too_wide",
    slice_mhz: [126.4, 128.6],
  });
  assert.equal(r.code, "too_wide");
  assert.deepEqual(r.slice, [126.4, 128.6]);
  assert.equal(r.text, "Airband is 19.00 MHz wide…", "its sentence as it is");
});

test("a slice of the wrong shape is no slice", () => {
  for (const slice_mhz of [
    [128.6, 126.4],
    [126.4],
    ["126.4", "128.6"],
    [126.4, Number.NaN],
    null,
    "126.4:128.6",
  ]) {
    assert.equal(
      refused("x", { code: "too_wide", slice_mhz }).slice,
      null,
      JSON.stringify(slice_mhz),
    );
  }
});

test("a retune names the running stations it would stop; busy too", () => {
  const r = refused("To hear Walkie-talkies, Receiver B moves to 445.75625 MHz…", {
    code: "retune",
    holders: ["Test FM One"],
    center_mhz: 445.75625,
    unfit: [{ id: "test-fm-one", name: "Test FM One", running: true }],
  });
  assert.deepEqual(r.stops, ["Test FM One"]);
  assert.deepEqual(
    refused("x", { code: "retune", holders: [] }).stops,
    [],
    "nothing running: nothing stops",
  );
  assert.deepEqual(refused("x", { code: "busy", holders: ["A", 3, null] }).stops, ["A"]);
});

test("a confirmation asked for names the kind of radio", () => {
  assert.equal(
    refused("446.00625 MHz is PMR446 (private radio)…", { code: "acknowledge", privacy: "private" })
      .privacy,
    "private",
  );
  assert.equal(refused("x", { code: "acknowledge" }).privacy, null);
});

test("an unknown code, or none, is the server's sentence and nothing else", () => {
  for (const data of [
    { code: "out_of_reach" },
    { code: "something_new", slice_mhz: [1, 2], holders: ["A"], privacy: "private" },
    {},
    null,
    undefined,
  ]) {
    const r = refused("Receiver B doesn't hear it where it is tuned now.", data);
    assert.equal(r.text, "Receiver B doesn't hear it where it is tuned now.");
    assert.deepEqual([r.stops, r.slice, r.privacy], [[], null, null], JSON.stringify(data));
  }
  assert.equal(refused("x", { code: 7 }).code, null, "a code that isn't a word is none");
});

test("every request: the answer, or a refusal carrying the server's code, status, words and whole answer", async () => {
  const sent = [];
  let reply;
  globalThis.fetch = async (url, init) => {
    sent.push({ url, ...init });
    return reply();
  };
  const { ApiError, request } = await import("../src/lib/http.ts");

  reply = () => new Response(JSON.stringify({ stations: [] }), { status: 200 });
  assert.deepEqual(await request("GET", "/api/v1/radio/look"), { stations: [] });
  await request("POST", "/api/v1/radio/look", { band: "fm" });
  await request("POST", "/api/v1/pause");
  assert.deepEqual(
    sent.map((s) => [
      s.method,
      s.url,
      s.headers["X-Wavescribe"],
      s.headers["Content-Type"],
      s.body,
    ]),
    [
      ["GET", "/api/v1/radio/look", "1", undefined, undefined],
      ["POST", "/api/v1/radio/look", "1", "application/json", '{"band":"fm"}'],
      ["POST", "/api/v1/pause", "1", undefined, undefined],
    ],
  );

  const busy = { error: "The receiver is busy.", code: "busy", holders: ["one"] };
  reply = () => new Response(JSON.stringify(busy), { status: 409 });
  const e = await request("GET", "/api/v1/radio/look").catch((x) => x);
  assert.ok(e instanceof ApiError);
  assert.deepEqual([e.code, e.status, e.message, e.data], ["busy", 409, busy.error, busy]);

  reply = () => new Response("<html>", { status: 502, statusText: "Bad Gateway" });
  const odd = await request("GET", "/api/v1/radio/look").catch((x) => x);
  assert.deepEqual([odd.code, odd.status, odd.message], [undefined, 502, "502 Bad Gateway"]);

  reply = () => Promise.reject(new TypeError("fetch failed"));
  const away = await request("GET", "/api/v1/radio/look").catch((x) => x);
  assert.ok(!(away instanceof ApiError), "not reached: no answer to read a code from");
});

test("a read token goes only where the server asks for one: never from this machine, then with every request", async () => {
  const sent = [];
  let reply;
  globalThis.fetch = async (url, init) => {
    sent.push(init.headers.Authorization ?? null);
    return reply(init);
  };
  const { ApiError, readsWith, request } = await import("../src/lib/http.ts");
  let kept = "tok-1";
  let asked = 0;
  readsWith(
    () => kept,
    () => {
      asked++;
      kept = null;
    },
  );
  const refused = (code) => new Response(JSON.stringify({ error: "x", code }), { status: 401 });

  reply = () => new Response("{}", { status: 200 });
  await request("GET", "/api/v1/status");
  assert.deepEqual(sent, [null], "this machine answers without one: none is sent, one kept or not");

  reply = (init) =>
    init.headers.Authorization ? new Response("{}", { status: 200 }) : refused("token_required");
  await request("GET", "/api/v1/status");
  await request("GET", "/api/v1/status");
  assert.deepEqual(sent, [null, null, "Bearer tok-1", "Bearer tok-1"], "asked once, then always");
  assert.equal(asked, 0);

  reply = () => refused("bad_token");
  const e = await request("GET", "/api/v1/status").catch((x) => x);
  assert.ok(e instanceof ApiError && e.code === "bad_token");
  assert.equal(asked, 1, "a token it no longer takes: the page asks for another");

  reply = () =>
    new Response(JSON.stringify({ error: "slow down", code: "slow_down" }), {
      status: 429,
      headers: { "Retry-After": "7" },
    });
  const late = await request("POST", "/api/v1/digest", {}).catch((x) => x);
  assert.deepEqual([late.code, late.retryAfter], ["slow_down", "7"]);
});

test("an /api/v1 address: its path's parameters filled in, its query as the server reads one", async () => {
  const { v1Url } = await import("../src/lib/http.ts");
  assert.equal(v1Url("/api/v1/digests/{id}", { id: "12" }), "/api/v1/digests/12");
  assert.equal(v1Url("/api/v1/stations/{id}", { id: "news one" }), "/api/v1/stations/news%20one");
  assert.equal(
    v1Url("/api/v1/utterances", {}, { stations: ["a", "b"], since: 0, tz: undefined, q: null }),
    "/api/v1/utterances?stations=a%2Cb&since=0",
    "a list joined with commas; nothing for what isn't given",
  );
});

test("an answer read as it comes: asked for as Server-Sent Events, refused as every request is", async () => {
  const sent = [];
  let reply;
  globalThis.fetch = async (url, init) => {
    sent.push([url, init.headers.Accept, init.body]);
    return reply();
  };
  const { ApiError, stream } = await import("../src/lib/http.ts");
  reply = () => new Response("event: done\ndata: {}\n\n", { status: 200 });
  const r = await stream("POST", "/api/v1/ask", { question: "what?" });
  assert.equal(await r.text(), "event: done\ndata: {}\n\n", "the stream itself, not read for it");
  assert.deepEqual(sent, [["/api/v1/ask", "text/event-stream", '{"question":"what?"}']]);
  const off = { error: "only this machine", code: "remote_ask_off" };
  reply = () => new Response(JSON.stringify(off), { status: 403 });
  const e = await stream("POST", "/api/v1/ask", { question: "what?" }).catch((x) => x);
  assert.ok(e instanceof ApiError);
  assert.deepEqual([e.status, e.code, e.message], [403, "remote_ask_off", off.error]);
});

test("a screen moved to /api/v1 calls no page route: its only request helpers are v1's", async () => {
  const { readFileSync } = await import("node:fs");
  const moved = [
    "help/Help.tsx",
    "help/FirstVisit.tsx",
    "terms/state.ts",
    "manage/Confirm.tsx",
    "manage/MoveThere.tsx",
    "manage/Stations.tsx",
    "manage/WhereModels.tsx",
    "manage/ForgetHeard.tsx",
    "manage/Models.tsx",
    "manage/FeedApi.tsx",
    "manage/Internet.tsx",
    "manage/Outputs.tsx",
    "shell/KeepDialog.tsx",
    "shell/InternetPage.tsx",
    "reading/ruleMutes.ts",
  ];
  for (const f of moved) {
    const text = readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
    const m = /import \{([^}]*)\} from "\.\.\/lib\/http";/.exec(text);
    const names = (m ? m[1] : "").split(",").map((n) => n.trim().replace(/^type /, ""));
    for (const helper of ["api", "get", "post", "del"])
      assert.ok(!names.includes(helper), `${f} imports ${helper}`);
  }
  // Revoking a token revoked already is no refusal: the page route said ok, and it is gone.
  const feed = readFileSync(new URL("../src/manage/FeedApi.tsx", import.meta.url), "utf8");
  assert.match(feed, /"\/api\/v1\/tokens\/\{id\}"[\s\S]{0,160}e\.code === "not_found"\)\) throw e/);
  // Don't ask again, from the bar's hearing: the remembered answer is set through /api/v1
  const bar = readFileSync(new URL("../src/components/NowPlaying.tsx", import.meta.url), "utf8");
  assert.match(
    bar,
    /remember: \(take\) => \{\s+v1\("POST", "\/api\/v1\/radio\/ear\/take", \{ body: \{ take \} \}\)/,
  );
  assert.doesNotMatch(bar, /rememberTake/);
});
