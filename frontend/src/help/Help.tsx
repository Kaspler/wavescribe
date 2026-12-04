// Help: the guides that ship with Wavescribe, read inside the page from this machine, with no
// internet. One home: the list of guides (those for starting out first, the developer ones folded
// under one heading) with the open guide's contents, and the guide itself. #/help/<guide>/<section>
// arrives at a section: it is scrolled under the header, its heading takes the focus and a short
// band, and its contents entry says it is where you are. The server gives the index and each
// guide's Markdown (GET /api/guides, /api/guides/<id>).
import { useEffect, useMemo, useRef, useState } from "react";
import { fetchRead } from "../lib/auth";
import { useTopics } from "../lib/store";
import { useDocumentTitle } from "../lib/title";
import { V } from "../lib/view";
import { Icon, type IconName } from "../components/Icon";
import { ActButton, Button, Switch, cx } from "../components/ui";
import { VIDEOS, fetching, keepVideos, loadVideos, mbWords, setWords } from "../lib/guideVideos";
import { v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { Blocks, headingDomId } from "./Doc";
import { type Block, headings, parseMarkdown } from "./markdown";
import {
  GUIDES_API,
  type GuideInfo,
  type GuideSection,
  alignAnchors,
  forStarting,
  helpHash,
  shortTitle,
} from "./links";
import { screenLinks } from "./screens";
import { FirstVisit } from "./FirstVisit";
import { NOTE, allAgain, hiddenCount, keepNotes, notes, screenOf, setOn } from "../lib/firstVisit";
import { S } from "../lib/live";
import { emit } from "../lib/store";
import { go, parse } from "../lib/router";
import { DESCRIBED, SETTINGS_DESCRIBED } from "../lib/router";
import "./help.css";

const W = {
  guides: "Guides",
  developers: "For developers and other programs",
  inThisGuide: "In this guide",
  troubleshooting: "Troubleshooting",
  loading: "Loading the guides…",
  loadingGuide: "Loading the guide…",
  retry: "Try again",
  noGuides: "This copy of Wavescribe has no guides to show.",
  unreachable: "Couldn't reach Wavescribe to read the guides.",
  answered: (n: number) => `Couldn't load the guides: Wavescribe answered ${n}.`,
  noSuchGuide: (id: string) =>
    `There is no guide called “${id}”. The guides Wavescribe has are listed here.`,
  screensTitle: "What each screen is for",
  screensLead:
    "Choose one to read how it works. Every guide is on this Mac and opens with no internet.",
  showNote: "Show its note",
  notesTitle: "Notes on each screen",
  notesLead:
    "The first time you open a screen, a short note says what it is for and the two things you wouldn't guess. On this device only.",
  notesOn: "Show a screen's note the first time I open it",
  notesHidden: (n: number) => `Notes hidden with Don't show again: ${n}.`,
  notesAgainWhat: "Each screen's note shows once more, the next time it opens.",
  notesAgain: "Show them all again",
  notesAgainDone: "Each note shows once more.",
  videosGet: "Download",
  videosAgain: "Download again",
  videosStop: "Stop",
  videosRemove: "Remove",
  videosRemoved: "The downloaded videos were removed",
  videosProgress: "How far the videos' download is",
  videosLicence: (l: string) => `Licence: ${l}.`,
};

/** The section of Getting started that Troubleshooting opens. */
const TROUBLE = { guide: "getting-started", section: "troubleshooting" };
/** Each guide's mark in the list: the ones Wavescribe ships, by id; any other a page of text. */
const ICONS: Record<string, IconName> = {
  hardware: "antenna",
  radio: "live",
  feed: "send",
  commands: "keyboard",
  "agent-tools": "code",
  models: "cube",
  licensing: "shield",
};
/** How long an arrived-at heading keeps its band. */
const BAND_MS = 2600;

/** A guide's 404, told apart from a failure to load it. */
const NOT_FOUND = "not_found";

type GuideDoc = {
  id: string;
  file: string;
  title: string;
  markdown: string;
  sections: GuideSection[];
};

let index: Promise<GuideInfo[]> | null = null;
const docs = new Map<string, Promise<GuideDoc>>();

async function read<T>(url: string): Promise<T> {
  let r: Response;
  try {
    r = await fetchRead(url);
  } catch {
    throw new Error(W.unreachable);
  }
  // 404 for the index: a server without guides; for a guide: one it doesn't have ("not_found")
  if (r.status === 404) throw new Error(url === GUIDES_API ? W.noGuides : NOT_FOUND);
  if (!r.ok) throw new Error(W.answered(r.status));
  return r.json() as Promise<T>;
}

const loadIndex = () =>
  (index ??= read<{ guides: GuideInfo[] }>(GUIDES_API)
    .then((d) => d.guides ?? [])
    .catch((e) => {
      index = null;
      throw e;
    }));
function loadDoc(id: string): Promise<GuideDoc> {
  let p = docs.get(id);
  if (!p) {
    p = read<GuideDoc>(`${GUIDES_API}/${encodeURIComponent(id)}`).catch((e) => {
      docs.delete(id);
      throw e;
    });
    docs.set(id, p);
  }
  return p;
}

/** A promise's value as state: `value`, or `error`, or neither while it loads; `again` reloads. */
function useAsync<T>(
  load: (() => Promise<T>) | null,
  key: string,
): { value?: T; error?: string; again: () => void } {
  const [got, setGot] = useState<{ key: string; value?: T; error?: string }>({ key: "" });
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (!load) return;
    let live = true;
    load().then(
      (value) => live && setGot({ key, value }),
      (e: unknown) => live && setGot({ key, error: e instanceof Error ? e.message : String(e) }),
    );
    return () => {
      live = false;
    };
  }, [key, tries]); // `load` is new on every render; `key` says what it loads
  const mine = got.key === key ? got : { key };
  return { value: mine.value, error: mine.error, again: () => setTries((t) => t + 1) };
}

