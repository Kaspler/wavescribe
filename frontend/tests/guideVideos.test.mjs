// The screens' videos on the page (lib/guideVideos.ts): none listed, nothing anywhere; a note's
// slot only for a video on this Mac, never playing by itself, the token never in an address;
// Help's row from the server's listing alone; the first start's download of them its own.
import assert from "node:assert/strict";
import { test } from "node:test";
import { elements, hasClass, page, render } from "./render.mjs";
import {
  NO_VIDEOS,
  fileOf,
  lengthWords,
  mbWords,
  normal,
  playable,
  setWords,
  spokenLength,
  toGet,
} from "../src/lib/guideVideos.ts";
import { downloadsNext } from "../src/journey/words.ts";

const video = (screen, o = {}) => ({
  screen,
  duration_s: 38,
  size_mb: 2,
  installed: true,
  where: "downloaded",
  made_on: "0.1.0",
  current: true,
  ...o,
});
const set = (o = {}) =>
  normal({
    ...NO_VIDEOS,
    source: "the project",
    licence: "CC-BY-4.0",
    total_mb: 46,
    left_mb: 0,
    removable: true,
    videos: [video("storage"), video("health")],
    ...o,
  });

test("a listing read as nothing when it isn't one, and a note's video only when it is on this Mac", () => {
  assert.deepEqual(normal(null), NO_VIDEOS);
  assert.deepEqual(normal({ videos: "x" }).videos, []);
  assert.equal(playable(set(), "storage")?.screen, "storage");
  assert.equal(
    playable(set({ videos: [video("storage", { installed: false })] }), "storage"),
    null,
  );
  assert.equal(playable(set(), "radio"), null);
  assert.equal(playable(NO_VIDEOS, "storage"), null, "none listed: no slot");
  assert.equal(fileOf("storage", "mp4"), "/api/guides/video/storage.mp4");
  assert.doesNotMatch(fileOf("storage", "vtt"), /token|ticket|\?/, "never a token in the address");
});

test("the length as shown and as said", () => {
  assert.equal(lengthWords(38), "0:38");
  assert.equal(lengthWords(65), "1:05");
  assert.equal(spokenLength(38), "38 seconds");
  assert.equal(spokenLength(60), "1 minute");
  assert.equal(spokenLength(61), "1 minute 1 second");
  assert.equal(mbWords(3000), "3.0 GB", "decimal, as the server counts them");
  assert.equal(mbWords(46), "46 MB");
});

test("Help's row: not downloaded, part here, downloading, stopped, all here, shipped, recorded earlier", () => {
  const none = set({
    left_mb: 46,
    removable: false,
    videos: [
      video("storage", { installed: false, where: null }),
      video("health", { installed: false, where: null }),
    ],
  });
  assert.deepEqual(setWords(none), {
    line: "Videos: not downloaded",
    sub: "2 short videos, one per note, 46 MB, from the project. The notes work without them.",
    act: "download",
    again: false,
  });
  assert.equal(toGet(none), 46);
  const part = set({
    left_mb: 20,
    videos: [video("storage"), video("health", { installed: false, where: null })],
  });
  assert.equal(setWords(part).line, "Videos: 1 of 2 on this Mac");
  const running = set({
    left_mb: 20,
    download: {
      model: "guide-videos",
      state: "running",
      bytes: 1e6,
      total_bytes: 2e7,
      speed: null,
    },
  });
  assert.equal(setWords(running).act, "stop");
  assert.equal(toGet(running), 0, "never started twice");
  const failed = set({
    left_mb: 46,
    removable: false,
    videos: none.videos,
    download: { model: "guide-videos", state: "failed", error: "The connection dropped." },
  });
  assert.equal(setWords(failed).line, "Videos: the download stopped");
  assert.equal(setWords(failed).again, true);
  assert.equal(setWords(set()).line, "Videos: all 2 on this Mac");
  assert.equal(setWords(set()).sub, "46 MB downloaded.");
  assert.equal(setWords(set({ removable: false })).sub, "They come with this version.");
  assert.match(
    setWords(set({ videos: [video("storage", { current: false }), video("health")] })).sub,
    /One was recorded on an earlier version of its screen\.$/,
  );
});

test("the first start counts ticked videos toward the room and the button, and nothing else", () => {
  assert.equal(downloadsNext({ gb: 0, ids: [] }, 10, false).label, "Continue without downloads");
  assert.equal(downloadsNext({ gb: 0, ids: [] }, 10, false, 0.05).label, "Download and continue");
  assert.equal(downloadsNext({ gb: 1, ids: ["m"] }, 1.02, false, 0.05).label, "Not enough room");
  assert.equal(downloadsNext({ gb: 1, ids: ["m"] }, 1.02, false).label, "Download and continue");
});

