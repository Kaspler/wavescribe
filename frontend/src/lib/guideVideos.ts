// The screens' short videos (GET /api/manage/guides/videos; src/wavescribe/guide_videos.py): the
// ones this version lists, which are on this Mac, and the one download that gets the rest. The
// server decides everything: whether each is installed, and whether it still matches its screen
// (`current`); the page compares nothing. With none listed (no set ships yet) there is no slot,
// no row and nothing to offer anywhere. The files come from this Mac only, under /api/.
import { type DownloadJob, progressText } from "./models";
import { emit } from "./store";

export interface GuideVideo {
  screen: string;
  duration_s: number;
  size_mb: number;
  installed: boolean;
  where: "shipped" | "downloaded" | null;
  made_on: string | null;
  current: boolean;
}

export interface GuideVideos {
  source: string | null;
  licence: string | null;
  licence_url: string | null;
  made_on: string | null;
  total_mb: number;
  left_mb: number;
  removable: boolean;
  download: DownloadJob | null;
  videos: GuideVideo[];
}

export const NO_VIDEOS: GuideVideos = {
  source: null,
  licence: null,
  licence_url: null,
  made_on: null,
  total_mb: 0,
  left_mb: 0,
  removable: false,
  download: null,
  videos: [],
};

/** The listing as the page last read it; empty until read, and when it can't be. */
export const VIDEOS: { list: GuideVideos } = { list: NO_VIDEOS };

/** A listing as the server gives it, with anything missing read as nothing listed. */
export function normal(v: unknown): GuideVideos {
  if (!v || typeof v !== "object") return NO_VIDEOS;
  const o = v as Partial<GuideVideos>;
  return {
    ...NO_VIDEOS,
    ...o,
    videos: Array.isArray(o.videos) ? o.videos : [],
    download: o.download ?? null,
  };
}

/** The video a screen's note shows: only one on this Mac. */
export const playable = (list: GuideVideos, screen: string): GuideVideo | null =>
  list.videos.find((v) => v.screen === screen && v.installed) ?? null;

/** A file of a screen's video, from this Mac: the film, its captions or its still. */
export const fileOf = (screen: string, ext: "mp4" | "vtt" | "jpg") =>
  `/api/guides/video/${encodeURIComponent(screen)}.${ext}`;

/** 0:38, 1:05: the length as the slot shows it. */
export function lengthWords(s: number): string {
  const t = Math.max(0, Math.round(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

/** 38 seconds, 1 minute 5 seconds: the length as a screen reader says it. */
export function spokenLength(s: number): string {
  const t = Math.max(1, Math.round(s));
  const m = Math.floor(t / 60),
    r = t % 60;
  const part = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  return m
    ? r
      ? `${part(m, "minute")} ${part(r, "second")}`
      : part(m, "minute")
    : part(r, "second");
}

/** Whether the set's download is under way (as a model download's job). */
export const fetching = (list: GuideVideos) =>
  list.download?.state === "running" || list.download?.state === "stopping";

/** What is left to download for the set: nothing while it downloads or when every one is here. */
export const toGet = (list: GuideVideos) =>
  list.videos.length && !fetching(list) && list.left_mb > 0 ? list.left_mb : 0;

/** 46 MB, 1.2 GB: a size in megabytes, its number and unit kept on one line. */
export const mbWords = (mb: number) =>
  mb >= 1000 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.max(1, Math.round(mb))} MB`;

/** Help's row for the set: what it says, and the one action it offers beside Remove. */
export function setWords(list: GuideVideos): {
  line: string;
  sub: string;
  act: "download" | "stop" | null;
  again: boolean;
} {
  const n = list.videos.length;
  const here = list.videos.filter((v) => v.installed).length;
  const job = list.download;
  if (fetching(list))
    return {
      line: "Videos: downloading",
      sub: progressText(job!).join(" · "),
      act: "stop",
      again: false,
    };
  const failed = job?.state === "failed";
  if (list.left_mb > 0) {
    const from = list.source ? `, from ${list.source}` : "";
    return here === 0
      ? {
          line: failed ? "Videos: the download stopped" : "Videos: not downloaded",
          sub: `${n} short videos, one per note, ${mbWords(list.total_mb)}${from}. The notes work without them.`,
          act: "download",
          again: failed,
        }
      : {
          line: `Videos: ${here} of ${n} on this Mac`,
          sub: `${mbWords(list.left_mb)} to download for the rest. The notes work without them.`,
          act: "download",
          again: failed,
        };
  }
  const old = list.videos.filter((v) => v.installed && !v.current).length;
  const stale = old
    ? ` ${old === 1 ? "One was" : `${old} were`} recorded on an earlier version of its screen.`
    : "";
  return {
    line: `Videos: all ${n} on this Mac`,
    sub:
      (list.removable ? `${mbWords(list.total_mb)} downloaded.` : "They come with this version.") +
      stale,
    act: null,
    again: false,
  };
}

let asked: Promise<void> | null = null;

/** Reads the listing once (or again with `again`), quietly: one that can't be read lists nothing. */
export function loadVideos(read: () => Promise<unknown>, again = false): Promise<void> {
  if (asked && !again) return asked;
  asked = read()
    .then((v) => {
      VIDEOS.list = normal(v);
    })
    .catch(() => {})
    .finally(() => emit("videos"));
  return asked;
}

/** Keeps a listing an action answered with (each of them answers with the listing). */
export function keepVideos(v: unknown) {
  VIDEOS.list = normal(v);
  emit("videos");
}
