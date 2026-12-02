// The header's Read link leads back only to a reading view, whatever was open before.
import assert from "node:assert/strict";
import { test } from "node:test";
import { alertHash, isReading, movedHash, parse, radioAt } from "../src/lib/router.ts";

test("reading views are the live columns, chosen columns, a search, a question and a summary", () => {
  for (const h of ["", "#/", "#/s/a,b", "#/find/storm", "#/ask", "#/summary"])
    assert.equal(isReading(h), true, h);
  assert.deepEqual(parse("#/summary"), { kind: "summary" });
});

test("Radio, Settings and the older links to them are not reading views", () => {
  for (const h of [
    "#/listen",
    "#/add",
    "#/add/air",
    "#/add/internet",
    "#/settings",
    "#/settings/health",
    "#/manage/stations",
    "#/radio/find",
    "#/radio",
  ])
    assert.equal(isReading(h), false, h);
});

test("older links open the page that took their place", () => {
  assert.equal(movedHash("#/radio/kept"), "#/settings/storage");
  assert.equal(movedHash("#/radio/tune"), "#/radio");
  assert.equal(movedHash("#/manage/models"), "#/settings/languages");
  // #/radio was the old Find tab; it is now the Radio page itself, so it stays
  assert.equal(movedHash("#/radio"), null);
  assert.deepEqual(parse("#/radio"), { kind: "radio" });
  // My setup opens from the Radio page and stays where it is
  assert.equal(movedHash("#/radio/setup"), null);
  assert.deepEqual(parse("#/radio/setup"), { kind: "setup" });
  assert.equal(movedHash("#/radio/look"), null); // Look around has its own address
  assert.deepEqual(parse("#/radio/look"), { kind: "radio", look: true });
  assert.equal(isReading("#/radio/look"), false);
  // Radio at a frequency: its own address, with or without a kind of signal
  assert.deepEqual(parse("#/radio/at/145.5125/nfm"), {
    kind: "radio",
    at: { mhz: 145.5125, mode: "nfm" },
  });
  assert.deepEqual(parse("#/radio/at/92.4"), { kind: "radio", at: { mhz: 92.4 } });
  assert.deepEqual(parse("#/radio/at/0.666/am"), { kind: "radio", at: { mhz: 0.666, mode: "am" } });
  assert.deepEqual(parse("#/radio/at/101.5/usb"), { kind: "radio", at: { mhz: 101.5 } }); // a kind it doesn't know
  for (const h of ["#/radio/at/145.5125/nfm", "#/radio/at/92.4", "#/radio/at/101.5/usb"]) {
    assert.equal(movedHash(h), null, h);
    assert.equal(isReading(h), false, h);
  }
  // one that names no frequency Radio could show opens Radio, and its address is put right
  for (const h of [
    "#/radio/at/",
    "#/radio/at/abc",
    "#/radio/at/0",
    "#/radio/at/-5",
    "#/radio/at/1.1234567",
    "#/radio/at/92.4/nfm/x",
  ]) {
    assert.deepEqual(parse(h), { kind: "radio" }, h);
    assert.equal(movedHash(h), "#/radio", h);
  }
  assert.equal(radioAt(145.5125, "nfm"), "#/radio/at/145.5125/nfm");
  assert.equal(radioAt(92.4), "#/radio/at/92.4");
  assert.equal(radioAt(446.00625, "dmr"), "#/radio/at/446.00625"); // a kind Radio doesn't know is left out
  assert.equal(radioAt(118.0000001, null), "#/radio/at/118");
  assert.deepEqual(parse(radioAt(162.025, "nfm")), {
    kind: "radio",
    at: { mhz: 162.025, mode: "nfm" },
  });
  assert.equal(movedHash("#/radio/caught"), null); // so has Caught
  assert.deepEqual(parse("#/radio/caught"), { kind: "radio", caught: true });
  assert.equal(isReading("#/radio/caught"), false);
  assert.equal(movedHash("#/radio/events"), null); // and Events, Caught's map, with Caught beside it
  assert.deepEqual(parse("#/radio/events"), { kind: "radio", caught: true, events: true });
  assert.equal(movedHash("#/listen"), "#/radio"); // Listen became Radio's Hear it
  assert.deepEqual(parse("#/add/internet"), { kind: "internet" });
});