export default function Help({ guide, section }: { guide?: string; section?: string }) {
  useTopics("narrow");
  const idx = useAsync(loadIndex, "index");
  const guides = idx.value;
  // #/help alone opens on what each screen is for; a guide is opened from there or by its address
  const shown = guide;
  const info = guides?.find((g) => g.id === shown);
  const doc = useAsync(info ? () => loadDoc(info.id) : null, info?.id ?? "");
  const tree = useMemo(() => (doc.value ? parseMarkdown(doc.value.markdown) : null), [doc.value]);
  const anchors = useMemo(() => {
    const m = new Map<Block, string>();
    if (!tree || !doc.value) return m;
    const hs = headings(tree);
    alignAnchors(hs, doc.value.sections).forEach((a, k) => m.set(hs[k], a));
    return m;
  }, [tree, doc.value]);
  const body = useRef<HTMLElement>(null);
  const [nonce, setNonce] = useState(0);

  useDocumentTitle(...(info ? [shortTitle(info), "Help"] : ["Help"]));

  // A new guide opens at its top; a section is arrived at.
  useEffect(() => {
    if (!tree) return;
    const el = section ? document.getElementById(headingDomId(section)) : null;
    if (!el) {
      body.current?.scrollTo({ top: 0 });
      return;
    }
    // Only the guide's own pane scrolls: scrollIntoView would move the page under the header too.
    const box = body.current;
    if (box)
      box.scrollTop +=
        el.getBoundingClientRect().top -
        box.getBoundingClientRect().top -
        (parseFloat(getComputedStyle(el).scrollMarginTop) || 0);
    el.focus({ preventScroll: true });
    el.classList.remove("is-arrived");
    void el.offsetWidth; // the band starts again when the same section is asked for twice
    el.classList.add("is-arrived");
    const t = setTimeout(() => el.classList.remove("is-arrived"), BAND_MS);
    return () => clearTimeout(t);
  }, [tree, info?.id, section, nonce]);

  // A link to where the page already is changes no address: arrive again all the same.
  const onClick = (e: React.MouseEvent) => {
    const a = (e.target as Element).closest("a");
    if (a && a.getAttribute("href") === location.hash && !a.target) {
      e.preventDefault();
      setNonce((n) => n + 1);
    }
  };

  const devOpen = !!info && !forStarting(info);
  const list = guides && (
    <GuideList
      guides={guides}
      shown={shown}
      section={section}
      devOpen={devOpen}
      withContents={!V.narrow}
    />
  );
  const contents = info && <Contents guide={info.id} sections={info.sections} section={section} />;
  const missing = guides && guide && !info;
  const titled = tree?.[0]?.t === "h" && tree[0].level === 1;
  const ctx = info && guides ? { here: info.id, guides, anchors } : null;
  // On a phone the folds close again on every arrival, so the guide is what shows.
  const here = `${info?.id}/${section ?? ""}/${nonce}`;

  const page = (
    <div className="help-doc">
      {idx.error ? (
        <Trouble text={idx.error} again={idx.again} />
      ) : !guides ? (
        <p className="help-wait" role="status">
          {W.loading}
        </p>
      ) : !guide ? (
        <Screens guides={guides} />
      ) : missing ? (
        <p className="help-wait">{W.noSuchGuide(guide)}</p>
      ) : doc.error === NOT_FOUND ? (
        <p className="help-wait">{W.noSuchGuide(info!.id)}</p>
      ) : doc.error ? (
        <Trouble text={doc.error} again={doc.again} />
      ) : !tree ? (
        <p className="help-wait" role="status">
          {W.loadingGuide}
        </p>
      ) : (
        <article aria-labelledby={titled ? headingDomId(anchors.get(tree[0]) ?? "") : undefined}>
          {/* on a phone the contents fold under the guide's title */}
          <Blocks blocks={titled ? tree.slice(0, 1) : []} ctx={ctx!} />
          {V.narrow && contents && (
            <details className="help-fold" key={here}>
              <summary>
                <Icon name="right" />
                {W.inThisGuide}
              </summary>
              {contents}
            </details>
          )}
          <Blocks blocks={titled ? tree.slice(1) : tree} ctx={ctx!} />
        </article>
      )}
    </div>
  );

  if (V.narrow) {
    return (
      <main ref={body} className="help is-narrow" id="main" tabIndex={-1} onClick={onClick}>
        {list && (
          <details className="help-fold help-pick" key={here} open={missing || undefined}>
            <summary>
              <Icon name="right" />
              {W.guides}
              {info && <span className="help-pick-now">{shortTitle(info)}</span>}
            </summary>
            {list}
          </details>
        )}
        {page}
      </main>
    );
  }
  return (
    <div className="help" onClick={onClick}>
      <nav className="help-nav" aria-labelledby="help-nav-h">
        <h2 id="help-nav-h" className="help-nav-h">
          {W.guides}
        </h2>
        {list}
      </nav>
      <main ref={body} className="help-body" id="main" tabIndex={-1}>
        {page}
      </main>
    </div>
  );
}

