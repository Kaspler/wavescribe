// A station's programme type on the Radio screen: only from a station whose PI has repeated.
import assert from "node:assert/strict";
import { test } from "node:test";
import { programmeType } from "../src/lib/rds.ts";

test("a station whose PI has repeated shows its programme type in the standard's words", () => {
  assert.equal(programmeType({ pi: "2F15", pty: 1, pty_name: "News" }), "News");
  assert.equal(programmeType({ pi: "2F15", pty: 30, pty_name: "Alarm test" }), "Alarm test");
});

test("without a PI, with type 0 or with no RDS at all, nothing is shown", () => {
  assert.equal(programmeType({ pi: null, pty: 30, pty_name: "Alarm test" }), null);
  assert.equal(programmeType({ pty: 31, pty_name: "Alarm" }), null);
  assert.equal(programmeType({ pi: "2F15", pty: 0, pty_name: "None" }), null);
  assert.equal(programmeType(null), null);
  assert.equal(programmeType(undefined), null);
});

// What else a station sends along with its sound, with made-up values.
import {
  RDS_EXPLAIN,
  TRAFFIC_NOW,
  _resetSight,
  alsoOn,
  firstSight,
  nowPlaying,
  programmeName,
  rdsHere,
  rdsOf,
  sendsMore,
  stationClock,
  stationText,
  trafficNow,
  whatsOn,
  withChange,
} from "../src/lib/rds.ts";
import { EAR0, earOf, earStep, sameMhz } from "../src/radio/ear.ts";

const NOW = Date.UTC(2026, 10, 29, 13, 2, 30) / 1000;
const sample = (o = {}) =>
  rdsOf({
    pi: "C201",
    ps: "HARBOUR",
    pty: 10,
    pty_name: "Pop music",
    ptyn: null,
    tp: true,
    ta: false,
    rt: "Now playing: Example Band - Made Up Song",
    af: [98.1, 101.3, 94.6],
    ms: "music",
    stereo: true,
    ecc: "E4",
    ct: "2026-11-29T13:02Z",
    ct_offset_min: 60,
    rt_plus: { "item.title": "Made Up Song", "item.artist": "Example Band" },
    seen: { ct: NOW - 20, af: NOW - 5 },
    ...o,
  });

test("RadioText Plus names what is on: title and artist, else the programme, else the radiotext", () => {
  assert.equal(nowPlaying(sample()), "Now: Made Up Song · Example Band");
  assert.equal(
    nowPlaying(sample({ rt_plus: { "item.title": "Made Up Song" } })),
    "Now: Made Up Song",
  );
  assert.equal(
    nowPlaying(sample({ rt_plus: { "programme.now": "The Morning Show" } })),
    "Now: The Morning Show",
  );
  assert.equal(nowPlaying(sample({ rt_plus: {} })), null);
  assert.equal(whatsOn(sample({ rt_plus: {} })), "Now playing: Example Band - Made Up Song");
  assert.equal(whatsOn(null), null);
});

test("a traffic announcement is said only while the station flags one, and only from a station whose PI repeated", () => {
  assert.equal(trafficNow(sample()), false);
  assert.equal(trafficNow(sample({ ta: true })), true);
  assert.equal(trafficNow(sample({ ta: true, pi: null })), false);
  assert.equal(TRAFFIC_NOW, "Traffic announcement now");
});

test("the programme type: the station's own word for it first, else the standard's name", () => {
  assert.equal(programmeName(sample()), "Pop music");
  assert.equal(programmeName(sample({ ptyn: "Hits" })), "Hits");
  assert.equal(programmeName(sample({ pty: 0, pty_name: "None" })), null);
});

test("other frequencies, the one heard left out, in order, once each", () => {
  assert.equal(alsoOn(sample(), 98.1), "Also on 94.6, 101.3 MHz");
  assert.equal(alsoOn(sample({ af: [101.3, 101.3, 98.1] })), "Also on 98.1, 101.3 MHz");
  assert.equal(alsoOn(sample({ af: [98.1] }), 98.1), null);
  assert.equal(alsoOn(sample({ af: "98.1" })), null);
});

test("the station's own clock, at its own offset, only while recently confirmed", () => {
  assert.equal(stationClock(sample(), NOW), "The station's own clock says 14:02");
  assert.equal(
    stationClock(sample({ ct_offset_min: -330 }), NOW),
    "The station's own clock says 07:32",
  );
  assert.equal(
    stationClock(sample({ ct: "2026-11-29T23:30Z", ct_offset_min: 60 }), NOW),
    "The station's own clock says 00:30",
  );
  assert.equal(stationClock(sample({ seen: { ct: NOW - 900 } }), NOW), null);
  assert.equal(stationClock(sample({ ct: "<b>14:02</b>" }), NOW), null);
  assert.equal(stationClock(sample({ ct: null }), NOW), null);
});