test("every address of the earlier layouts lands where its content went", () => {
  const table = {
    // Find stations: Internet, and Radio's Look around
    "#/add": "#/internet",
    "#/add/": "#/internet",
    "#/add/internet": "#/internet",
    "#/add/internet/address": "#/internet/link", // its field has the focus there
    "#/add/air": "#/radio/look",
    "#/add/anything": "#/internet",
    // the stations' settings: each station's card in Read
    "#/settings/stations": "#/",
    "#/manage/stations": "#/",
    // the first page's tabs
    "#/manage": "#/settings/health",
    "#/manage/": "#/settings/health",
    "#/manage/status": "#/settings/health",
    "#/manage/models": "#/settings/languages",
    "#/manage/alerts": "#/settings/alerts",
    "#/manage/outputs": "#/settings/connections",
    "#/manage/api": "#/settings/connections",
    "#/manage/radio": "#/radio/look",
    "#/manage/anything": "#/settings/health",
    // Listen, the receiver tuned by hand: Radio's Hear it
    "#/listen": "#/radio",
    "#/listen/anything": "#/radio",
    "#/manage/listen": "#/radio",
    "#/radio/tune": "#/radio",
    // the receivers' settings: My setup
    "#/settings/receivers": "#/radio/setup",
    "#/manage/receivers": "#/radio/setup",
    "#/radio/receivers": "#/radio/setup",
    // the Radio pages
    "#/radio/find": "#/radio/look",
    "#/radio/kept": "#/settings/storage",
    "#/radio/anything": "#/radio",
    "#/radio/": "#/radio",
  };
  for (const [old, now] of Object.entries(table)) {
    assert.equal(movedHash(old), now, old);
    assert.equal(movedHash(now), null, `${old} → ${now} is current`); // never moved twice
    assert.deepEqual(parse(old), parse(now), old); // an old link reads as its new page at once
    assert.equal(isReading(old), false, old);
  }
  // current addresses stay, these among them
  for (const h of [
    "",
    "#/",
    "#/s/a",
    "#/find/x",
    "#/ask",
    "#/summary",
    "#/earlier",
    "#/internet",
    "#/internet/link",
    "#/radio",
    "#/radio/setup",
    "#/radio/look",
    "#/radio/caught",
    "#/radio/events",
    "#/radio/at/145.5125/nfm",
    "#/settings",
    "#/settings/alerts",
    "#/settings/languages",
    "#/settings/display",
    "#/settings/storage",
    "#/settings/connections",
    "#/settings/health",
    "#/alert/3",
  ]) {
    assert.equal(movedHash(h), null, h);
  }
  // look-alikes of an earlier area are not it
  for (const h of ["#/added", "#/manager", "#/radios", "#/settingsx"])
    assert.equal(movedHash(h), null, h);
});

test("a link to an alert opens at the column of its first station the page has", () => {
  assert.deepEqual(parse("#/alert/77"), { kind: "alert", id: 77 });
  assert.deepEqual(parse("#/alert/x"), { kind: "live" });
  assert.equal(isReading("#/alert/77"), false); // it moves on to the column at once
  const known = (id) => id === "b" || id === "c";
  assert.equal(alertHash(["b", "c"], known), "#/s/b");
  assert.equal(alertHash(["gone", "c"], known), "#/s/c");
  assert.equal(alertHash(["gone"], known), "#/");
});

test("Earlier is part of Read: the stations read live, or exactly the ones named", () => {
  assert.deepEqual(parse("#/earlier"), { kind: "earlier", ids: [] });
  assert.deepEqual(parse("#/earlier/a,b"), { kind: "earlier", ids: ["a", "b"] });
  assert.deepEqual(parse("#/earlier/a,b,c,d,e"), { kind: "earlier", ids: ["a", "b", "c", "d"] });
  assert.equal(isReading("#/earlier"), true);
  assert.equal(isReading("#/earlier/a"), true);
  assert.equal(movedHash("#/earlier"), null);
});

test("Internet is a place of its own, with Paste a link inside it", () => {
  assert.deepEqual(parse("#/internet"), { kind: "internet" });
  assert.deepEqual(parse("#/internet/link"), { kind: "internet", link: true });
  for (const h of ["#/internet", "#/internet/link"]) {
    assert.equal(isReading(h), false, h);
    assert.equal(movedHash(h), null, h);
  }
  // anything else under it reads as the start, like any unknown address
  assert.deepEqual(parse("#/internet/x"), { kind: "live" });
});

