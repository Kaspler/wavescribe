// Read → Earlier: go to a moment and read what the shown stations said around it, with the
// summaries and alerts kept from before. A day (from the days they have text on), a part of the
// day or a time, or a drag across the day with its alerts marked; each column is the station's
// window around that moment (GET /api/history?station=&at=). Past summaries open in the summary
// panel as a fresh one does. At #/earlier, behind Read's Live / Earlier switch (shell/ReadBar.tsx).
import { Achievements } from "../radio/setup/AlongTheWay";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { fetchRead } from "../lib/auth";
import { langNameEn, shownLang } from "../lib/lang";
import { S } from "../lib/live";
import { P } from "../lib/prefs";
import { go } from "../lib/router";
import { emit, useTopics } from "../lib/store";
import { hm, whenLabel } from "../lib/time";
import type { Alert, Station, Utterance } from "../lib/types";
import { V } from "../lib/view";
import { Input, cx } from "../components/ui";
import { type Any, get } from "../manage/api";
import { SEV_WORD, human } from "../reading/Alerts";
import { quoteSpans } from "../reading/alertText";
import { ParaView, group, langPair } from "../reading/Column";
import { answerOf } from "../reading/digest";
import { T } from "../reading/strings";
import { SummaryPanel } from "../reading/Summary";
import { Sm } from "../reading/summaries";
import { quoteWords } from "../reading/text";
import {
  type Day,
  PARTS,
  clockOf,
  dateOf,
  dayWords,
  keptWords,
  mergeDays,
  minutesFrom,
  minutesOf,
  momentOf,
  openingMoment,
  partOf,
} from "./moments";
import { FirstVisit } from "../help/FirstVisit";
import "./shell.css";

const TZ = (() => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return "";
  }
})();
const DAYS_SHOWN = 6;

async function readJson<T>(url: string): Promise<T> {
  const r = await fetchRead(url);
  if (!r.ok) throw new Error(`${r.status}`);
  return (await r.json()) as T;
}

/** A summary kept, as GET /api/digest/past lists it. */
interface Past {
  id: number;
  request_id: string;
  made_at: number;
  scheduled: boolean;
  kind: "digest" | "now";
  language: string;
  stations: string[];
  names: Record<string, string>;
  window: { since: number; until: number; minutes: number };
  outcome: string;
  text: string;
  notice: string | null;
}

