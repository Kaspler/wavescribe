// Summaries on the page: the header's control and its choice of window, and the answer, which
// opens beside the columns (on a phone, as a page of its own) and stays there while new lines
// arrive and while its lines are opened in the transcript. And what one station is talking about
// now, a line under its column's head.
import { useEffect, useId, useRef, useState } from "react";
import { awaySince, looked } from "../lib/away";
import { S } from "../lib/live";
import { go, parse } from "../lib/router";
import { useTopics } from "../lib/store";
import { SEVERITIES, type Severity } from "../lib/types";
import { hm, hms, whenLabel } from "../lib/time";
import { V } from "../lib/view";
import { Icon } from "../components/Icon";
import {
  Button,
  Check,
  ChoiceChips,
  LangPicker,
  LinkButton,
  cx,
  useDismiss,
} from "../components/ui";
import { offerLanguages } from "../lib/offer";
import { SEV_WORD, human } from "./Alerts";
import { quoteSpans } from "./alertText";
import { SourceRow } from "./Ask";
import { LlmOfferView, useLlmOffer } from "./LlmOffer";
import { langNameEn } from "../lib/lang";
import { Aloud, readAloud, stopReading } from "./aloud";
import {
  type Answer,
  type Choice,
  type Failure,
  type Link,
  type Point,
  MAX_MINUTES,
  REMOTE_MINUTES,
  SPANS,
  lastNight,
  linksOf,
  readingAt,
  retryWait,
  saidBy,
  shown,
  sinceClock,
  untilClock,
  waitOf,
  windowProblem,
} from "./digest";
import { T } from "./strings";
import { quoteWords } from "./text";
import { answeredBy } from "../lib/jobs";
import {
  type Job,
  Now,
  Sm,
  askNow,
  askSummary,
  cancelSummary,
  dropNow,
  followedStations,
  openLine,
  pickStations,
  showSummary,
  speakNext,
  summaryStations,
} from "./summaries";

const names = (ids: string[]) => ids.map((id) => S.byId[id]?.name || id);

/** Being made: asked, and neither answered nor done cancelling. */
const making = (job: Job | null) => job?.state === "working" || job?.state === "cancelling";

/** What became of a cancelled summary. */
const cancelText = (job: Job) =>
  job.cancel === "unreached" ? T.cancelled.unreached : T.cancelled.stopped;

/** Minutes and seconds since `since` (ms), ticking; screen readers are told once instead. */
function Elapsed({ since }: { since: number }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const s = Math.max(0, Math.floor((Date.now() - since) / 1000));
  return (
    <span className="num sum-elapsed" aria-hidden="true">
      {Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}
    </span>
  );
}

function choiceLabel(c: Choice): string {
  if (c.kind === "minutes") return T.lastMinutes(c.minutes);
  if (c.kind === "away") return T.sinceLookedAt(whenLabel(c.at));
  if (c.kind === "night") return T.lastNightLabel(hm(c.at), hm(c.until));
  return c.until != null
    ? T.betweenLabel(whenLabel(c.at), hm(c.until))
    : T.sinceLabel(whenLabel(c.at));
}

/** Shows the answer: beside the columns, or on a phone as its own page. */
function reveal() {
  if (V.narrow) go("#/summary");
  else {
    const kind = parse(location.hash).kind;
    if (kind !== "live" && kind !== "cols") go("#/");
  }
  showSummary(true);
  requestAnimationFrame(() => document.getElementById("sum-h")?.focus({ preventScroll: true }));
}

/** The header's control: always in the same place, for the stations the reader follows. */
export function SummaryButton() {
  useTopics("summary");
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  const working = making(Sm.job);
  return (
    <span className="menu-anchor">
      <Button
        ref={btn}
        variant="ghost"
        icon="summary"
        className="hdr-sum"
        title={T.summaryHint}
        aria-label={T.summary}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        <span className="hdr-sum-label">{T.summary}</span>
        {working && <Elapsed since={Sm.job!.asked} />}
      </Button>
      {open && (
        <div ref={pop} className="pop sum-pop" role="dialog" aria-label={T.summary}>
          <Chooser onDone={() => setOpen(false)} />
        </div>
      )}
    </span>
  );
}

