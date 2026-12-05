// The header, the same on every page: the mark, the three places (Read, Radio, Internet; at the
// foot on a phone, shell/places.tsx), then the bell with its count, the lamp (its menu has Pause
// listening and Health), Help (the guides, on every device) and the gear for Settings. While a
// station on a microphone listens, "Microphone on" stands before the lamp; while
// what the assistant is sent leaves this Mac, a mark before the lamp says where, in a word. Search, Summary and Aa are Read's own, in its
// bar under the header (shell/ReadBar.tsx).
import { useEffect, useRef, useState } from "react";
import { wanted } from "../lib/auth";
import { headerLag, headerProblem } from "../lib/behind";
import { MICROPHONE_ON, MICROPHONE_ON_HINT, microphoneOn } from "../lib/inputs";
import { RUN_HASH, markOf } from "../lib/jobs";
import { PAUSED_HEAD, pausedOnly } from "../lib/later";
import { S } from "../lib/live";
import { go, isReading, parse, useHash } from "../lib/router";
import { llmAskRow } from "../lib/models";
import { V, railShown, toggleRail } from "../lib/view";
import { Icon, Mark } from "../components/Icon";
import { Button, Kbd, cx, useDismiss } from "../components/ui";
import { NOTES } from "../help/notes";
import { NOTE, screenOf } from "../lib/firstVisit";
import { emit, useTopics } from "../lib/store";
import { LampMenu, PlaceLinks, type Place } from "../shell/places";
import { recentAlerts } from "./Alerts";
import { sendQuestion } from "./Ask";
import { useLlmOffer } from "./LlmOffer";
import { T, behindLines, pausedLines } from "./strings";

/** Read goes back to what was being read: the same columns, search, question or Earlier. */
let lastRead = "#/";
export const readHref = () => lastRead;

/** `here`: the place shown, Settings, or none (a page waiting for its place). */
export function Header({ here }: { here: Place | "settings" | null }) {
  useTopics("state", "conn", "narrow", "auth");
  const help = parse(useHash()).kind === "help";
  // On the read token screen there is no connection or alert to speak of yet.
  const gated = !!wanted();
  // Only a reading view is remembered: until the page knows it is on the Wavescribe machine,
  // Radio, Internet and Settings show the reading view too, and Read must not lead back to them.
  if (here === "read" && isReading(location.hash)) lastRead = location.hash || "#/";
  const place = here === "settings" ? null : here;
  return (
    <header className="hdr">
      <a className="brand" href="#/" aria-label="Wavescribe: all live stations">
        <Mark />
        <h1>Wavescribe</h1>
      </a>
      {S.manage && !V.narrow && (
        <PlaceLinks here={place} readHref={here === "read" ? "#/" : lastRead} />
      )}
      <span className="hdr-end">
        {/* With no station yet there is nothing to alert on: the bell keeps its place, unseen, so
            nothing moves when the first station comes. A phone has the alerts atop Read's list. */}
        {!V.narrow && !gated && (
          <span className={cx("hdr-later", !S.stations.length && "is-waiting")}>
            <AlertsToggle inRead={here === "read"} />
          </span>
        )}
        {!gated && <MicrophoneOn />}
        {!gated && <JobMark />}
        {!gated && <Conn />}
        {!gated && <HelpButton on={help} />}
        {!gated && (
          <a
            className={cx("btn btn-ghost btn-md btn-icon hdr-gear", here === "settings" && "is-on")}
            href={S.manage ? "#/settings" : "#/settings/display"}
            aria-current={here === "settings" ? "page" : undefined}
            aria-label={T.settings}
            title={S.manage ? T.settingsHint : undefined}
          >
            <Icon name="gear" />
          </a>
        )}
      </span>
    </header>
  );
}

/** Help: on a screen with a first-visit note, two choices, About this screen (its note, opened in
 * place whatever was chosen before) and Help; elsewhere (the terms, the first start) straight to
 * Help, as before. */