export function Earlier({ ids }: { ids: string[] }) {
  useTopics("state", "summary", "narrow", "prefs");
  const shown = ids.filter((id) => S.byId[id]);
  const key = shown.join(",");
  const [days, setDays] = useState<Day[] | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [minutes, setMinutes] = useState<number | null>(null); // while dragging, before it is gone to
  const [kept, setKept] = useState<string | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [past, setPast] = useState<Past[] | null>(null);
  const [first, setFirst] = useState(shown[0] || ""); // the station chosen first when not all fit
  const area = useRef<HTMLDivElement>(null);
  const fit = useFit(area);

  useEffect(() => {
    let live = true;
    Promise.all(
      shown.map((id) =>
        readJson<{ days: Day[] }>(
          `/api/history/days?station=${encodeURIComponent(id)}${TZ ? `&tz=${encodeURIComponent(TZ)}` : ""}`,
        )
          .then((r) => r.days)
          .catch(() => [] as Day[]),
      ),
    ).then((lists) => {
      if (!live) return;
      const merged = mergeDays(lists);
      setDays(merged);
      setAt((now) => now ?? openingMoment(merged, Date.now() / 1000));
    });
    return () => {
      live = false;
    };
  }, [key]);
  useEffect(() => {
    readJson<Alert[]>("/api/alerts")
      .then(setAlerts)
      .catch(() => setAlerts([]));
    readJson<Past[]>("/api/digest/past?limit=20")
      .then(setPast)
      .catch(() => setPast([]));
  }, []);
  useEffect(() => {
    if (S.manage)
      get("/status")
        .then((s: Any) => setKept(keptWords(s?.store?.retention)))
        .catch(() => {});
  }, [S.manage]);

  const date = at == null ? null : dateOf(at);
  const mins = minutes ?? (at == null ? 0 : minutesOf(at));
  const goTo = (d: string, m: number) => {
    setMinutes(null);
    setAt(momentOf(d, m));
  };
  const dayAlerts = date ? alerts.filter((a) => dateOf(a.first_at) === date) : [];
  const list = days || [];
  const chips = list.slice(0, DAYS_SHOWN);
  const picked = date && !chips.some((d) => d.date === date) ? date : null;
  const now = Date.now() / 1000;
  const beside = !V.narrow && !!Sm.job && Sm.open;

  // A drag goes to its time once it rests a moment, not at every step.
  useEffect(() => {
    if (minutes == null || !date) return;
    const t = setTimeout(() => goTo(date, minutes), 300);
    return () => clearTimeout(t);
  }, [minutes]);

  const bar = (
    <div className="er-bar">
      <p className="er-kept">
        Go to a moment.{kept ? ` ${kept}` : ""}
        {kept && S.manage && (
          <>
            {" "}
            <a className="rd-link" href="#/settings/storage">
              Change it
            </a>
          </>
        )}
      </p>
      {days && !list.length ? (
        <p className="er-kept">
          {shown.length
            ? `Nothing is written down yet for ${shown.length === 1 ? "this station" : "these stations"}.`
            : "No station yet: once one is kept, what it says can be found here."}
        </p>
      ) : (
        <>
          <div className="er-days" role="group" aria-label="Day">
            {chips.map((d) => (
              <button
                key={d.date}
                type="button"
                className="chip chip-toggle"
                aria-pressed={d.date === date}
                onClick={() => goTo(d.date, mins)}
              >
                {dayWords(d.date, now)}
              </button>
            ))}
            {picked && (
              <button type="button" className="chip chip-toggle" aria-pressed>
                {dayWords(picked, now)}
              </button>
            )}
            {list.length > DAYS_SHOWN && (
              <label className="er-pick">
                <span className="sr-only">Pick a day</span>
                <input
                  type="date"
                  className="input"
                  min={list[list.length - 1].date}
                  max={list[0].date}
                  value={date || ""}
                  onChange={(e) => {
                    if (e.target.value) goTo(e.target.value, mins);
                  }}
                />
              </label>
            )}
          </div>
          <div className="er-time">
            <div className="er-parts" role="group" aria-label="Part of the day">
              {PARTS.map((p) => (
                <button
                  key={p.name}
                  type="button"
                  className="chip chip-toggle"
                  aria-pressed={partOf(mins) === p.name}
                  disabled={!date}
                  onClick={() => date && goTo(date, p.at)}
                >
                  {p.name}
                </button>
              ))}
            </div>
            <Input
              className="er-clock num"
              aria-label="Time"
              value={clockOf(mins)}
              key={`${at}`}
              size={5}
              disabled={!date}
              onBlur={(e) => {
                const m = minutesFrom(e.target.value);
                if (m != null && date) goTo(date, m);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              }}
            />
            <div className="er-scrub">
              <input
                type="range"
                min={0}
                max={1435}
                step={5}
                value={mins}
                disabled={!date}
                aria-label="Time of day"
                aria-valuetext={clockOf(mins)}
                onChange={(e) => setMinutes(Number(e.target.value))}
              />
              <div className="er-hours" aria-hidden>
                {[0, 6, 12, 18, 24].map((h) => (
                  <span key={h} style={{ left: `${(h / 24) * 100}%` }}>
                    {String(h).padStart(2, "0")}
                  </span>
                ))}
              </div>
              {dayAlerts.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  className={cx("er-alert", `sev-${a.severity}`)}
                  style={{ left: `${(minutesOf(a.first_at) / 1440) * 100}%` }}
                  title={`${hm(a.first_at)} · ${SEV_WORD[a.severity]} · ${human(a.rule)}`}
                  aria-label={`Go to the alert at ${hm(a.first_at)}: ${human(a.rule)}`}
                  onClick={() => setAt(a.first_at)}
                />
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );

  // As many columns as fit at a readable width; the chips choose which leads when not all do.
  const lead = shown.includes(first) ? first : shown[0];
  const cols = [lead, ...shown.filter((id) => id !== lead)]
    .filter(Boolean)
    .slice(0, V.narrow ? 1 : fit);
  return (
    <div className={cx("er", beside && "has-sum")}>
      {beside && <SummaryPanel />}
      <div className="er-main">
        {bar}
        <FirstVisit screen="earlier" className="fv-strip" />
        {cols.length < shown.length && (
          <div className="er-which" role="group" aria-label="Station shown">
            {shown.map((id) => (
              <button
                key={id}
                type="button"
                className="chip chip-toggle"
                aria-pressed={cols.includes(id)}
                onClick={() => setFirst(id)}
                dir="auto"
              >
                {S.byId[id].name}
              </button>
            ))}
          </div>
        )}
        <div className="er-body">
          <div ref={area} className="er-cols" style={{ "--n": cols.length } as React.CSSProperties}>
            {at != null && cols.map((id) => <EarlierColumn key={id} st={S.byId[id]} at={at} />)}
          </div>
          <aside className="er-side" aria-label="Kept from before">
            <PastSummaries list={past} />
            <PastAlerts list={alerts} onGo={(a) => setAt(a.first_at)} />
            {!kept?.includes("isn't kept") && (
              <p className="er-kept">
                A line's time in the margin plays what was said, while its sound is kept.
              </p>
            )}
            <Achievements />
          </aside>
        </div>
      </div>
    </div>
  );
}

/** How many columns fit: each needs about 20 em of text plus its margin (Read's own measure). */
function useFit(ref: React.RefObject<HTMLElement | null>): number {
  const [fit, setFit] = useState(1);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const read =
        parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--read")) || 17;
      setFit(Math.max(1, Math.floor(el.clientWidth / (read * 20 + 64))));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref, P.size]);
  return fit;
}

/** One station's text around the moment, with the moment marked between its lines. */
function EarlierColumn({ st, at }: { st: Station; at: number }) {
  useTopics("prefs");
  const [rows, setRows] = useState<Utterance[] | null>(null);
  const [failed, setFailed] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let live = true;
    setFailed(false);
    readJson<Utterance[]>(
      `/api/history?station=${encodeURIComponent(st.id)}&at=${Math.round(at)}&limit=60`,
    )
      .then((r) => {
        if (live) setRows(r);
      })
      .catch(() => {
        if (live) {
          setRows([]);
          setFailed(true);
        }
      });
    return () => {
      live = false;
    };
  }, [st.id, at]);
  const paras = useMemo(() => group(rows || []), [rows]);
  const mark = paras.findIndex((p) => p.start != null && p.start >= at);
  useLayoutEffect(() => {
    const b = body.current,
      m = b?.querySelector<HTMLElement>(".er-at");
    if (b && m)
      b.scrollTop +=
        m.getBoundingClientRect().top - b.getBoundingClientRect().top - b.clientHeight / 3;
    else if (b) b.scrollTop = b.scrollHeight;
  }, [paras]);
  const shown = shownLang(st, P.lang);
  const marker = (
    <div className="er-at" role="separator" aria-label={`${hm(at)}`}>
      <span className="num">{whenLabel(at)}</span>
    </div>
  );
  return (
    <section className="er-col" aria-label={`${st.name}, around ${whenLabel(at)}`}>
      <header className="er-col-head">
        <h2 dir="auto">{st.name}</h2>
        <span>{langPair(st)}</span>
      </header>
      <div ref={body} className="transcript er-text" tabIndex={0}>
        <div className="transcript-inner">
          {rows == null ? (
            <p className="col-empty">Loading…</p>
          ) : failed ? (
            <p className="col-empty">Couldn't read this station's text. Try again in a moment.</p>
          ) : !paras.length ? (
            <p className="col-empty">Nothing written down around then.</p>
          ) : (
            paras.map((p, i) => (
              <div key={p.utts[0].key}>
                {i === mark && marker}
                <ParaView para={p} st={st} shown={shown} src={P.src} channel={false} />
              </div>
            ))
          )}
          {rows && paras.length > 0 && mark === -1 && marker}
        </div>
      </div>
    </section>
  );
}

