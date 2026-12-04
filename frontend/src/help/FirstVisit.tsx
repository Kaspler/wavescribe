// A screen's first-visit note: what the screen is for, in three lines, the first time it opens
// (help/notes.ts says it; lib/firstVisit.ts decides when). It sits in the page's flow, where
// the screen places it, never over the page: no backdrop, no steps, no focus taken, no sound. Not
// now and Don't show again weigh the same; Read the guide opens its part of the guides. After
// Don't show again, one line in its place says how to turn the notes off everywhere, for the rest
// of the visit. The header's ? (About this screen) and Help open it again whatever was chosen.
// Where the screen's video is on this Mac (lib/guideVideos.ts), its still sits left of the text on
// a wide note and above it on a narrow one; it never plays by itself, and plays in place, with
// captions on, only when pressed. Without one there is no slot and nothing in its place. Behind a
// proxy (the page holds a token, lib/auth.ts) the files are read with it and played from this
// browser's memory, never with the token in their address; revoked when the note goes.
import { useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icon";
import { Button, cx } from "../components/ui";
import {
  VIDEOS,
  type GuideVideo,
  fileOf,
  lengthWords,
  loadVideos,
  playable,
  spokenLength,
} from "../lib/guideVideos";
import { fetchRead, hasToken } from "../lib/auth";
import { v1 } from "../lib/http";
import {
  NOTE,
  VISIT,
  afterNever,
  afterNotNow,
  afterShown,
  keepNotes,
  notes,
  showsItself,
} from "../lib/firstVisit";
import { emit, useTopics } from "../lib/store";
import { NOTES, lineParts } from "./notes";
import { helpHash } from "./links";
import { split } from "./screens";
import "./firstVisit.css";

export const NOTE_WORDS = {
  eyebrow: "About this screen",
  notNow: "Not now",
  never: "Don't show again",
  guide: "Read the guide",
  hiddenHere: "Hidden on this screen. To turn off the notes on every screen:",
  hiddenWhere: "Help → Notes on each screen",
  play: (length: string) => `Play the video about this screen, ${length}, with captions`,
  film: "The video about this screen",
  stale: "Recorded on an earlier version of this screen.",
};

/** How long a note stands on screen before it counts as seen. */
export const SEEN_AFTER_MS = 1500;

/** A guide reference ("RADIO.md#my-setup") as the address that opens it in Help. */
export const guideHref = (doc: string) => {
  const { guide, section } = split(doc);
  return helpHash(guide, section || undefined);
};

/** `away`: the screen is now busy with something else (Radio, once something is selected), so
 * the note gives way, as Not now. */
export function FirstVisit({
  screen,
  away = false,
  className,
}: {
  screen: string;
  away?: boolean;
  className?: string;
}) {
  useTopics("notes", "videos");
  const ref = useRef<HTMLElement>(null);
  const note = NOTES[screen];
  const opened = NOTE.open === screen;
  const shows = !!note && (opened || showsItself(notes(), screen, VISIT, note.after));
  const itself = shows && !opened;
  // The videos' listing, read once a note shows: none listed, no slot.
  useEffect(() => {
    if (shows) loadVideos(() => v1("GET", "/api/v1/guides/videos"));
  }, [shows]);
  // A file the proxy refused: no video for this screen in this visit.
  const [gone, setGone] = useState<string | null>(null);
  const video = shows && gone !== screen ? playable(VIDEOS.list, screen) : null;
  useEffect(() => {
    if (!itself) return;
    // Seen once it has stood a moment, not when the page only passes through this screen on its
    // way to another (opening at Read, then straight to the terms or the first start).
    const t = setTimeout(() => keepNotes(afterShown(notes(), screen, VISIT)), SEEN_AFTER_MS);
    return () => clearTimeout(t);
  }, [itself, screen]);
  const close = (how: "later" | "never", focus = true) => {
    keepNotes((how === "later" ? afterNotNow : afterNever)(notes(), screen, VISIT));
    if (NOTE.open === screen) NOTE.open = null;
    NOTE.hidden = how === "never" ? screen : NOTE.hidden === screen ? null : NOTE.hidden;
    // The keyboard lands at the start of the screen, not lost where the note was.
    const main = focus
      ? (ref.current?.closest<HTMLElement>("main, #main") ?? document.getElementById("main"))
      : null;
    emit("notes");
    if (main) {
      requestAnimationFrame(() => {
        const h = main.querySelector<HTMLElement>("h1, h2") ?? main;
        if (h.tabIndex < 0 && !h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1");
        h.focus({ preventScroll: true });
      });
    }
  };
  useEffect(() => {
    if (away && shows) close("later", false);
    // only when the screen turns to something else
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [away]);
  if (!note) return null;
  if (!shows) {
    if (NOTE.hidden !== screen) return null;
    return (
      <p className={cx("fv-hidden", className)} role="status">
        {NOTE_WORDS.hiddenHere}{" "}
        <a
          href="#/help"
          onClick={() => {
            NOTE.toNotes = true;
          }}
        >
          {NOTE_WORDS.hiddenWhere}
        </a>
        .
      </p>
    );
  }
  return (
    <section
      ref={ref}
      className={cx("fv", className)}
      role="note"
      aria-label={`${NOTE_WORDS.eyebrow}: ${note.title}`}
    >
      <div className={cx("fv-in", video && "has-video")}>
        {video && <Slot key={screen} screen={screen} v={video} onGone={() => setGone(screen)} />}
        <div className="fv-text">
          <p className="fv-eye">{NOTE_WORDS.eyebrow}</p>
          <p className="fv-title">{note.title}</p>
          <div className="fv-lines">
            {note.lines.map((l, i) => (
              <p key={i}>
                {lineParts(l).map((p, j) =>
                  p.label ? (
                    <b key={j}>{p.text}</b>
                  ) : p.example ? (
                    <em key={j}>{p.text}</em>
                  ) : (
                    p.text
                  ),
                )}
              </p>
            ))}
          </div>
          <div className="fv-acts">
            <Button variant="ghost" size="sm" onClick={() => close("later")}>
              {NOTE_WORDS.notNow}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => close("never")}>
              {NOTE_WORDS.never}
            </Button>
            <span className="fv-sp" />
            <a className="fv-guide" href={guideHref(note.guide)}>
              {NOTE_WORDS.guide}
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}

/** The screen's video: its still, a play button, its length and CC, until pressed; then the film
 * in place with its controls and captions on, sound only from that press. On this Mac and the
 * local network, the files' own addresses (the server answers byte ranges, so it seeks). Behind
 * a proxy, each file read with the token and played from memory: the still while the note shows,
 * the film and captions once pressed, all let go when the note closes or the screen changes. */
export function Slot({ screen, v, onGone }: { screen: string; v: GuideVideo; onGone: () => void }) {
  const viaToken = hasToken();
  const [still, setStill] = useState<string | null>(viaToken ? null : fileOf(screen, "jpg"));
  const [film, setFilm] = useState<{ mp4: string; vtt: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const el = useRef<HTMLVideoElement>(null);
  const made = useRef<string[]>([]);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      for (const u of made.current) URL.revokeObjectURL(u);
      made.current = [];
    };
  }, []);
  /** One file read with the token, as an address in this browser's memory. */
  const kept = async (ext: "mp4" | "vtt" | "jpg") => {
    const r = await fetchRead(fileOf(screen, ext));
    if (!r.ok) throw new Error(`${ext}: ${r.status}`); // a refused token already went to the token screen
    const u = URL.createObjectURL(await r.blob());
    if (!live.current) {
      URL.revokeObjectURL(u);
      throw new Error("closed");
    }
    made.current.push(u);
    return u;
  };
  useEffect(() => {
    if (viaToken)
      kept("jpg")
        .then(setStill)
        .catch(() => {
          if (live.current) onGone();
        });
    // once per slot: a new screen is a new slot
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const play = async () => {
    if (!viaToken) return setFilm({ mp4: fileOf(screen, "mp4"), vtt: fileOf(screen, "vtt") });
    setBusy(true);
    try {
      const [mp4, vtt] = await Promise.all([kept("mp4"), kept("vtt")]);
      if (live.current) setFilm({ mp4, vtt });
    } catch {
      if (live.current) onGone();
    } finally {
      if (live.current) setBusy(false);
    }
  };
  // The keyboard stays with what was pressed: the film that took the button's place.
  useEffect(() => {
    if (film) el.current?.focus();
  }, [film]);
  return (
    <div className="fv-slot">
      {film ? (
        <video
          ref={el}
          className="fv-film"
          controls
          autoPlay
          playsInline
          preload="metadata"
          poster={still ?? undefined}
          src={film.mp4}
          aria-label={NOTE_WORDS.film}
        >
          <track kind="captions" src={film.vtt} srcLang="en" label="English" default />
        </video>
      ) : (
        <button
          type="button"
          className="fv-play"
          aria-label={NOTE_WORDS.play(spokenLength(v.duration_s))}
          aria-busy={busy || undefined}
          onClick={play}
        >
          {still && <img src={still} alt="" />}
          <span className="fv-play-btn" aria-hidden="true">
            <Icon name="play" />
          </span>
          <span className="fv-play-cc" aria-hidden="true">
            CC
          </span>
          <span className="fv-play-len" aria-hidden="true">
            {lengthWords(v.duration_s)}
          </span>
        </button>
      )}
      {!v.current && <p className="fv-stale">{NOTE_WORDS.stale}</p>}
    </div>
  );
}