function HelpButton({ on }: { on: boolean }) {
  const hash = useHash();
  const screen = screenOf(parse(hash));
  const note = screen ? NOTES[screen] : undefined;
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  useEffect(() => setOpen(false), [hash]);
  if (!screen || !note) {
    return (
      <a
        className={cx("btn btn-ghost btn-md btn-icon hdr-help", on && "is-on")}
        href="#/help"
        aria-current={on ? "page" : undefined}
        aria-label={T.help}
        title={T.helpHint}
      >
        <Icon name="help" />
      </a>
    );
  }
  const about = () => {
    NOTE.open = screen;
    NOTE.hidden = null;
    setOpen(false);
    emit("notes");
    // The note opens where the screen keeps it: brought into view, and the focus on it.
    requestAnimationFrame(() => {
      const n = document.querySelector<HTMLElement>(".fv");
      if (!n) return;
      n.tabIndex = -1;
      n.scrollIntoView({ block: "nearest" });
      n.focus({ preventScroll: true });
    });
  };
  return (
    <span className="menu-anchor">
      <button
        ref={btn}
        type="button"
        className={cx("btn btn-ghost btn-md btn-icon hdr-help", (on || open) && "is-on")}
        aria-label={T.help}
        title={T.helpHint}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        <Icon name="help" />
      </button>
      {open && (
        <div ref={pop} className="pop add-pop hdr-help-pop" role="dialog" aria-label={T.help}>
          <button type="button" className="add-door" onClick={about}>
            <Icon name="info" />
            <span>
              <strong>{T.aboutScreen}</strong>
              <span>{note.title}</span>
            </span>
          </button>
          <a className="add-door" href="#/help" onClick={() => setOpen(false)}>
            <Icon name="help" />
            <span>
              <strong>{T.help}</strong>
              <span>{T.helpEvery}</span>
            </span>
          </a>
        </div>
      )}
    </span>
  );
}

function Conn() {
  useTopics("conn", "state", "status");
  // "Live" only once this tab has its stations, and while the machine keeps up: text that arrives
  // minutes late isn't live.
  const conn = S.conn === "live" && !S.loaded ? "connecting" : S.conn;
  const lag = conn === "live" ? headerLag(S.status) : null;
  // Something can't be heard (a receiver unplugged, a station down): the server's sentence says
  // what. It outranks being behind; the connection's own state outranks both.
  const problem = conn === "live" ? headerProblem(S.status) : null;
  const behind = problem === null && !!lag?.behind;
  // Behind only because a station's translation gave way: its words still come live, so the
  // header says so calmly, with the load's own reason, and not that text is late.
  const giving = behind && pausedOnly(S.status);
  const label =
    conn === "live"
      ? problem !== null
        ? T.problem
        : giving
          ? PAUSED_HEAD
          : behind
            ? T.behindBy(lag.minutes)
            : T.connected
      : conn === "connecting"
        ? T.connecting
        : conn === "blocked"
          ? T.cantConnect
          : T.reconnecting;
  const title =
    conn === "live" && !behind && problem === null
      ? "Receiving live text from this Wavescribe"
      : undefined;
  const tip = problem
    ? [problem, ...(S.manage ? [T.problemMore] : [])]
    : giving
      ? pausedLines(S.status?.load?.reason)
      : behind
        ? behindLines(lag.minutes, S.status?.load?.reason)
        : null;
  const body = (
    <>
      <span className="conn-dot" aria-hidden="true" />
      <span className="conn-label">{label}</span>
    </>
  );
  const described = tip ? { "aria-describedby": "conn-tip" } : {};
  const cls = cx(
    "conn",
    `conn-${problem !== null ? "problem" : giving ? "paused" : behind ? "behind" : conn}`,
  );
  // On the Wavescribe machine the lamp opens its menu: how listening goes, Pause, Health.
  if (S.manage) return <LampButton cls={cls} label={label} lines={tip} body={body} />;
  return (
    <span className={cls} role="status">
      <span className="conn-link" title={title} tabIndex={tip ? 0 : undefined} {...described}>
        {body}
      </span>
      {tip && (
        <span className="pop conn-tip" id="conn-tip" role="tooltip">
          {/* Each line ends in a space, so read as a description the lines don't run together. */}
          {tip.map((line) => (
            <span key={line}>{line} </span>
          ))}
        </span>
      )}
    </span>
  );
}