/** What can be done about summaries being off, by the server's code for why (/api/state's
 * digest_code, or a refusal's): nothing beyond its sentence for a reason the page has no
 * remedy for. */
function offWhat(code: string | null): { text: string; settings: boolean } | null {
  if (code === "remote_off") return { text: T.summaryOffWhat.remote_off, settings: false };
  if (code === "no_llm")
    return S.manage
      ? { text: T.summaryOffWhat.no_llm_here, settings: true }
      : { text: T.summaryOffWhat.no_llm, settings: false };
  if (code === "no_store")
    return {
      text: S.manage ? T.summaryOffWhat.no_store_here : T.summaryOffWhat.no_store,
      settings: false,
    };
  return null;
}

function OffWhat({ code }: { code: string | null }) {
  // On this machine the model is offered where the person is; a server that doesn't name it
  // (or before the first look) leaves the sentence and the way to Settings as they were.
  const offer = useLlmOffer(code === "no_llm" && S.manage);
  const what = offWhat(code);
  if (offer) return <LlmOfferView o={offer} what="summaries" />;
  if (!what) return null;
  return (
    <>
      <p className="sum-cost">{what.text}</p>
      {what.settings && (
        <LinkButton size="sm" variant="secondary" icon="right" href="#/settings/languages">
          {T.languagesAndModels}
        </LinkButton>
      )}
    </>
  );
}

/** The window, and which stations: every running station in the reader's list, whether or not
 * its column is on screen, unless the reader leaves some out here (`one`: the station whose menu
 * it came from, alone). The last summary asked comes first, whatever became of it, as it may
 * have been answered while closed; another waits until one being made is cancelled. */