test("the station's text is kept as text: control and reordering characters go, markup stays as written", () => {
  assert.equal(stationText("Line\u0000one\r\ntwo"), "Line one two");
  assert.equal(stationText("abc‮def"), "abc def");
  assert.equal(stationText("<img src=x onerror=alert(1)>"), "<img src=x onerror=alert(1)>");
  assert.equal(stationText("   "), null);
  assert.equal(stationText(42), null);
  const r = rdsOf({
    rt_plus: { "item.title": "<a href='x'>T</a>", "item.url": 5 },
    af: [98.1, -1, "x"],
    ms: "talk",
  });
  assert.deepEqual(r.rt_plus, { "item.title": "<a href='x'>T</a>" });
  assert.deepEqual(r.af, [98.1]);
  assert.equal(r.ms, null);
  assert.equal(rdsOf(null), null);
  assert.equal(rdsOf([1]), null);
});

test("a change event is laid over what the page had", () => {
  assert.deepEqual(withChange({ ps: "A", ta: false }, { ta: true }), { ps: "A", ta: true });
  assert.deepEqual(withChange(null, { rt: "x" }), { rt: "x" });
  assert.deepEqual(withChange({ ps: "A" }, null), { ps: "A" });
});

test("there is something to show only when the station sends more than its name", () => {
  assert.equal(sendsMore(sample()), true);
  assert.equal(sendsMore(rdsOf({ pi: "C201", ps: "HARBOUR" })), false);
  assert.equal(sendsMore(null), false);
});

test("the one line for a newcomer comes on the first sight on a device, through that visit, then no more", () => {
  const box = new Map();
  const store = { getItem: (k) => box.get(k) ?? null, setItem: (k, v) => box.set(k, v) };
  _resetSight();
  assert.equal(firstSight(store), true);
  assert.equal(firstSight(store), true, "the same visit keeps it");
  _resetSight();
  assert.equal(firstSight(store), false, "a later visit doesn't");
  _resetSight();
  assert.equal(firstSight(null), true, "nowhere to remember it: said each visit");
  assert.equal(RDS_EXPLAIN, "Text the station sends along with its sound.");
});

// Radio's panel for a frequency, from the state it draws from: the kept station's live status, or
// the ear as the server tells it.
test("Radio's panel shows what the ear's station sends while the ear plays that frequency", () => {
  const ear = {
    mhz: 94.1,
    mode: "wfm",
    receiver: "a",
    privacy: "broadcast",
    band: "fm",
    started: 1000,
    stopped: null,
    rds: {
      pi: "C201",
      ps: "HARBOUR",
      pty: 10,
      pty_name: "Pop music",
      rt: "Made-up radiotext",
      ta: false,
    },
  };
  let m = earStep(EAR0, { t: "answer", ear: earOf({ ear }) });
  assert.equal(whatsOn(rdsHere(null, m.ear, 94.1, sameMhz)), "Made-up radiotext");
  assert.equal(
    programmeName(rdsHere(null, m.ear, 94.104, sameMhz)),
    "Pop music",
    "the same channel, a few kHz off",
  );
  // what the server tells later (GET, the status event) is what it shows next
  m = earStep(m, {
    t: "told",
    ear: earOf({ ear: { ...ear, rds: { ...ear.rds, rt: "Other made-up text", ta: true } } }),
  });
  const here = rdsHere(null, m.ear, 94.1, sameMhz);
  assert.equal(whatsOn(here), "Other made-up text");
  assert.equal(trafficNow(here), true);
  // another frequency, an ear that sends nothing, no ear: nothing
  assert.equal(rdsHere(null, m.ear, 94.3, sameMhz), null);
  assert.equal(rdsHere(null, earOf({ ear: { ...ear, rds: null } }), 94.1, sameMhz), null);
  assert.equal(rdsHere(null, earStep(m, { t: "stop" }).ear, 94.1, sameMhz), null);
});

test("a kept station on the frequency shows its own, before the ear's", () => {
  const ear = earOf({ ear: { mhz: 94.1, rds: { pi: "C201", ps: "HARBOUR", rt: "From the ear" } } });
  const kept = { pi: "C201", ps: "HARBOUR", rt: "From the kept station", ta: false };
  assert.equal(whatsOn(rdsHere(kept, ear, 94.1, sameMhz)), "From the kept station");
  assert.equal(whatsOn(rdsHere(kept, null, 94.1, sameMhz)), "From the kept station");
  // a kept station that sends nothing leaves the ear's
  assert.equal(whatsOn(rdsHere(null, ear, 94.1, sameMhz)), "From the ear");
});
