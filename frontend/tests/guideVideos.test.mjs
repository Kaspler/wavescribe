// The screens' videos on the page (lib/guideVideos.ts): none listed, nothing anywhere; a note's
// slot only for a video on this Mac, never playing by itself, captions on, the token never in an
// address; Help's row and the first start's row from the server's listing alone.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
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

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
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

test("the note's slot: no slot without a video, never plays by itself, captions on, let go when the note goes", () => {
  const fv = src("help/FirstVisit.tsx");
  assert.match(
    fv,
    /\{video && <Slot key=\{screen\} screen=\{screen\} v=\{video\} onGone=\{\(\) => setGone\(screen\)\} \/>\}/,
  );
  assert.match(fv, /\{film \? \(\n\s+<video\s+/, "the film only after the press");
  assert.match(
    fv,
    /<button\s+type="button"\s+className="fv-play"\s+aria-label=\{NOTE_WORDS\.play\(spokenLength\(v\.duration_s\)\)\}/,
  );
  assert.match(
    fv,
    /play: \(length: string\) => `Play the video about this screen, \$\{length\}, with captions`/,
  );
  assert.match(
    fv,
    /<track kind="captions" src=\{film\.vtt\} srcLang="en" label="English" default \/>/,
  );
  assert.match(fv, /for \(const u of made\.current\) URL\.revokeObjectURL\(u\);/);
  assert.match(fv, /const viaToken = hasToken\(\);/);
  assert.match(
    fv,
    /const r = await fetchRead\(fileOf\(screen, ext\)\);/,
    "through a proxy: read with the token, in a header",
  );
  const css = src("help/firstVisit.css");
  assert.match(
    css,
    /@container \(min-width: 600px\) \{\n\s+\.fv-in\.has-video \{\s+display: grid;\s+grid-template-columns: 248px minmax\(0, 1fr\);/,
  );
  assert.match(css, /aspect-ratio: 16 \/ 10/);
});

test("Help's row and the first start's row: only when listed, on their own download, ticked by default", () => {
  const help = src("help/Help.tsx");
  assert.match(help, /\{S\.manage && <VideosRow \/>\}/);
  assert.match(help, /if \(!list\.videos\.length\) return null;/);
  assert.match(
    help,
    /\{list\.removable && !fetching\(list\) && \(/,
    "Remove only a downloaded copy",
  );
  const j = src("journey/Journey.tsx");
  assert.match(j, /const \[videosOn, setVideosOn\] = useState\(true\);/);
  assert.match(j, /function VideosChoice[\s\S]*?if \(!list\.videos\.length\) return null;/);
  assert.match(
    j,
    /if \(total\.ids\.length\) await onDownload\(total\.ids\);\n(?:\s*\/\/[^\n]*\n)+\s+if \(videosMb\)\s+await v1\("POST", "\/api\/v1\/guides\/videos\/download"\)/,
    "their own download, after the models'",
  );
  assert.doesNotMatch(
    src("lib/models.ts"),
    /guides\/videos/,
    "never part of the models' downloads",
  );
});