/** "Microphone on", on every page while a station on a microphone listens (the status's
 * `microphone_on`): ink, not the pointer's orange nor the alerts' red. A phone shows its icon,
 * its words kept for assistive technology. */
function MicrophoneOn() {
  useTopics("status");
  if (!microphoneOn(S.status)) return null;
  return (
    <span className="mic-on" title={MICROPHONE_ON_HINT}>
      <Icon name="mic" size={14} aria-hidden="true" />
      <span className="mic-on-t">{MICROPHONE_ON}</span>
    </span>
  );
}

/** Where the assistant runs, while what it is sent leaves this Mac (online, or another computer
 * of the person's): the true state in a word, "paused" while the built-in model answers for it.
 * It opens a few lines and the way to Settings → Languages, Where models run. A phone shows the
 * icon only; the name says it all. */
function JobMark() {
  useTopics("status", "narrow");
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  const b = S.status?.jobs?.assistant;
  const mark = markOf(b);
  if (!b || !mark) return null;
  const where = b.online || b.where === "online" ? "online" : "on another computer of yours";
  return (
    <span className={cx("job-mark menu-anchor", mark.trouble && "is-trouble")}>
      <button
        ref={btn}
        type="button"
        className="job-mark-btn"
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label={mark.aria}
        title={open ? undefined : mark.aria}
        onClick={() => setOpen(!open)}
      >
        <Icon name={mark.icon} size={14} />
        <span className="job-mark-t">{mark.label}</span>
      </button>
      {open && (
        <div ref={pop} className="pop lamp-pop" role="dialog" aria-label="Where the assistant runs">
          <p className="lamp-head">{`The assistant runs ${where}`}</p>
          {b.state === "not_running" ? (
            <p className="lamp-line">
              It didn't answer, and nothing answers instead: questions, summaries and rules in words
              fail and say so, and the next one tries it again.
            </p>
          ) : b.state === "on_built_in" ? (
            <p className="lamp-line">
              It didn't answer, so for a minute the built-in model answers, on this Mac, and nothing
              is sent. Then the next job tries it again.
            </p>
          ) : (
            <p className="lamp-line">
              {b.model ? (
                <>
                  Its model is <span className="mono">{b.model}</span>.{" "}
                </>
              ) : null}
              It gets only the kinds of radio you let go online.
            </p>
          )}
          <p className="lamp-line">Translation, speech recognition and alerts stay on this Mac.</p>
          {S.manage && (
            <a className="btn btn-secondary btn-sm" href={RUN_HASH} onClick={() => setOpen(false)}>
              Where models run
            </a>
          )}
        </div>
      )}
    </span>
  );
}