const pastTitle = (p: Past) =>
  p.kind === "now"
    ? `What ${Object.values(p.names)[0] || "it"} was talking about`
    : p.scheduled
      ? "Scheduled summary"
      : "Summary";

/** The summaries kept, newest first; one opens in the summary panel, as a fresh one does. */
function PastSummaries({ list }: { list: Past[] | null }) {
  const open = async (p: Past) => {
    const one = await readJson<unknown>(`/api/digest/past/${p.id}`).catch(() => null);
    const answer = answerOf(one);
    if (!answer) return;
    Sm.job = {
      id: p.request_id,
      stations: answer.stations,
      choice: { kind: "since", at: answer.window.since, until: answer.window.until },
      asked: p.made_at * 1000,
      took: null,
      state: "done",
      cancel: null,
      answer: { ...answer, id: p.request_id },
      failure: null,
      speak: false,
    };
    Sm.open = true;
    emit("summary");
    if (V.narrow) go("#/summary");
  };
  return (
    <section className="er-list">
      <h3>Summaries</h3>
      {list == null ? (
        <p className="er-kept">Loading…</p>
      ) : !list.length ? (
        <p className="er-kept">None kept yet.</p>
      ) : (
        <ul>
          {list.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => void open(p)}>
                <time className="num">{whenLabel(p.made_at)}</time>
                <span>
                  <b>{pastTitle(p)}</b>
                  <span>
                    {[
                      hm(p.window.since) + "–" + hm(p.window.until),
                      Object.values(p.names).join(", "),
                      `in ${langNameEn(p.language)}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {p.outcome !== "points" && p.notice && <span>{p.notice}</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The alerts kept, newest first; one goes to its moment. What matched is marked in each quote,
 * and one kept while its rule was muted says so, quieter (lib/mutes.ts). */
function PastAlerts({ list, onGo }: { list: Alert[]; onGo: (a: Alert) => void }) {
  return (
    <section className="er-list">
      <h3>Alerts</h3>
      {!list.length ? (
        <p className="er-kept">None.</p>
      ) : (
        <ul>
          {list.slice(0, 40).map((a) => {
            const muted = a.status === "muted";
            return (
              <li key={a.id} className={cx(muted && "is-muted")}>
                <button type="button" onClick={() => onGo(a)}>
                  <time className="num">{whenLabel(a.first_at)}</time>
                  <span>
                    <b>
                      <span className={cx("sev", `sev-${a.severity}`)}>
                        <i aria-hidden="true" />
                        {SEV_WORD[a.severity]}
                      </span>
                      {human(a.rule)}
                      {muted && <span className="er-muted">{T.muted}</span>}
                    </b>
                    <span dir="auto">
                      {a.stations.map((s) => S.byId[s]?.name || s).join(", ")} · “
                      {quoteWords(a.quote, quoteSpans(a), a.severity)}”
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
