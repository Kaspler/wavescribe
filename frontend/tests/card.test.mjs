// The one station card: where a station comes from, what is kept of it, whether Hear it can play
// it now, and the technical fields behind Details.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { elements, inside, page, render, text } from "./render.mjs";
import { detailRows, hearNow, keptWords, site, whereFrom } from "../src/shell/card.ts";
import { NOT_PLAYED, playsSound } from "../src/lib/inputs.ts";

const air = {
  id: "valley",
  name: "Valley FM",
  kind: "sdr",
  language: "es",
  fm_mhz: [93.8],
  device: "A",
  privacy: "broadcast",
};
const net = {
  id: "ridge",
  name: "Ridge Radio",
  kind: "stream",
  language: "nl",
  stream: "https://www.ridge.example/live.mp3",
};
const far = {
  id: "far",
  name: "Far Talk",
  kind: "remote",
  language: "fr",
  remote: "http://other.local:8765",
  remote_station: "talk",
};

test("where a station comes from, in plain words", () => {
  assert.equal(whereFrom(air), "On the air · 93.8 MHz · receiver A");
  assert.equal(whereFrom({ ...air, written_by: "B" }), "On the air · 93.8 MHz · receiver B");
  assert.equal(
    whereFrom({ ...air, watch: "pmr446", fm_mhz: [] }),
    "On the air · listening across a band · receiver A",
  );
  // receivers are named as Radio names them, whatever case the stations file gives
  assert.equal(whereFrom({ ...air, device: "a" }), "On the air · 93.8 MHz · receiver A");
  assert.equal(whereFrom({ ...air, device: "attic" }), "On the air · 93.8 MHz · receiver attic");
  assert.equal(whereFrom(net), "On the internet · ridge.example");
  assert.equal(whereFrom({ ...net, stream: null }), "On the internet");
  assert.equal(whereFrom(far), "From another Wavescribe");
});

test("a stream's site, or the address as it is", () => {
  assert.equal(site("https://radio.example:8000/a.mp3"), "radio.example:8000");
  assert.equal(site("not a url"), "not a url");
  assert.equal(site(null), "");
});

test("what is kept of it", () => {
  assert.equal(keptWords(air), "Your station · written down, in Read");
  assert.equal(keptWords({ ...air, disabled: true }), "Your station, switched off");
  assert.equal(
    keptWords({ ...air, transcribe: false }),
    "Your station · sound only, not written down",
  );
  assert.equal(
    keptWords({ ...air, listen_only_run: true, running: true }),
    "Sound only: not written down until you start it",
  );
  // stopped, it isn't being written down; where this page can start it, its two buttons are told apart
  assert.equal(
    keptWords({ ...air, running: false }, { stopped: true, canStart: true }),
    "Your station · stopped. Hear it plays it without writing it down; Start writes it down.",
  );
  assert.equal(keptWords({ ...air, running: false }, { stopped: true }), "Your station · stopped");
  assert.equal(
    keptWords({ ...air, running: false }),
    "Your station · written down, in Read",
    "not known stopped (not connected): as it was",
  );
});

