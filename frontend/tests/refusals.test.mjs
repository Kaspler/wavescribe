// A refusal is read by its code and the fields that go with it, never by its words.
import assert from "node:assert/strict";
import { test } from "node:test";
import { refused } from "../src/manage/refusals.ts";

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
  const { ApiError, get, post, request } = await import("../src/lib/http.ts");

  reply = () => new Response(JSON.stringify({ stations: [] }), { status: 200 });
  assert.deepEqual(await get("/stations"), { stations: [] });
  await post("/stations/one/start", { listen_only: true });
  await request("POST", "/api/pause");
  assert.deepEqual(
    sent.map((s) => [
      s.method,
      s.url,
      s.headers["X-Wavescribe"],
      s.headers["Content-Type"],
      s.body,
    ]),
    [
      ["GET", "/api/manage/stations", "1", undefined, undefined],
      ["POST", "/api/manage/stations/one/start", "1", "application/json", '{"listen_only":true}'],
      ["POST", "/api/pause", "1", undefined, undefined],
    ],
  );

  const busy = { error: "The receiver is busy.", code: "busy", holders: ["one"] };
  reply = () => new Response(JSON.stringify(busy), { status: 409 });
  const e = await get("/radio").catch((x) => x);
  assert.ok(e instanceof ApiError);
  assert.deepEqual([e.code, e.status, e.message, e.data], ["busy", 409, busy.error, busy]);

  reply = () => new Response("<html>", { status: 502, statusText: "Bad Gateway" });
  const odd = await get("/radio").catch((x) => x);
  assert.deepEqual([odd.code, odd.status, odd.message], [undefined, 502, "502 Bad Gateway"]);

  reply = () => Promise.reject(new TypeError("fetch failed"));
  const away = await get("/radio").catch((x) => x);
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
