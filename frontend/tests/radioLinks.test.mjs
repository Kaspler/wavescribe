// Links between Radio and Read: "Read this moment" from a catch, "Read from" a kept station's
// hours on Events, and "Show on the dial" from a line in Read (Radio at its frequency and, within
// the last week, Events around its moment, marked). Nothing sounds, no receiver moves. Made-up
// stations, frequencies and times only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const L = await import("../src/radio/links.ts");
const { K, rulesWith } = await import("./kindTable.mjs");
const RULES = rulesWith();
const R = await import("../src/lib/router.ts");
const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const NOW = 1_800_000_000;

test("a link to the dial can carry its moment, and reads back the same", () => {
  assert.equal(R.radioAt(92.4, "wfm", NOW - 600), `#/radio/at/92.4/wfm/${NOW - 600}`);
  assert.equal(R.radioAt(145.5125, null, NOW + 0.7), `#/radio/at/145.5125/${NOW}`);
  assert.equal(R.radioAt(92.4), "#/radio/at/92.4"); // as before
  assert.deepEqual(R.parse(`#/radio/at/92.4/wfm/${NOW}`), {
    kind: "radio",
    at: { mhz: 92.4, mode: "wfm", t: NOW },
  });
  assert.deepEqual(R.parse(`#/radio/at/145.5125/${NOW}`), {
    kind: "radio",
    at: { mhz: 145.5125, t: NOW },
  });
  assert.deepEqual(R.parse(`#/radio/at/101.5/usb/${NOW}`), {
    kind: "radio",
    at: { mhz: 101.5, t: NOW },
  }); // a kind it doesn't know
  assert.deepEqual(R.parse("#/radio/at/92.4/wfm"), {
    kind: "radio",
    at: { mhz: 92.4, mode: "wfm" },
  });
});

test("Show on the dial for a line in Read: its frequency and moment; none for a stream's line", () => {
  assert.equal(R.dialHash({ freq_hz: 145_512_500, t_start: NOW }), `#/radio/at/145.5125/${NOW}`);
  assert.equal(R.dialHash({ freq_hz: 92_400_000, t_start: null }), "#/radio/at/92.4");
  assert.equal(R.dialHash({ freq_hz: null, t_start: NOW }), null);
  assert.equal(R.dialHash({ t_start: NOW }), null);
});

test("Read this moment for a catch: its station's column where kept, else Caught on the air for a kind it shows now", () => {
  const said = [
    { id: 7, t: NOW, language: "en", text: "  " },
    { id: 8, t: NOW + 3, language: "en", text: "Calling the valley" },
  ];
  const kept = (id) => id === "valley-watch";
  assert.deepEqual(
    L.catchLine({ station: "valley-watch", privacy: "amateur", utterances: said }, kept, RULES),
    { feed: "valley-watch", id: 8 },
  );
  assert.deepEqual(
    L.catchLine({ station: "look-1", privacy: "utility", utterances: said }, kept, RULES),
    { feed: "caught.air", id: 8 },
  );
  // nothing written down: no link
  assert.equal(
    L.catchLine(
      {
        station: "look-1",
        privacy: "amateur",
        utterances: [{ id: 7, t: NOW, language: "en", text: "" }],
      },
      kept,
      RULES,
    ),
    null,
  );
  // a kind Caught on the air doesn't show now (walkie-talkies while their words aren't kept,
  // digital radio): no link that would lead nowhere
  assert.equal(
    L.catchLine({ station: "look-1", privacy: "private", utterances: said }, kept, RULES),
    null,
  );
  assert.equal(
    L.catchLine({ station: "look-1", privacy: "digital", utterances: said }, kept, RULES),
    null,
  );
  const more = structuredClone(RULES);
  more.private.offers.caught = { now: true, after: "keep_more", fact: null };
  assert.deepEqual(
    L.catchLine({ station: "look-1", privacy: "private", utterances: said }, kept, more),
    { feed: "caught.air", id: 8 },
  );
  assert.equal(K.defaults.private.offers.caught.after, "keep_more");
});