test("on a stopped station the card's Start leads, as in its column's head", () => {
  const s = readFileSync(new URL("../src/shell/StationCard.tsx", import.meta.url), "utf8");
  assert.match(s, /variant=\{hear\.act === "stop" \|\| startsHere \? "secondary" : "primary"\}/);
  assert.match(s, /\{startsHere && \(\n\s+<Button\s+variant="primary"\s+icon="power"/);
  assert.match(
    s,
    /keptWords\(merged, \{\s+stopped: live && !on,\s+canStart: startsHere && hear\.act === "start",?\s+\}\)/,
  );
});

const now = { on: true, playing: false, live: true, canControl: true, ready: true };

// A radio of your own: by cable, its sound kept; by microphone, never played.
const cable = { id: "kitchen", name: "Kitchen radio", kind: "input", language: "es" };
const kitchen = { ...cable, input: { via: "cable", keeps_sound: true } };
const desk = {
  ...cable,
  id: "desk",
  name: "Desk",
  input: { via: "microphone", keeps_sound: false },
};

test("a radio of your own says how it comes in, its input named only where the view gives it", () => {
  assert.equal(whereFrom(kitchen), "A radio of your own · by cable");
  assert.equal(
    whereFrom({ ...kitchen, input: { ...kitchen.input, device: "USB Audio Device" } }),
    "A radio of your own · by cable · USB Audio Device",
  );
  assert.equal(whereFrom(desk), "A radio of your own · by microphone");
});

test("a microphone's station is never played; a cable's is, as any station", () => {
  assert.deepEqual(hearNow(desk, now), { act: "none", why: NOT_PLAYED });
  assert.deepEqual(hearNow(desk, { ...now, on: false }), { act: "none", why: NOT_PLAYED });
  assert.deepEqual(hearNow(kitchen, now), { act: "play", why: null });
  assert.equal(playsSound(desk), false);
  assert.equal(playsSound(kitchen), true);
  assert.equal(playsSound(air), true, "a station on no input");
  assert.equal(playsSound(far), false, "another Wavescribe's: text only");
});

test("the card of a microphone's station has no Hear it, and says why", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const was = { conn: S.conn, canControl: S.canControl };
  t.after(() => Object.assign(S, was));
  Object.assign(S, { conn: "live", canControl: true });
  const { StationCard } = await page("shell/StationCard.tsx");
  const hearIt = (st) =>
    inside(render(StationCard, { st }), "button")
      .map(text)
      .filter((b) => b.includes("Hear it"));
  assert.deepEqual(hearIt(desk), []);
  assert.ok(
    inside(render(StationCard, { st: desk }), "p", "card-why")
      .map(text)
      .includes(NOT_PLAYED),
  );
  assert.equal(hearIt(kitchen).length, 1);
});

test("Read's list marks a radio of your own after its name, with its text name", async (t) => {
  const { S } = await import("../src/lib/live.ts");
  const was = { stations: S.stations, byId: S.byId, loaded: S.loaded, live: S.live, conn: S.conn };
  t.after(() => Object.assign(S, was));
  Object.assign(S, { loaded: true, conn: "live", stations: [kitchen, desk, air] });
  S.live = Object.fromEntries(S.stations.map((s) => [s.id, { connected: true }]));
  S.byId = Object.fromEntries(S.stations.map((s) => [s.id, s]));
  const { Rack } = await page("reading/Rack.tsx");
  const html = render(Rack);
  assert.deepEqual(
    elements(html, "span")
      .filter((e) => e.class === "in-mark")
      .map((e) => e.title),
    ["by cable", "by microphone"],
    "none for a station a receiver tunes",
  );
  const named = elements(html, "button").map((b) => b["aria-label"] ?? "");
  assert.ok(named.some((l) => l.startsWith("Kitchen radio, by cable, ")));
  assert.ok(named.some((l) => l.startsWith("Desk, by microphone, ")));
});

test("Hear it plays a running station, stops one that plays, and starts one that is off", () => {
  assert.deepEqual(hearNow(air, now), { act: "play", why: null });
  assert.deepEqual(hearNow(air, { ...now, playing: true }), { act: "stop", why: null });
  assert.deepEqual(hearNow(air, { ...now, on: false }), { act: "start", why: null });
});

test("Hear it says why it can't", () => {
  assert.match(hearNow(far, now).why, /^Text only/);
  assert.equal(hearNow(air, { ...now, live: false }).act, "none");
  assert.equal(
    hearNow(air, { ...now, connected: false, detail: "Reconnecting to the stream" }).why,
    "Reconnecting to the stream",
  );
  assert.equal(
    hearNow(air, { ...now, on: false, canControl: false }).why,
    "Only the Wavescribe machine can start stations.",
  );
  assert.match(hearNow({ ...air, disabled: true }, { ...now, on: false }).why, /^Switched off/);
  assert.equal(
    hearNow({ ...air, available: false, reason: "Receiver A is unplugged." }, { ...now, on: false })
      .why,
    "Receiver A is unplugged.",
  );
  assert.equal(
    hearNow(air, { ...now, on: false, ready: false }).why,
    "Wavescribe is still starting.",
  );
});

// The server's table of kinds (lib/kinds.ts): made-up lines, the labels as served.
const KINDS = {
  broadcast: { label: "Broadcast radio", name: "broadcast radio", words: "x" },
  private: { label: "Private radio", name: "walkie-talkies", words: "y" },
};

test("Details: a radio station's technical fields under plain names", () => {
  const rows = Object.fromEntries(
    detailRows({
      ...air,
      mode: "wfm",
      receiver: "any",
      asr_model: "parakeet-tdt-0.6b-v3",
      mt_model: "qwen3.5-9b",
      origin: "file",
      overridden: [],
    }),
  );
  assert.equal(rows.Frequency, "93.8 MHz");
  assert.equal(rows["Kind of signal"], "FM broadcast (wide FM)");
  assert.equal(rows.Receiver, "any free one that hears it");
  assert.equal(Object.fromEntries(detailRows({ ...air, receiver: "b" })).Receiver, "B");
  assert.equal(
    Object.fromEntries(detailRows({ ...air, receiver: "any", written_by: "c" })).Receiver,
    "C now; any free one that hears it",
  );
  assert.equal(rows["Kind of radio"], "Broadcast", "an older server's kind, by its id");
  assert.equal(
    Object.fromEntries(detailRows(air, KINDS))["Kind of radio"],
    "Broadcast radio",
    "the server's label",
  );
  assert.equal(rows["Speech model"], "parakeet-tdt-0.6b-v3");
  assert.equal(rows["Translation model"], "qwen3.5-9b");
  assert.equal(rows["Set in"], "the stations file (stations.toml)");
  assert.equal(rows["Station id"], "valley");
  assert.equal("Address" in rows, false);
});

test("Details: an internet station's address, one from another Wavescribe, a watch", () => {
  const n = Object.fromEntries(detailRows({ ...net, origin: "page" }));
  assert.equal(n.Address, "https://www.ridge.example/live.mp3");
  assert.equal(n["Speech model"], "none downloaded");
  assert.equal(n["Set in"], "this page");
  assert.equal("Frequency" in n, false);
  const r = Object.fromEntries(detailRows(far));
  assert.equal(r.From, "http://other.local:8765 → talk");
  assert.equal(r["Speech model"], "at the source");
  const w = Object.fromEntries(
    detailRows({ ...air, watch: [446.0, 446.2], mode: "nfm", privacy: "private" }, KINDS),
  );
  assert.equal(w["Listens across"], "446–446.2 MHz");
  assert.equal(w["Kind of signal"], "two-way radio (narrow FM)");
  assert.equal(w["Kind of radio"], "Private radio");
  assert.equal("Frequency" in w, false);
});

test("Details leave out what doesn't apply", () => {
  const rows = Object.fromEntries(
    detailRows({ ...air, transcribe: false, asr_model: "x", mt_model: "y" }),
  );
  assert.equal("Speech model" in rows, false);
  assert.equal("Translation model" in rows, false);
  assert.equal("Priority when busy" in rows, false);
  assert.equal(
    Object.fromEntries(detailRows({ ...air, priority: 2 }))["Priority when busy"],
    "2 (1 comes first; 5 is the usual)",
  );
  assert.equal(
    Object.fromEntries(detailRows({ ...net, translate: false, mt_model: "y" }))[
      "Translation model"
    ],
    undefined,
  );
});

test("a changed station from the file says so", () => {
  assert.equal(
    Object.fromEntries(detailRows({ ...air, origin: "file", overridden: ["translate_to"] }))[
      "Set in"
    ],
    "the stations file, changed here",
  );
});