/** `titled={false}` where the panel around it already says Summary, so the heading isn't said twice. */
export function Chooser({
  onDone,
  one,
  titled = true,
}: {
  onDone: () => void;
  one?: string;
  titled?: boolean;
}) {
  useTopics("summary", "state", "status", "prefs");
  const uid = useId();
  const [time, setTime] = useState("");
  const [end, setEnd] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [choosing, setChoosing] = useState(false);
  const job = Sm.job;
  const busy = making(job);
  const longest = S.canControl ? MAX_MINUTES : REMOTE_MINUTES;
  const followed = one ? [] : followedStations();
  const stations = one ? [one] : summaryStations();
  const off = busy || !stations.length;
  const ask = (choice: Choice) => {
    onDone();
    askSummary(choice, stations, one ? undefined : followed.length);
    reveal();
  };
  const since = (e: React.FormEvent) => {
    e.preventDefault();
    const at = sinceClock(time, new Date());
    if (at == null) return;
    const until = end ? (untilClock(end, at) ?? undefined) : undefined;
    const why = windowProblem(at, Date.now() / 1000, longest, until);
    if (why)
      setProblem(
        why === "later"
          ? T.windowLater
          : why === "soon"
            ? T.windowSoon
            : T.windowFar(longest / 60, S.canControl),
      );
    else ask({ kind: "since", at, until });
  };
  const list = names(stations);
  const away = awaySince(looked(), Date.now() / 1000, longest);
  const night = lastNight(new Date(), longest);
  return (
    <div className="sum-pick">
      {titled && (
        <h2 className="sum-pick-h" dir="auto">
          {one ? T.summaryOf(list[0] ?? "") : T.summary}
        </h2>
      )}
      <p className="sum-pick-what">{T.summaryWhat}</p>
      {job && (
        <div className="sum-pick-job">
          <p>
            {busy ? (
              <>
                {T.writing} · {choiceLabel(job.choice)} <Elapsed since={job.asked} />
              </>
            ) : (
              T.lastSummary(choiceLabel(job.choice), hm(job.asked / 1000))
            )}
          </p>
          <span className="sum-pick-acts">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                onDone();
                reveal();
              }}
            >
              {T.show}
            </Button>
            {busy && <CancelButton job={job} />}
          </span>
        </div>
      )}
      {S.digest ? (
        <div className="sum-off">
          <p className="sum-said">
            {S.digestCode === "no_llm" ? T.summaryNoModel : T.summaryOff(S.digest)}
          </p>
          <OffWhat code={S.digestCode} />
        </div>
      ) : !one && !followed.length ? (
        <p className="sum-pick-for">{T.summaryNoStation}</p>
      ) : (
        <>
          {!one && (
            <div className="sum-pick-who">
              <p className="sum-pick-for" dir="auto">
                {stations.length ? T.summaryFor(list, followed.length) : T.summaryNone}
              </p>
              {followed.length > 1 && (
                <button
                  type="button"
                  className="sum-pick-change"
                  aria-expanded={choosing}
                  aria-controls={`${uid}-who`}
                  onClick={() => setChoosing(!choosing)}
                >
                  {T.chooseStations}
                </button>
              )}
              {choosing && (
                <div id={`${uid}-who`} className="sum-pick-chips">
                  <ChoiceChips
                    label={T.summaryStations}
                    options={followed.map(
                      (s) => [s.id, S.byId[s.id]?.name || s.id] as [string, string],
                    )}
                    value={stations}
                    onChange={pickStations}
                  />
                  <p className="sum-pick-sub">{T.summaryStationsWhat}</p>
                </div>
              )}
            </div>
          )}
          <div className="sum-pick-list" role="group" aria-label={T.summaryWindow}>
            {away != null && (
              <button type="button" disabled={off} onClick={() => ask({ kind: "away", at: away })}>
                <span className="sum-pick-two">
                  <span>
                    {T.sinceLooked} <span className="num sum-pick-at">{whenLabel(away)}</span>
                  </span>
                  <span className="sum-pick-sub">{T.sinceLookedWhat}</span>
                </span>
                <Icon name="right" />
              </button>
            )}
            {SPANS.map((m) => (
              <button
                key={m}
                type="button"
                disabled={off}
                onClick={() => ask({ kind: "minutes", minutes: m })}
              >
                {T.lastMinutes(m)}
                <Icon name="right" />
              </button>
            ))}
            {night && (
              <button type="button" disabled={off} onClick={() => ask({ kind: "night", ...night })}>
                <span>
                  {T.lastNight}{" "}
                  <span className="num sum-pick-at">
                    {hm(night.at)}–{hm(night.until)}
                  </span>
                </span>
                <Icon name="right" />
              </button>
            )}
            <form className="sum-pick-since" onSubmit={since}>
              <div className="sum-pick-row">
                <label htmlFor={`${uid}-t`}>{T.sinceTime}</label>
                <input
                  id={`${uid}-t`}
                  className="input num"
                  type="time"
                  name="since"
                  autoComplete="off"
                  value={time}
                  disabled={off}
                  required
                  onChange={(e) => {
                    setTime(e.target.value);
                    setProblem(null);
                  }}
                  aria-invalid={problem ? true : undefined}
                  aria-describedby={problem ? `${uid}-p` : undefined}
                />
                <label htmlFor={`${uid}-u`}>{T.untilTime}</label>
                <input
                  id={`${uid}-u`}
                  className="input num"
                  type="time"
                  name="until"
                  autoComplete="off"
                  value={end}
                  disabled={off}
                  onChange={(e) => {
                    setEnd(e.target.value);
                    setProblem(null);
                  }}
                  aria-describedby={`${uid}-h`}
                />
              </div>
              <div className="sum-pick-row">
                <span className="sum-pick-sub" id={`${uid}-h`}>
                  {T.untilHint}
                </span>
                <Button type="submit" size="sm" variant="secondary" disabled={off || !time}>
                  {T.summarise}
                </Button>
              </div>
            </form>
          </div>
          {problem && (
            <p className="sum-pick-why" id={`${uid}-p`} role="alert">
              {problem}
            </p>
          )}
          {S.canControl && (
            <Check checked={Sm.speak} disabled={off} onChange={speakNext}>
              {T.readAloudWhenReady}
            </Check>
          )}
          {busy && <p className="sum-pick-why">{T.oneAtATime}</p>}
        </>
      )}
    </div>
  );
}