/** The first view: each screen in one line, opening its part of the guides. */
function Screens({ guides }: { guides: GuideInfo[] }) {
  const list = screenLinks(guides, { screens: DESCRIBED, settings: SETTINGS_DESCRIBED });
  return (
    <section className="help-screens" aria-labelledby="help-screens-h">
      <h1 id="help-screens-h" className="help-h1" tabIndex={-1}>
        {W.screensTitle}
      </h1>
      <FirstVisit screen="help" />
      <p className="help-screens-lead">{W.screensLead}</p>
      <ul>
        {list.map((s) => (
          <li key={s.id} className={cx(noteOf(s) && "has-note")}>
            <a href={helpHash(s.guide, s.at)}>
              <Icon name={s.icon as IconName} />
              <span>
                <b>{s.name}</b>
                <span>{s.words}</span>
              </span>
              {noteOf(s) && <span className="help-screens-room" aria-hidden="true" />}
              <Icon name="right" className="help-screens-go" />
            </a>
            {noteOf(s) && (
              <button
                type="button"
                className="btn btn-ghost btn-sm help-screens-note"
                aria-label={`${W.showNote}: ${s.name}`}
                onClick={() => {
                  NOTE.open = s.note[0];
                  NOTE.hidden = null;
                  emit("notes");
                  go(s.note[1]);
                }}
              >
                {W.showNote}
              </button>
            )}
          </li>
        ))}
      </ul>
      <NotesSection />
    </section>
  );
}