test("the note's slot: only for a video on this Mac, never playing by itself, its length said", async (t) => {
  const { VIDEOS } = await import("../src/lib/guideVideos.ts");
  const { NOTE } = await import("../src/lib/firstVisit.ts");
  const { keepToken } = await import("../src/lib/auth.ts");
  const { FirstVisit } = await page("help/FirstVisit.tsx");
  const was = { list: VIDEOS.list, open: NOTE.open };
  t.after(() => {
    VIDEOS.list = was.list;
    NOTE.open = was.open;
    keepToken(null);
  });
  NOTE.open = "storage"; // opened from Help: it shows whatever was seen before
  const draw = (list) => {
    VIDEOS.list = list;
    return render(FirstVisit, { screen: "storage" });
  };
  const slot = draw(set());
  assert.equal(elements(slot, "div").filter((d) => hasClass(d, "fv-slot")).length, 1);
  assert.ok(elements(slot, "div").some((d) => hasClass(d, "fv-in") && hasClass(d, "has-video")));
  assert.deepEqual(elements(slot, "video"), [], "nothing plays until pressed");
  const play = elements(slot, "button").find((b) => hasClass(b, "fv-play"));
  assert.ok(play["aria-label"].includes(spokenLength(38)), "the length as said");
  assert.deepEqual(
    elements(slot, "img").map((i) => i.src),
    [fileOf("storage", "jpg")],
  );
  for (const list of [
    set({ videos: [video("health")] }),
    set({ videos: [video("storage", { installed: false })] }),
  ]) {
    const none = draw(list);
    assert.deepEqual(
      elements(none, "div").filter((d) => hasClass(d, "fv-slot")),
      [],
      "no slot without one",
    );
    assert.ok(!elements(none, "div").some((d) => hasClass(d, "has-video")));
  }
  keepToken("tok-123");
  const viaToken = draw(set());
  assert.deepEqual(elements(viaToken, "img"), [], "through a proxy, the still waits to be read");
  assert.ok(!viaToken.includes("tok-123"), "the token never in an address");
});

test("Help's row: only when listed, and Remove only for a downloaded copy not being fetched", async (t) => {
  const { VIDEOS } = await import("../src/lib/guideVideos.ts");
  const { VideosRow } = await page("help/Help.tsx");
  const was = VIDEOS.list;
  t.after(() => {
    VIDEOS.list = was;
  });
  const buttons = (list) => {
    VIDEOS.list = list;
    return elements(render(VideosRow), "button").length;
  };
  assert.equal(buttons(set({ videos: [] })), 0);
  assert.equal(render(VideosRow), "", "none listed, no row");
  assert.equal(buttons(set()) - buttons(set({ removable: false })), 1, "Remove for a copy");
  assert.equal(
    buttons(set({ download: { state: "running", percent: 10 } })),
    buttons(set({ download: { state: "running", percent: 10 }, removable: false })),
    "never while it is being fetched",
  );
});

test("the first start's videos are their own download, after the models', and never stop it", async (t) => {
  const { downloadAll } = await import("../src/journey/state.ts");
  const sent = [];
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  let answer = () => new Response(JSON.stringify(NO_VIDEOS), { status: 200 });
  globalThis.fetch = async (url, init) => {
    sent.push(`${init.method} ${url}`);
    return answer();
  };
  const models = async (ids) => void sent.push(`models ${ids.join(" ")}`);
  assert.equal(await downloadAll(["m1", "m2"], true, models), null);
  assert.deepEqual(sent, ["models m1 m2", "POST /api/v1/guides/videos/download"]);
  sent.length = 0;
  await downloadAll(["m1"], false, models);
  assert.deepEqual(sent, ["models m1"], "unticked: the models only");
  sent.length = 0;
  await downloadAll([], true, models);
  assert.deepEqual(sent, ["POST /api/v1/guides/videos/download"], "the videos alone");
  // As /api/v1 refuses it (web/v1/table.py): 409 with its code. Only the terms wait for the terms.
  answer = () =>
    new Response(JSON.stringify({ error: "No room.", code: "no_room" }), { status: 409 });
  assert.equal(await downloadAll([], true, models), "No room.", "a refusal is said, in its words");
  answer = () => new Response(JSON.stringify({ code: "terms", error: "Terms." }), { status: 409 });
  await assert.rejects(downloadAll([], true, models), "refused for the terms, the step stays");
});