/** The answer, beside the columns, or alone on a phone. */
export function SummaryPanel({ phone, asked }: { phone?: boolean; asked?: boolean }) {
  useTopics("summary", "state", "prefs");
  const job = Sm.job;
  if (!job) {
    // Opened at #/summary before anything was asked: the choice, as the page on a phone and
    // beside the columns elsewhere.
    if (phone) {
      return (
        <section className="sum is-phone" aria-label={T.summary}>
          <div className="sum-body">
            <Chooser onDone={() => {}} />
          </div>
        </section>
      );
    }
    if (!asked) return null;
    return (
      <section
        className="sum"
        aria-labelledby="sum-h"
        onKeyDown={(e) => {
          if (e.key === "Escape" && !e.defaultPrevented) {
            e.stopPropagation();
            go("#/");
          }
        }}
      >
        <header className="sum-head">
          <div className="sum-title">
            <h2 id="sum-h" tabIndex={-1}>
              {T.summary}
            </h2>
            <Button
              size="sm"
              variant="ghost"
              icon="close"
              aria-label={T.closeSummary}
              title={T.closeSummary}
              onClick={() => go("#/")}
            />
          </div>
        </header>
        <div className="sum-body">
          <Chooser onDone={() => {}} titled={false} />
        </div>
      </section>
    );
  }
  const close = () => {
    showSummary(false);
    if (phone) go("#/");
    else document.querySelector<HTMLElement>(".hdr-sum")?.focus();
  };
  const a = job.answer;
  return (
    <section
      className={cx("sum", phone && "is-phone")}
      aria-labelledby="sum-h"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !phone && !e.defaultPrevented) {
          e.stopPropagation();
          close();
        }
      }}
    >
      <header className="sum-head">
        <div className="sum-title">
          <h2 id="sum-h" tabIndex={-1}>
            {T.summary}
          </h2>
          <Button
            size="sm"
            variant="ghost"
            icon="close"
            aria-label={T.closeSummary}
            title={T.closeSummary}
            onClick={close}
          />
        </div>
        <p className="sum-meta">
          <span>{choiceLabel(job.choice)}</span>
          {a && (
            <span className="num">
              {whenLabel(a.window.since)}–{hm(a.window.until)}
            </span>
          )}
        </p>
        <Covers
          names={a ? a.stations.map((id) => a.names[id] || id) : names(job.stations)}
          followed={job.followed}
        />
      </header>
      <div className="sum-body" aria-busy={making(job)}>
        <Body job={job} />
      </div>
      <p className="sr-only" role="status">
        {said(job)}
      </p>
    </section>
  );
}

/** Which stations the summary covers, by name: said in full, so that a station left out is
 * seen to be left out. A long list folds under its count. `followed`: how many running stations
 * the reader's list had when it was asked, said when the summary covers fewer. */
function Covers({ names, followed }: { names: string[]; followed?: number }) {
  const fewer =
    followed != null && names.length < followed
      ? ` (${T.summaryOutOf(names.length, followed)})`
      : "";
  if (names.length <= MANY)
    return (
      <p className="sum-meta sum-stations" dir="auto">
        {T.summaryCovers(names)}
        {fewer}
      </p>
    );
  return (
    <details className="sum-meta sum-stations">
      <summary>
        {T.summaryCoversCount(names.length)}
        {fewer}
      </summary>
      <p dir="auto">{names.join(", ")}</p>
    </details>
  );
}