test("Read from a moment: the nearest line with words", () => {
  const lines = [
    { id: 1, t_start: NOW - 300, text: "Earlier" },
    { id: 2, t_start: NOW - 10, text: "" },
    { id: null, t_start: NOW, text: "Not stored" },
    { id: 3, t_start: NOW + 40, text: "Later" },
  ];
  assert.equal(L.nearestLine(lines, NOW).id, 3);
  assert.equal(L.nearestLine(lines, NOW - 200).id, 1);
  assert.equal(L.nearestLine([], NOW), null);
});

test("the range of Events that holds a moment; none older than a week", () => {
  assert.equal(L.rangeFor(NOW - 600, NOW), 1);
  assert.equal(L.rangeFor(NOW - 3 * 3600, NOW), 24);
  assert.equal(L.rangeFor(NOW - 3 * 86400, NOW), 168);
  assert.equal(L.rangeFor(NOW - 8 * 86400, NOW), null);
  assert.equal(L.rangeFor(NOW + 3600, NOW), null);
});

test("arriving with a moment opens Events at that range, marked; the address gives way to Events", () => {
  const screen = src("radio/Screen.tsx");
  const arrive = screen.slice(
    screen.indexOf("const at = useArrival(hash, !!v, (a) => {"),
    screen.indexOf("\n  });", screen.indexOf("const at = useArrival(hash, !!v, (a) => {")),
  );
  assert.match(arrive, /const h = a\.t \? rangeFor\(a\.t, Date\.now\(\) \/ 1000\) : null;/);
  assert.match(arrive, /setMode\("events"\);\s*caught\.setHours\(h\);\s*setMoment\(a\.t!\);/);
  assert.doesNotMatch(arrive, /\.hear\(|\.retune\(|moveReceiver|send\(/);
  assert.match(screen, /at\.leave\([^;]*,\s+mode === "events" \? EVENTS_HASH : RADIO_HASH,?\s*\);/);
  assert.match(screen, /moment=\{moment\}/);
  // a frequency without its moment still opens Signal
  assert.match(
    screen,
    /hash\.startsWith\("#\/radio\/at\/"\) && !atMoment\(hash\)\)\s*\)\s+setMode\("signal"\)/,
  );
  const ev = src("radio/Events.tsx");
  assert.match(ev, /\{whenLabel\(moment!\)\}, from Read/);
});

test("Show on the dial in a line's menu in Read, for a line heard on the radio", () => {
  const col = readFileSync(new URL("../src/reading/Column.tsx", import.meta.url), "utf8");
  assert.match(col, /const dial = dialHash\(u\);/);
  assert.match(
    col,
    /\{dial &&\s+\(?\s*<MenuItem\s+onSelect=\{then\(\(\) => \{\s+location\.hash = dial;\s+\}\)\}\s*>\s*Show on the dial\s*<\/MenuItem>\s*\)?\s*\}/,
  );
  // after Play from here, before the copies
  assert.ok(
    col.search(/>\s*Show on the dial\s*</) > col.search(/>\s*Play from here\s*</) &&
      col.search(/>\s*Show on the dial\s*</) < col.search(/>\s*Copy the line\s*</),
  );
});

test("Read this moment on a Caught entry, Read from on a kept station's hours: Read's own hook, no sound", () => {
  const list = src("radio/CaughtList.tsx");
  assert.match(list, /const line = catchLine\(c, \(id\) => !!S\.byId\[id\], S\.kindRules\);/);
  assert.match(
    list,
    /onClick=\{\(\) => goToLine\(line\.feed, line\.id\)\}\s*>\s*Read this moment\s*<\/button>/,
  );
  const ev = src("radio/Events.tsx");
  assert.match(
    ev,
    /onClick=\{\(\) => readFrom\(e\.station!, e\.t\)\}>\s*Read from \{whenLabel\(e\.t\)\}/,
  );
  const fn = ev.slice(
    ev.indexOf("async function readFrom"),
    ev.indexOf("/** The card for an alert"),
  );
  assert.match(fn, /\/api\/history\?station=\$\{encodeURIComponent\(station\)\}&at=/);
  assert.match(fn, /return goToLine\(station, u\.id\);/);
  assert.doesNotMatch(fn, /play|hear|retune/i);
});
