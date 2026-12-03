// The Internet place: a directory station's line, what a pasted link is, whether an address is
// kept, and what Hear it can do now.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  formatWords,
  hearState,
  keptAt,
  linkKind,
  trialName,
  rowMeta,
  sameAddress,
} from "../src/shell/internet.ts";
import {
  ADDRESS_LONG,
  ADDRESS_LONG_ADD,
  ADDRESS_MAX,
  TRIAL_NAME_MAX,
  addressLong,
} from "../src/lib/limits.ts";

const names = { es: "Spanish", ca: "Catalan", fr: "French" };
const lang = (t) => names[t] || t;

test("a directory station's line", () => {
  assert.equal(
    rowMeta(
      {
        name: "Radio Mundo",
        url: "x",
        country: "Spain",
        languages: ["es", "ca", "fr"],
        codec: "mp3",
        bitrate_kbps: 128,
      },
      lang,
    ),
    "Spain · Spanish, Catalan · MP3, 128 kbit/s",
  );
  assert.equal(rowMeta({ name: "x", url: "x", countrycode: "PT", hls: true }, lang), "PT · HLS");
  assert.equal(rowMeta({ name: "x", url: "x" }, lang), "");
  assert.equal(formatWords("aac", 0, false), "AAC");
  assert.equal(formatWords("aac", 64, true), "AAC, 64 kbit/s · HLS");
});

test("a pasted link tells itself apart", () => {
  assert.equal(linkKind("https://radio.example/live.mp3"), "address");
  // as long as /api/v1 takes an address, and one character more
  const at = (n) => `https://radio.example/${"a".repeat(n - "https://radio.example/".length)}`;
  assert.equal(linkKind(at(ADDRESS_MAX)), "address");
  assert.equal(linkKind(at(ADDRESS_MAX + 1)), "long");
  assert.equal(linkKind(`${at(ADDRESS_MAX + 1)}.m3u`), "long");
  // said in one sentence wherever it would be sent: pasted, Hear in the directory, Keep's check
  assert.equal(addressLong(at(ADDRESS_MAX)), null);
  assert.equal(addressLong(at(ADDRESS_MAX + 1)), ADDRESS_LONG);
  assert.match(ADDRESS_LONG, /longer than 2,000 characters/);
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  assert.match(
    src("shell/InternetPage.tsx"),
    /setRes\(\{ kind: "trouble", text: ADDRESS_LONG \}\)/,
  );
  assert.match(
    src("shell/InternetPage.tsx"),
    /const long = addressLong\(url\);\s+if \(long\) \{\s+H\.error\[url\] = long;/,
  );
  assert.match(
    src("shell/KeepDialog.tsx"),
    /else if \(addressLong\(url\)\) setTrouble\(\{ text: ADDRESS_LONG_ADD, anyway: known \}\);/,
  );
  // Add offers to add it anyway, and a station's own link has no bound: it plays once added
  assert.match(ADDRESS_LONG_ADD, /more than Wavescribe checks\. .*, or add it anyway\.$/);
  assert.doesNotMatch(ADDRESS_LONG_ADD, /plays/);
  assert.equal(linkKind("https://radio.example/live/index.m3u8"), "address");
  assert.equal(linkKind("https://radio.example/stations.m3u"), "playlist");
  assert.equal(linkKind("http://radio.example/listen.pls?id=4"), "playlist");
  assert.equal(
    linkKind("#EXTM3U\n#EXTINF:-1,Radio Mundo\nhttps://radio.example/live.mp3\n"),
    "text",
  );
  assert.equal(linkKind("[playlist]\nFile1=https://radio.example/live.mp3"), "text");
  assert.equal(linkKind("radio mundo"), "bad");
  assert.equal(linkKind("ftp://radio.example/a.mp3"), "bad");
  assert.equal(linkKind("  "), "bad");
});

test("the same stream, however the address is written", () => {
  assert.equal(
    sameAddress("https://Radio.Example/live.mp3", "https://radio.example/live.mp3/"),
    true,
  );
  assert.equal(
    sameAddress("https://radio.example/Live.mp3", "https://radio.example/live.mp3"),
    false,
  );
  assert.equal(sameAddress(null, "https://radio.example/"), false);
  const kept = [
    { id: "mundo", name: "Radio Mundo", stream: "https://radio.example/live.mp3" },
    { id: "coast", name: "Coast", stream_hls: "https://coast.example/a.m3u8", disabled: true },
  ];
  assert.equal(keptAt("https://radio.example/live.mp3", kept).id, "mundo");
  assert.equal(keptAt("https://coast.example/a.m3u8", kept).disabled, true);
  assert.equal(keptAt("https://other.example/", kept), null);
});

test("Hear it: hear, wait while it starts, stop", () => {
  assert.deepEqual(hearState(null, false, false), { act: "hear", why: null });
  assert.deepEqual(hearState(null, false, true), { act: "trying", why: null });
  assert.deepEqual(hearState({ state: "starting" }, true, false), { act: "trying", why: null });
  assert.deepEqual(hearState({ state: "playing" }, true, false), { act: "stop", why: null });
  // Playing somewhere else now: this one can be heard again.
  assert.deepEqual(hearState({ state: "playing" }, false, false), { act: "hear", why: null });
});

test("Hear it says why it stopped, in the server's words", () => {
  assert.equal(
    hearState(
      { state: "stopped", stopped: "failed", error: "The address answered 404." },
      false,
      false,
    ).why,
    "The address answered 404.",
  );
  assert.equal(
    hearState({ state: "stopped", stopped: "ended", error: null }, false, false).why,
    "The station stopped sending sound.",
  );
  assert.match(
    hearState({ state: "stopped", stopped: "paused" }, false, false).why,
    /^Listening is paused/,
  );
  // Nobody listened, or another took its place: nothing to say.
  assert.equal(hearState({ state: "stopped", stopped: "unheard" }, false, false).why, null);
  assert.equal(hearState({ state: "stopped", stopped: "replaced" }, false, false).why, null);
});

test("a station heard before keeping it is named as the server takes a name: spaces single, 120 at most", () => {
  assert.equal(trialName("  Radio   Valley \n FM "), "Radio Valley FM");
  const long = "Ráđio ".repeat(30); // longer than the server takes, with letters past ASCII
  const named = trialName(long);
  assert.equal(Array.from(named).length, TRIAL_NAME_MAX);
  assert.ok(long.replace(/\s+/g, " ").startsWith(named));
  assert.equal(trialName(""), "");
});