/** More stations than this are counted, their names a click away. */
const MANY = 4;

/** What screen readers are told once the state changes; the ticking time isn't read out. */
function said(job: Job): string {
  if (job.state === "working") return T.writing;
  if (job.state === "cancelling") return T.cancelling;
  if (job.state === "cancelled") return cancelText(job);
  if (job.state === "failed") return job.failure?.text || "";
  if (!job.answer) return "";
  const v = shown(job.answer);
  return v.points.length ? T.summaryReady(v.points.length) : v.sentences || "";
}

/** Cancel, which stays in place, unavailable, while the server is being told. */
function CancelButton({ job }: { job: Job }) {
  const going = job.state === "cancelling";
  return (
    <Button size="sm" variant="secondary" disabled={going} onClick={cancelSummary}>
      {going ? T.cancelling : T.cancel}
    </Button>
  );
}

/** Where the summary being made stands, as the status the page gets says it: in line behind
 * other summaries, waiting behind the model's other work, or writing which part; until the
 * status says, or from a server that doesn't, that it is being written. */
function Progress({ job }: { job: Job }) {
  useTopics("status");
  const w = waitOf(S.status, job.id);
  const line = !w
    ? T.writing
    : w.state === "in_line"
      ? T.summaryInLine(w.behind)
      : w.state === "waiting"
        ? T.summaryBehind(w.what, w.turnIn)
        : w.call != null && w.calls != null && w.calls > 1
          ? T.summaryPart(w.call, w.calls)
          : T.writing;
  return (
    <p className="sum-working-line">
      {line} <Elapsed since={job.asked} />
    </p>
  );
}

function Body({ job }: { job: Job }) {
  if (making(job)) {
    return (
      <div className="sum-working">
        <Progress job={job} />
        <p className="sum-cost">{T.writingCost}</p>
        <CancelButton job={job} />
      </div>
    );
  }
  if (job.state === "cancelled") return <p className="sum-said">{cancelText(job)}</p>;
  if (job.state === "failed" && job.failure?.code === "no_language")
    return <AskLanguage job={job} />;
  if (job.state === "failed" && job.failure)
    return (
      <Failed f={job.failure} again={() => askSummary(job.choice, job.stations, job.followed)} />
    );
  if (!job.answer) return null;
  return (
    <>
      {job.cancel === "late" && <p className="sum-late">{T.cancelledLate}</p>}
      <AnswerView a={job.answer} took={job.took} />
    </>
  );
}

/** Reading the answer aloud on this machine, for an answer with points: the button, and where
 * it stands (being read, read, cut short by an alert's voice, stopped, or why not). Elsewhere
 * nothing: only the Wavescribe machine reads aloud, in its own room. */