/** Whether a screen's row offers its first-visit note: one its screen shows, on a screen this
 * device can open (Settings and Radio only on the Wavescribe machine). */
const noteOf = (s: { note: [string, string]; here?: true }) =>
  (S.manage || !!s.here) && !!screenOf(parse(s.note[1]));

/** Help's say over the first-visit notes, on this device: whether they show by themselves, and
 * every one once more. (The screens' videos join it when they exist.) */
function NotesSection() {
  useTopics("notes");
  const ref = useRef<HTMLElement>(null);
  const [again, setAgain] = useState(false);
  const r = notes();
  const hidden = hiddenCount(r);
  useEffect(() => {
    // From a hidden note's line: open here, at this section.
    if (!NOTE.toNotes) return;
    NOTE.toNotes = false;
    ref.current?.scrollIntoView({ block: "start" });
    ref.current?.focus({ preventScroll: true });
  }, []);
  return (
    <section ref={ref} className="help-notes" aria-labelledby="help-notes-h" tabIndex={-1}>
      <h2 id="help-notes-h">{W.notesTitle}</h2>
      <p className="help-screens-lead">{W.notesLead}</p>
      <div className="help-notes-row">
        <Switch
          checked={!r.off}
          label={W.notesOn}
          onChange={(on) => {
            keepNotes(setOn(notes(), on));
            emit("notes");
          }}
        />
      </div>
      <div className="help-notes-row">
        <span>
          {hidden > 0 && <>{W.notesHidden(hidden)} </>}
          <span className="help-notes-sub">{again ? W.notesAgainDone : W.notesAgainWhat}</span>
        </span>
        <Button
          size="sm"
          variant="secondary"
          disabled={again}
          onClick={() => {
            keepNotes(allAgain(notes()));
            NOTE.hidden = null;
            setAgain(true);
            emit("notes");
          }}
        >
          {W.notesAgain}
        </Button>
      </div>
      {S.manage && <VideosRow />}
    </section>
  );
}

const readVideos = () => v1("GET", "/api/v1/guides/videos");

/** The screens' videos, on the Wavescribe machine, once a version lists any: how many are here,
 * and the one download for the rest (never part of the models' downloads), its progress and Stop;
 * Remove only for a downloaded copy, never one that came with this version. */