test("#/radio/watch, Find's On the air shown under Radio meanwhile, opens Radio now that Radio watches bands", () => {
  assert.equal(movedHash("#/radio/watch"), "#/radio");
  assert.deepEqual(parse("#/radio/watch"), { kind: "radio" });
  assert.equal(isReading("#/radio/watch"), false);
  assert.deepEqual(parse("#/radio/look"), { kind: "radio", look: true }); // Look around keeps its own
});

test("Help: the guides, one guide, a guide at a section; never a reading view, never moved", () => {
  assert.deepEqual(parse("#/help"), { kind: "help" });
  assert.deepEqual(parse("#/help/"), { kind: "help" });
  assert.deepEqual(parse("#/help/hardware"), { kind: "help", guide: "hardware" });
  assert.deepEqual(parse("#/help/hardware/"), { kind: "help", guide: "hardware" });
  assert.deepEqual(parse("#/help/radio/the-law-where-you-are"), {
    kind: "help",
    guide: "radio",
    section: "the-law-where-you-are",
  });
  assert.deepEqual(parse("#/help/radio/%CE%B5%CE%BB"), {
    kind: "help",
    guide: "radio",
    section: "ελ",
  });
  assert.deepEqual(parse("#/help/radio/%E0%A4%A"), {
    kind: "help",
    guide: "radio",
    section: "%E0%A4%A",
  }); // kept raw
  for (const h of ["#/help", "#/help/hardware", "#/help/radio/looking-around"]) {
    assert.equal(isReading(h), false, h);
    assert.equal(movedHash(h), null, h);
  }
  assert.deepEqual(parse("#/helpers"), { kind: "live" });
});

test("the Mac app's menu: #/find is the search box with nothing typed; #/radio/setup/add is My setup at adding a receiver", () => {
  assert.deepEqual(parse("#/find"), { kind: "find", q: "" });
  assert.equal(isReading("#/find"), true);
  assert.deepEqual(parse("#/radio/setup/add"), { kind: "setup", add: true });
  assert.equal(
    movedHash("#/radio/setup/add"),
    null,
    "an address of its own, never moved elsewhere",
  );
});

test("#/terms is the terms of use read again; the terms guide in Help opens it", () => {
  assert.deepEqual(parse("#/terms"), { kind: "terms" });
  assert.equal(isReading("#/terms"), false);
  assert.equal(movedHash("#/terms"), null, "an address of its own");
  assert.equal(movedHash("#/help/terms"), "#/terms");
  assert.equal(movedHash("#/help/terms/no-warranty-and-limits-of-liability"), "#/terms");
  assert.equal(movedHash("#/help/terms-of-trade"), null, "another guide stays in Help");
  assert.deepEqual(parse("#/termsx"), { kind: "live" });
});

test("#/start is the first run's journey, opened again", () => {
  assert.deepEqual(parse("#/start"), { kind: "start" });
  assert.equal(isReading("#/start"), false);
  assert.equal(movedHash("#/start"), null);
  assert.deepEqual(parse("#/startx"), { kind: "live" });
});

test("each screen that has a section of its own in the guides points at it, not at a neighbour's", async () => {
  const { DESCRIBED, SETTINGS_DESCRIBED } = await import("../src/lib/router.ts");
  assert.equal(DESCRIBED.earlier, "GETTING_STARTED.md#earlier");
  assert.equal(DESCRIBED.setup, "RADIO.md#my-setup");
  assert.deepEqual(
    {
      display: SETTINGS_DESCRIBED.display,
      storage: SETTINGS_DESCRIBED.storage,
      connections: SETTINGS_DESCRIBED.connections,
      health: SETTINGS_DESCRIBED.health,
    },
    {
      display: "GETTING_STARTED.md#display",
      storage: "GETTING_STARTED.md#storage-and-privacy",
      connections: "GETTING_STARTED.md#connections",
      health: "GETTING_STARTED.md#health",
    },
  );
  const pages = Object.entries(SETTINGS_DESCRIBED)
    .filter(([k]) => k !== "about")
    .map(([, v]) => v);
  assert.equal(new Set(pages).size, pages.length, "no two Settings pages share a section");
});