function ReadAloud({ a, compact }: { a: Answer; compact?: boolean }) {
  useTopics("aloud", "alerts");
  const [, tick] = useState(0);
  const rec = a.id ? Aloud[a.id] : undefined;
  const ends = rec?.state === "reading" ? rec.at + rec.seconds : 0;
  useEffect(() => {
    const left = ends * 1000 - Date.now();
    if (left <= 0) return;
    const t = setTimeout(() => tick((n) => n + 1), left + 500);
    return () => clearTimeout(t);
  }, [ends]);
  if (!S.canControl || !a.id || !shown(a).points.length) return null;
  const id = a.id;
  const read = (label: string) => (
    <Button
      size="sm"
      variant={compact ? "ghost" : "secondary"}
      icon="speaker"
      title={T.readAloudTitle}
      disabled={rec?.state === "starting"}
      onClick={() => readAloud(a)}
    >
      {label}
    </Button>
  );
  const stop = (
    <Button
      size="sm"
      variant={compact ? "ghost" : "secondary"}
      icon="stop"
      title={T.stopReadingTitle}
      disabled={rec?.state === "stopping"}
      onClick={() => stopReading(id)}
    >
      {T.stopReading}
    </Button>
  );
  let text: React.ReactNode = null;
  let act: React.ReactNode = read(T.readAloud);
  if (rec?.state === "starting") text = T.aloudStarting;
  else if (rec?.state === "reading") {
    const now = readingAt(rec, Date.now() / 1000, S.alerts.values());
    text =
      now.state === "cut"
        ? T.readAloudCut(hms(now.cut))
        : now.state === "read"
          ? T.readAloudAt(hm(rec.at))
          : T.readingAloud(rec.seconds);
    act = now.state === "reading" ? stop : read(T.readAloudAgain);
  } else if (rec?.state === "stopping") {
    text = T.aloudStopping;
    act = stop;
  } else if (rec?.state === "stopped") {
    text = rec.other ? T.aloudOtherStopped : T.aloudStopped(hm(rec.at));
    act = read(rec.other ? T.readAloud : T.readAloudAgain);
  } else if (rec?.state === "ended") {
    text = T.aloudEnded;
    act = read(T.readAloudAgain);
  } else if (rec?.state === "gone") {
    text = T.aloudGone;
    act = null;
  } else if (rec?.state === "refused" && rec.code === "speaking") {
    text = T.aloudSpeaking;
    act = stop;
  } else if (rec?.state === "refused" && rec.code === "no_voice" && S.manage) {
    text = (
      <>
        {T.aloudNoVoice(langNameEn(a.language))} <a href="#/settings/alerts">{T.alertRules}</a>.
      </>
    );
  } else if (rec?.state === "refused" || rec?.state === "failed") {
    text = <span dir="auto">{T.notReadAloud(rec.text)}</span>;
  }
  return (
    <div className={cx("sum-aloud", compact && "is-compact")}>
      {text && <p role="status">{text}</p>}
      {act}
    </div>
  );
}

/** The server's sentence as it is (a window too long in the page's words, with how long one may
 * be), then what can be done about it. */
/** No language is set for the whole Wavescribe and the page's own doesn't apply: the summary asks
 * which one to write in, where it would be, and is asked for again in it. Nothing is chosen for
 * the reader; their own languages come first in the list. */
function AskLanguage({ job }: { job: Job }) {
  const [lang, setLang] = useState("");
  const id = useId();
  const write = () => {
    if (lang) void askSummary(job.choice, job.stations, job.followed, lang);
  };
  return (
    <form
      className="sum-ask"
      onSubmit={(e) => {
        e.preventDefault();
        write();
      }}
    >
      <label className="sum-said" htmlFor={id}>
        {T.summaryAskLang}
      </label>
      <div className="sum-ask-row">
        <LangPicker id={id} value={lang} onChange={setLang} options={offerLanguages()} />
        <Button type="submit" size="sm" variant="primary" disabled={!lang}>
          {T.summaryWrite}
        </Button>
      </div>
      <p className="sum-cost">
        {S.manage ? (
          <>
            {T.summaryLangWhereHere} <a href="#/settings/languages">{T.languagesAndModels}</a>.
          </>
        ) : (
          T.summaryLangWhere
        )}
      </p>
    </form>
  );
}

function Failed({ f, again }: { f: Failure; again: () => void }) {
  return (
    <div className="sum-failed">
      <p className="sum-said" dir="auto">
        {f.maxMinutes ? T.windowFar(f.maxMinutes / 60, S.canControl) : f.text}
      </p>
      {f.kind === "off_here" && <p className="sum-cost">{T.summaryOffWhat.remote_off}</p>}
      {f.kind === "unavailable" && <OffWhat code={f.code} />}
      {f.retry && <Again f={f} again={again} variant="secondary" />}
    </div>
  );
}