export function VideosRow() {
  useTopics("videos");
  useEffect(() => {
    loadVideos(readVideos);
  }, []);
  const list = VIDEOS.list;
  usePoll(() => loadVideos(readVideos, true), 1000, { on: fetching(list) });
  if (!list.videos.length) return null;
  const w = setWords(list);
  const job = list.download;
  const keep = (call: () => Promise<unknown>) => async () => {
    keepVideos(await call());
  };
  return (
    <div className="help-notes-row help-videos">
      <span className="help-videos-what">
        <span>{w.line}</span>
        <span className="help-notes-sub">{w.sub}</span>
        {fetching(list) && (
          <progress max={100} value={job?.percent ?? undefined} aria-label={W.videosProgress} />
        )}
        {w.again && job?.error && <span className="help-notes-sub is-trouble">{job.error}</span>}
        {list.licence && <span className="help-notes-sub">{W.videosLicence(list.licence)}</span>}
      </span>
      <span className="help-videos-acts">
        {w.act === "download" && (
          <ActButton
            size="sm"
            variant="secondary"
            icon="download"
            run={keep(() => v1("POST", "/api/v1/guides/videos/download"))}
          >
            {w.again ? W.videosAgain : W.videosGet} · {mbWords(list.left_mb)}
          </ActButton>
        )}
        {w.act === "stop" && (
          <ActButton
            size="sm"
            variant="ghost"
            run={keep(() => v1("POST", "/api/v1/guides/videos/stop"))}
          >
            {W.videosStop}
          </ActButton>
        )}
        {list.removable && !fetching(list) && (
          <ActButton
            size="sm"
            variant="ghost"
            done={W.videosRemoved}
            run={keep(() => v1("DELETE", "/api/v1/guides/videos"))}
          >
            {W.videosRemove}
          </ActButton>
        )}
      </span>
    </div>
  );
}

function Trouble({ text, again }: { text: string; again: () => void }) {
  return (
    <div className="help-wait" role="alert">
      <p>{text}</p>
      <Button size="sm" icon="refresh" onClick={again}>
        {W.retry}
      </Button>
    </div>
  );
}

/** The guides: starting out first, then Troubleshooting; the developer ones under one fold, open
 * when the guide shown is one of them. Under the open guide, its contents (`withContents`). */
function GuideList({
  guides,
  shown,
  section,
  devOpen,
  withContents,
}: {
  guides: GuideInfo[];
  shown?: string;
  section?: string;
  devOpen: boolean;
  withContents: boolean;
}) {
  const start = guides.filter(forStarting);
  const dev = guides.filter((g) => !forStarting(g));
  const trouble = guides
    .find((g) => g.id === TROUBLE.guide)
    ?.sections.some((s) => s.anchor === TROUBLE.section);
  const entry = (g: GuideInfo) => (
    <li key={g.id}>
      <a
        href={helpHash(g.id)}
        className={cx(g.id === shown && "is-current")}
        aria-current={g.id === shown ? "page" : undefined}
      >
        <Icon name={ICONS[g.id] ?? "summary"} />
        {shortTitle(g)}
      </a>
      {withContents && g.id === shown && (
        <Contents guide={g.id} sections={g.sections} section={section} />
      )}
    </li>
  );
  const troubleOn = shown === TROUBLE.guide && section === TROUBLE.section;
  return (
    <>
      <ul className="help-guides">
        {start.map(entry)}
        {trouble && (
          <li>
            <a
              href={helpHash(TROUBLE.guide, TROUBLE.section)}
              className={cx("help-trouble", troubleOn && "is-here")}
            >
              <Icon name="warn" />
              {W.troubleshooting}
            </a>
          </li>
        )}
      </ul>
      {dev.length > 0 && (
        <details className="help-dev" open={devOpen || undefined} key={devOpen ? "open" : "shut"}>
          <summary>
            <Icon name="right" />
            {W.developers}
          </summary>
          <ul className="help-guides">{dev.map(entry)}</ul>
        </details>
      )}
    </>
  );
}

/** A guide's ## and ### headings, the one arrived at marked as where you are. */
function Contents({
  guide,
  sections,
  section,
}: {
  guide: string;
  sections: GuideSection[];
  section?: string;
}) {
  if (!sections.length) return null;
  return (
    <ol className="help-toc" aria-label={W.inThisGuide}>
      {sections.map((s) => (
        <li key={s.anchor} className={cx(s.level > 2 && "is-sub")}>
          <a
            href={helpHash(guide, s.anchor)}
            aria-current={s.anchor === section ? "location" : undefined}
          >
            {s.title}
          </a>
        </li>
      ))}
    </ol>
  );
}