/** The lamp on the Wavescribe machine: what it says, and its menu. */
function LampButton({
  cls,
  label,
  lines,
  body,
}: {
  cls: string;
  label: string;
  lines: string[] | null;
  body: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  return (
    <span className={cx(cls, "menu-anchor")} role="status">
      <button
        ref={btn}
        type="button"
        className="conn-link conn-btn"
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label={`${label}. ${T.lampHint}`}
        title={open ? undefined : T.lampHint}
        onClick={() => setOpen(!open)}
      >
        {body}
      </button>
      {open && (
        <div ref={pop} className="pop lamp-pop" role="dialog" aria-label={T.lampHint}>
          <LampMenu label={label} lines={lines} />
        </div>
      )}
    </span>
  );
}

/** The bell, on every page: in Read it shows or hides the alerts beside the columns; elsewhere it
 * goes back to Read with them shown. */
function AlertsToggle({ inRead }: { inRead: boolean }) {
  useTopics("alerts", "prefs", "narrow");
  const n = recentAlerts().length;
  const open = inRead && railShown();
  const press = () => {
    if (inRead) return toggleRail();
    toggleRail(true);
    go(lastRead);
  };
  return (
    <Button
      variant="ghost"
      icon="bell"
      aria-pressed={open}
      onClick={press}
      title={open ? "Hide the alerts" : "Show the alerts"}
      className="alerts-toggle"
      aria-keyshortcuts="A"
      aria-label={n > 0 ? T.alertsCount(n) : T.alerts}
    >
      {n > 0 && (
        <span className="count num" aria-hidden="true">
          {n}
        </span>
      )}
    </Button>
  );
}

/** One field: Enter searches everything kept; ⌘Enter (or the second option) asks. */
/** Search or ask: one field (Read's own bar takes it too, shell/ReadBar.tsx). */
export function CommandField() {
  useTopics("state");
  const hash = useHash();
  const route = parse(hash);
  const [q, setQ] = useState(route.kind === "find" ? route.q : "");
  const [focus, setFocus] = useState(false);
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (route.kind === "find") setQ(route.q);
  }, [hash]);
  // #/find with nothing typed (the Mac app's Edit → Find…): the box takes the focus, and the
  // address goes back to Read, so asking again focuses it again.
  useEffect(() => {
    if (route.kind !== "find" || route.q) return;
    input.current?.focus();
    input.current?.select();
    location.replace("#/");
  }, [hash]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement).closest(
        "input, textarea, select, [contenteditable]",
      );
      if ((e.key === "/" && !typing) || (e.key === "k" && (e.metaKey || e.ctrlKey))) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);
  const term = q.trim();
  const canAsk = !S.ask;
  const open = focus && !!term;
  const offer = useLlmOffer(open && !canAsk && S.manage && S.askCode === "no_llm");
  const toOffer = !canAsk && !!offer && offer.kind !== "none"; // Ask has the offer: the row opens it
  const run = (which: number) => {
    if (!term) return;
    if (which === 1) {
      if (toOffer) {
        setQ("");
        go("#/ask");
        input.current?.blur();
        return;
      }
      if (!canAsk) return;
      sendQuestion(term);
      setQ("");
      go("#/ask");
    } else go(`#/find/${encodeURIComponent(term)}`);
    input.current?.blur();
  };
  return (
    <div
      ref={wrap}
      className={cx("cmd", open && "is-open")}
      onBlur={(e) => {
        if (!wrap.current?.contains(e.relatedTarget as Node)) setFocus(false);
      }}
    >
      <Icon name="search" />
      <input
        ref={input}
        type="search"
        value={q}
        placeholder={`${T.search}…`}
        aria-label={T.searchHint}
        role="combobox"
        aria-expanded={open}
        aria-controls="cmd-list"
        aria-activedescendant={open ? `cmd-${sel}` : undefined}
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="search"
        onFocus={() => setFocus(true)}
        onChange={(e) => {
          setQ(e.target.value);
          setSel(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setSel(sel ? 0 : 1);
          } else if (e.key === "Enter") {
            e.preventDefault();
            run(e.metaKey || e.ctrlKey ? 1 : sel);
          } else if (e.key === "Escape") {
            if (q) setQ("");
            else input.current?.blur();
          }
        }}
      />
      {!focus && !q && <Kbd>/</Kbd>}
      {open && (
        <ul className="pop cmd-list" id="cmd-list" role="listbox" aria-label={T.search}>
          <li
            id="cmd-0"
            role="option"
            aria-selected={sel === 0}
            onPointerDown={(e) => {
              e.preventDefault();
              run(0);
            }}
            onPointerEnter={() => setSel(0)}
          >
            <Icon name="search" />
            <span className="cmd-text">{T.searchFor(term)}</span>
            <Kbd>↵</Kbd>
          </li>
          <li
            id="cmd-1"
            role="option"
            aria-selected={sel === 1}
            aria-disabled={!canAsk && !toOffer}
            onPointerDown={(e) => {
              e.preventDefault();
              run(1);
            }}
            onPointerEnter={() => setSel(1)}
          >
            <Icon name="ask" />
            <span className="cmd-text">
              {canAsk
                ? T.askAbout(term)
                : offer
                  ? llmAskRow(offer)
                  : S.askCode === "no_llm"
                    ? T.askNoModel
                    : `Ask isn't available: ${S.ask}`}
            </span>
            {canAsk && (
              <>
                <Kbd>⌘</Kbd>
                <Kbd>↵</Kbd>
              </>
            )}
          </li>
        </ul>
      )}
    </div>
  );
}