/** Try again; while the server is busy, not before the time it gave, which the button names to
 * the second: it can be pressed from that second on. A browser slows the timers of a tab left in
 * the background, so coming back to the tab looks at the clock again. */
function Again({
  f,
  again,
  variant,
}: {
  f: Failure;
  again: () => void;
  variant: "secondary" | "ghost";
}) {
  const [, tick] = useState(0);
  const wait = retryWait(f.retryAt, Date.now());
  useEffect(() => {
    if (wait <= 0) return;
    const look = () => tick((n) => n + 1);
    const t = setTimeout(look, wait + 20); // a timer may run a moment early: just past the second
    document.addEventListener("visibilitychange", look);
    return () => {
      clearTimeout(t);
      document.removeEventListener("visibilitychange", look);
    };
  }, [wait > 0, f.retryAt]);
  return (
    <Button size="sm" variant={variant} icon="refresh" disabled={wait > 0} onClick={again}>
      {wait > 0 ? <span className="num">{T.tryAgainAt(hms(f.retryAt))}</span> : T.tryAgain}
    </Button>
  );
}

export function AnswerView({ a, took }: { a: Answer; took: number | null }) {
  const v = shown(a);
  const uid = useId();
  const by = answeredBy(a);
  const foot = [
    took != null ? T.took(Math.max(1, Math.round(took / 1000))) : null,
    by ? `${by.text.replace(/^Answered/, "answered")} ${by.model}` : a.model,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <>
      {v.notice && <p className="sum-notice">{v.notice}</p>}
      <ReadAloud a={a} />
      {a.alerts.length > 0 && <WindowAlerts a={a} />}
      {v.points.length ? (
        <ol className="sum-points">
          {v.points.map((p, i) => (
            <PointView key={i} p={p} a={a} />
          ))}
        </ol>
      ) : (
        v.sentences && <p className="sum-said sum-outcome">{v.sentences}</p>
      )}
      {v.unread.length > 0 && (
        <p className="sum-unread" dir="auto">
          {T.notRead(v.unread.map(([n, why]) => `${n} (${why})`).join(", "))}
        </p>
      )}
      {a.sources.length > 0 && (
        <details className="turn-srcs sum-srcs">
          <summary>{T.linesItRests(a.sources.length)}</summary>
          <ol>
            {a.sources.map((s) => (
              <SourceRow key={s.n} s={s} id={`${uid}-src-${s.n}`} flash={false} open={openLine} />
            ))}
          </ol>
        </details>
      )}
      {foot && <p className="sum-foot num">{foot}</p>}
    </>
  );
}

function PointView({ p, a }: { p: Point; a: Answer }) {
  const by = saidBy(p, a);
  return (
    <li className="sum-point">
      {by && (
        <p className="sum-who" dir="auto" title={by}>
          {by}
        </p>
      )}
      <p className="sum-text" dir="auto" lang={a.language}>
        {p.text}
      </p>
      <Lines links={linksOf(p, a)} />
    </li>
  );
}

/** The times of the lines a point rests on, each opening its line in the transcript. */
function Lines({ links }: { links: Link[] }) {
  if (!links.length) return null;
  // Two lines in the same minute are told apart by their seconds.
  const minutes = links.map((l) => whenLabel(l.t));
  const label = new Set(minutes).size < minutes.length ? hms : whenLabel;
  return (
    <p className="sum-lines">
      <span className="sum-from">{T.from}</span>
      {links.map((l) => {
        const who = l.who || S.byId[l.station]?.name || l.station;
        const at = label(l.t);
        return Object.hasOwn(S.byId, l.station) ? (
          <button
            key={l.n}
            type="button"
            className="sum-line num"
            onClick={() => openLine(l.station, l.id)}
            aria-label={T.lineAt(who, at)}
            title={T.showInTranscript}
          >
            {l.who ? `${l.who} ${at}` : at}
          </button>
        ) : (
          <span key={l.n} className="sum-line is-static num">
            {l.who ? `${l.who} ${at}` : at}
          </span>
        );
      })}
    </p>
  );
}

/** What a station is talking about now: under its column's head, so the transcript keeps its
 * place, until put away. */
export function NowLine({ id }: { id: string }) {
  useTopics(`now:${id}`, "prefs");
  const job = Now[id];
  if (!job) return null;
  const a = job.answer;
  const v = a ? shown(a) : null;
  const close = (
    <Button
      size="sm"
      variant="ghost"
      icon="close"
      aria-label={T.nowClose}
      title={T.nowClose}
      onClick={() => dropNow(id)}
    />
  );
  return (
    <div className="col-now" aria-busy={job.state === "working"}>
      {job.state === "working" ? (
        <div className="col-now-row">
          <p className="col-now-wait">
            {T.nowWorking} <Elapsed since={job.asked} />
          </p>
          <Button size="sm" variant="ghost" onClick={() => dropNow(id)}>
            {T.cancel}
          </Button>
        </div>
      ) : job.state === "failed" && job.failure ? (
        <div className="col-now-row">
          <p className="col-now-said" dir="auto">
            {job.failure.text}
          </p>
          {job.failure.retry && <Again f={job.failure} again={() => askNow(id)} variant="ghost" />}
          {close}
        </div>
      ) : a && v ? (
        <>
          <div className="col-now-row">
            <div className="col-now-body">
              {v.points.length ? (
                v.points.map((p, i) => (
                  <div key={i} className="col-now-point">
                    <p className="col-now-text" dir="auto" lang={a.language}>
                      {p.text}
                    </p>
                    <Lines links={linksOf(p, a)} />
                  </div>
                ))
              ) : (
                <p className="col-now-said">{v.sentences}</p>
              )}
            </div>
            {close}
          </div>
          {v.notice && <p className="col-now-notice">{v.notice}</p>}
          <ReadAloud a={a} compact />
        </>
      ) : null}
      <p className="sr-only" role="status">
        {job.state === "working"
          ? T.nowWorking
          : job.state === "failed"
            ? job.failure?.text
            : v
              ? (v.points[0]?.text ?? v.sentences)
              : ""}
      </p>
    </div>
  );
}

/** The alerts announced in the window, each once and quietly: the alerts list has them in full,
 * and a summary must not look like one. */
function WindowAlerts({ a }: { a: Answer }) {
  return (
    <div className="sum-alerts">
      <p className="sum-label">{T.alertsInWindow}</p>
      <ul>
        {a.alerts.map((al) => {
          const lang = Object.keys(al.summaries || {}).find(
            (l) => l.split("-")[0] === a.language.split("-")[0],
          );
          const words = (lang && al.summaries?.[lang]) || al.quote || "";
          const where = (al.names?.length ? al.names : names(al.stations)).join(", ");
          const sev = SEV_WORD[al.severity as keyof typeof SEV_WORD] || al.severity;
          const head = (
            <span className="num">
              {hm(al.announced_at)} · {sev} · {human(al.rule)} · <span dir="auto">{where}</span>
            </span>
          );
          // The quote itself has what matched marked, as in the alerts; a translation doesn't.
          const quoted =
            !!al.quote && words === al.quote && SEVERITIES.includes(al.severity as Severity);
          const body = words && (
            <span className="sum-alert-words" dir="auto">
              {quoted ? quoteWords(words, quoteSpans(al), al.severity as Severity) : words}
            </span>
          );
          const station = al.stations[0];
          return (
            <li key={al.id}>
              {al.segment_id != null && station && Object.hasOwn(S.byId, station) ? (
                <button
                  type="button"
                  className="sum-alert"
                  onClick={() => openLine(station, al.segment_id!)}
                  title={T.showInTranscript}
                >
                  {head}
                  {body}
                </button>
              ) : (
                <p className="sum-alert">
                  {head}
                  {body}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
