// Look around (look.ts): where to look (#/radio/look: the groups of bands, as the radio view
// names and orders them; choosing asks nothing), and at the head of the dial what a look is doing (who looks,
// what it waits for, Stop) or what the last one found, each group a way to its finds. The
// server's own sentence as it is; no time at all where the server can't tell one. Nothing here
// opens by itself.
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../lib/http";
import { Button, Lamp, NeedLine, useTold } from "../components/ui";
import { FirstVisit } from "../help/FirstVisit";
import { kindName } from "../lib/kinds";
import { S } from "../lib/live";
import { go } from "../lib/router";
import { waitsForTerms } from "../lib/waitsForTerms";
import type { Band } from "../manage/bands";
import { asideRefusal } from "./aside";
import { lookNow, type RadioView, startLook, stopLook } from "./data";
import { usePoll } from "./hooks";
import {
  chosenOf,
  foundWords,
  GROUP_WHAT,
  groupNames,
  isLooking,
  LOOK_HASH,
  lookLead,
  type Look,
  type LookFind,
  type LookAround,
  endedAdvice,
  finalRuns,
  foundSeps,
  hasEdges,
  type LookGroup,
  leftLabel,
  lookingIn,
  lookingWords,
  NOTHING_FOUND,
  regionWords,
  startWords,
  stretchFound,
  stretchWords,
} from "./look";
import { SETUP_HASH } from "./none";
import { PLAN_HASH } from "./plan";
import { StretchSpectrum } from "./Spectrum";
import { bandLabel } from "../manage/bands";
import { fmtMhz, fmtRange, foundWord, type Job } from "./words";

const same = (a: Look | null, b: Look | null) => JSON.stringify(a) === JSON.stringify(b);

/** The look now or the last one, where the server can look around (`on`): asked every 2 s while
 * one runs or holds a receiver, else every 10 s so a look started elsewhere shows; never while
 * the page is hidden, and a look asked again unchanged changes nothing on the page. */
export function useLook(on: boolean, held: boolean) {
  const [fast, setFast] = useState(false);
  const poll = usePoll(lookNow, fast || held ? 2000 : 10000, on, same);
  const look = on ? (poll.data ?? null) : null;
  useEffect(() => setFast(isLooking(look)), [look?.phase]);
  return { look, reload: poll.reload };
}

/** A band's group: as the radio view says, else the first group holding its kind of radio. */
export function groupOfBand(b: Band | undefined, groups: readonly LookGroup[]): string | null {
  if (!b) return null;
  const g = (b as Band & { group?: unknown }).group;
  return typeof g === "string"
    ? g
    : (groups.find((x) => x.classes.includes(b.privacy))?.id ?? null);
}

/** The band a group's finds lead to: the one of its bands where the look found most. */
export function bandOfGroup(
  look: Look,
  group: string,
  bands: readonly Band[],
  groups: readonly LookGroup[],
): Band | null {
  const n = new Map<string, number>();
  for (const s of look.signals) if (s.band && !s.spur) n.set(s.band, (n.get(s.band) ?? 0) + 1);
  const mine = bands.filter((b) => n.has(b.id) && groupOfBand(b, groups) === group);
  return mine.sort((a, b) => (n.get(b.id) ?? 0) - (n.get(a.id) ?? 0))[0] ?? null;
}

/** The head of the dial (and of the narrow list): Look around for me, or the looking state with
 * Stop; and under it what the last look found, each group a button to its finds (`onGroup`,
 * where `leads` says it leads anywhere). */
export function LookHead({
  look,
  la = null,
  groups,
  bands,
  held,
  done = [],
  onGroup,
  leads,
  onStop,
  onStarted,
  onPick,
  phone = false,
  counts = "",
}: {
  look: Look | null;
  /** While it runs, what its sweeps found so far (news.ts countsWords): "found 3 · still there 5 ·
   * not seen 1"; empty for nothing yet, or a server without the marks' news. */
  counts?: string;
  /** Where to look, as the radio view says it: once chosen, Look around for me looks there
   * without asking again (lookingIn), saying so under it with the way to change it. */
  la?: LookAround | null;
  groups: LookGroup[];
  bands: Band[];
  /** The receivers the radio view says a look holds. */
  held: string[];
  /** The receivers whose lanes still show the stretch they finished (sweep.ts). */
  done?: string[];
  onGroup: (group: string) => void;
  leads: (group: string) => boolean;
  onStop: () => Promise<void>;
  /** A look started from here: the screen asks for the look and the radio view again. */
  onStarted?: () => Promise<unknown>;
  /** A frequency picked on a finished stretch's spectrum: shown as choosing it on the dial does. */
  onPick?: (mhz: number) => void;
  phone?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  if (look && isLooking(look)) {
    // one line of labels: who looks, what it found so far, what is left, where it looks
    const left = leftLabel(look),
      words = lookingWords(look, held, done).replace(/\.$/, "").replace(/\. /g, " · ");
    // the server's own sentence as it is, once: not again where it is the state's own words
    const note = look.note && look.note !== words ? look.note : null;
    const where = groupNames(look.looked, groups);
    return (
      <div className={`rd-lookhead is-looking${phone ? " rd-phone" : ""}`}>
        <p className="rd-lh-state" role="status">
          <Lamp state={look.phase === "waiting" ? "wait" : "speech"} />
          <span>
            <b>{words}</b>
            {counts && (
              <>
                {" "}
                · <span className="rd-lh-n">{counts}</span>
              </>
            )}
            {left && <> · {left}</>}
            {where && <> · {where}</>}
            {note && <> · {note}</>}
          </span>
        </p>
        <Button
          size="sm"
          icon="stop"
          busy={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await onStop();
            } finally {
              setBusy(false);
            }
          }}
        >
          Stop<span className="sr-only"> looking around</span>
        </Button>
        <Stretches look={look} bands={bands} onPick={onPick} />
      </div>
    );
  }
  const ended = look && (look.phase === "done" || look.phase === "error") ? look : null;
  const found = ended ? foundWords(ended, groups) : null;
  const trouble =
    ended?.phase === "error" && ended.error && ended.error !== "cancelled" ? ended.error : null;
  // found nothing where it swept: what to try (the antenna, then the gain), or, where a receiver
  // heard nothing on radio stations, the server's note alone (it says to check that antenna) and
  // the way to My setup; stopped by the person before it found anything, or nothing swept: neither
  const after = ended ? endedAdvice(ended, !!found) : null;
  // chosen before: it looks there at once, as the line under it says; the first time (or where the
  // choice can't be used now), it asks where to look, on its own page
  const again = onStarted ? lookingIn(la, groups) : null;
  const run = async (ids: string[]) => {
    setBusy(true);
    setSaid(null);
    try {
      await startLook(ids);
      await onStarted!();
      requestAnimationFrame(() =>
        requestAnimationFrame(() =>
          document.querySelector<HTMLElement>(".rd-lookhead.is-looking button")?.focus(),
        ),
      );
    } catch (e) {
      // none free but one set aside: said so, with the way to use it again; waiting for the terms
      // of use, nothing: their own panel asks
      if (!waitsForTerms(e))
        setSaid(
          e instanceof ApiError && e.code === "set_aside"
            ? asideRefusal(e.message)
            : (e as Error).message,
        );
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={`rd-lookhead${phone ? " rd-phone" : ""}`}>
      {again ? (
        <>
          <Button
            size="sm"
            variant="secondary"
            className="rd-lh-go"
            busy={busy}
            title={`Looks in ${again.words}. ${startWords(la!, [])}`}
            onClick={() => run(again.ids)}
          >
            Look around for me
          </Button>
          <p className="rd-lh-in">
            Looking in: {again.words}
            <span aria-hidden="true"> · </span>
            <a className="rd-lh-a" href={LOOK_HASH} aria-label="Change where to look">
              change
            </a>
          </p>
        </>
      ) : (
        <a className="btn btn-secondary btn-sm rd-lh-go" href={LOOK_HASH}>
          Look around for me
        </a>
      )}
      {said && (
        <p className="rd-lh-said" role="alert">
          {said}
        </p>
      )}
      {ended && (
        <p className="rd-lh-found">
          {found ? (
            <>
              {foundSeps(found).lead}
              {found.parts.map((p, i) => (
                <span key={p.id}>
                  {foundSeps(found).before(i)}
                  {leads(p.id) ? (
                    <button type="button" className="rd-link" onClick={() => onGroup(p.id)}>
                      {p.words}
                    </button>
                  ) : (
                    p.words
                  )}
                </span>
              ))}
              .
            </>
          ) : trouble ? null : ended.error === "cancelled" ? (
            "Stopped before it found anything."
          ) : (
            NOTHING_FOUND
          )}
          {trouble && <> {trouble}</>}
          {ended.note && <> {ended.note}</>}
          {after?.advice && <> {after.advice}</>}
          {after?.setup && (
            <>
              {" "}
              <a className="rd-lh-a" href={SETUP_HASH}>
                Open My setup
              </a>
            </>
          )}
          {found && (
            <>
              {" "}
              <a className="rd-lh-a rd-lh-plan" href={PLAN_HASH}>
                Stations you can add from here
              </a>
            </>
          )}
        </p>
      )}
      {ended && ended.runs.length > 0 && <Stretches look={ended} bands={bands} onPick={onPick} />}
    </div>
  );
}

/** Details: each stretch of the look, its range and bands, where it stands in plain words and,
 * once done, what it found there; a stretch's spectrum folds out under it as soon as it is swept
 * (FM's may still be settled again while its names are read). */
function Stretches({
  look,
  bands,
  onPick,
}: {
  look: Look;
  bands: Band[];
  onPick?: (mhz: number) => void;
}) {
  return (
    <details className="rd-lh-more">
      <summary>Details</summary>
      <ul className="rd-lh-runs">
        {finalRuns(look).map(({ r, i }) => {
          if (!hasEdges(r)) return null;
          const sp = look.spectra[i] ?? null,
            got = stretchFound(look, r, S.kindRules);
          const where = r.bands
            .map((id) => {
              const b = bands.find((x) => x.id === id);
              return b ? bandLabel(b) : id;
            })
            .join(", ");
          return (
            <li
              key={`${r.lo_mhz}-${r.hi_mhz}-${r.bands.join(",")}`}
              className={`rd-lh-run is-${r.state}`}
            >
              <span className="num">{fmtRange(r.lo_mhz, r.hi_mhz)} MHz</span>
              <span>{where}</span>
              <span className="rd-hint">
                {stretchWords(r)}
                {got && `: ${got}`}
              </span>
              {sp && (
                <details className="rd-lh-spec">
                  <summary>
                    Its spectrum<span className="sr-only">, {where}</span>
                  </summary>
                  <StretchSpectrum spectrum={sp} finds={look.signals} onPick={onPick} />
                </details>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

/** Stop: all of it; what it found so far stays. */
export async function stopAll(reload: () => Promise<unknown>): Promise<void> {
  await stopLook().catch(() => null);
  await reload();
}

/** Where shall I look? The groups as the radio view gives them, in its order and with its names;
 * choosing any of them asks nothing, since a sweep finds where signals are, never what they carry.
 * Look around for me starts it and goes back to Radio, its Stop focused. */
export function LookChooser({
  v,
  jobs,
  onStarted,
  phone = false,
}: {
  v: RadioView;
  jobs: Record<string, Job>;
  onStarted: () => Promise<unknown>;
  phone?: boolean;
}) {
  const la = v.look_around ?? null,
    groups = v.groups ?? [];
  const [ticked, setTicked] = useState<string[]>(() =>
    chosenOf(la).filter((id) => groups.some((g) => g.id === id)),
  );
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    head.current?.focus();
  }, []);
  const tick = (g: LookGroup, on: boolean) => {
    setSaid(null);
    setTicked((t) => (on ? [...t.filter((x) => x !== g.id), g.id] : t.filter((x) => x !== g.id)));
  };
  const start = async () => {
    setBusy(true);
    setSaid(null);
    try {
      // in the order they were ticked: the server sweeps them in that order
      await startLook(ticked.filter((id) => groups.some((g) => g.id === id)));
      await onStarted();
      go("#/radio");
      requestAnimationFrame(() =>
        requestAnimationFrame(() =>
          document.querySelector<HTMLElement>(".rd-lookhead.is-looking button")?.focus(),
        ),
      );
    } catch (e) {
      // none free but one set aside for another program: said so, with the way to use it again;
      // waiting for the terms of use, nothing: their own panel asks
      if (!waitsForTerms(e))
        setSaid(
          e instanceof ApiError && e.code === "set_aside"
            ? asideRefusal(e.message)
            : (e as Error).message,
        );
      setBusy(false);
    }
  };
  const writing = v.receivers.map((rx) => ({ rx: rx.id, names: jobs[rx.id]?.writing ?? [] }));
  // Look around for me is never greyed out for want of a choice: pressed with nothing chosen, it
  // points at the groups and says there what it needs
  const told = useTold();
  const none = !ticked.length;
  const press = () => (none ? told.tell(WHERE_ID) : start());
  return (
    <div className={`rd-la${phone ? " rd-phone" : ""}`}>
      <a className="rd-back" href="#/radio">
        ← Radio
      </a>
      <h1 className="rd-la-h" tabIndex={-1} ref={head}>
        Where shall I look?
      </h1>
      <FirstVisit screen="look" />
      <p className="rd-la-lead">{lookLead((k) => kindName(S.kindNames, k), S.kindRules)}</p>
      {la?.refused && <p className="rd-la-said bad">{la.refused.error}</p>}
      <ul
        className="rd-la-groups"
        aria-label="Where to look"
        data-need={none ? WHERE_ID : undefined}
      >
        {groups.map((g) => {
          const on = ticked.includes(g.id);
          return (
            <li key={g.id} className={`rd-la-g${on ? " on" : ""}`}>
              <label className="rd-la-gl">
                <input
                  type="checkbox"
                  checked={on}
                  disabled={busy}
                  onChange={(e) => tick(g, e.target.checked)}
                />
                <span className="rd-la-gt">
                  <b>{g.name}</b>
                  {GROUP_WHAT[g.id] && <span>{GROUP_WHAT[g.id]}</span>}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {none && told.is(WHERE_ID) && (
        <NeedLine key={told.key(WHERE_ID)} need={{ id: WHERE_ID, say: WHERE_SAY }} told />
      )}
      <div className="rd-la-go">
        <Button variant="primary" icon="eye" busy={busy} onClick={press}>
          Look around for me
        </Button>
        {la && <span className="rd-hint">{startWords(la, writing)}</span>}
      </div>
      {regionWords(v.region, v.region_source) && (
        <p className="rd-hint rd-la-region">
          <b>Where you are</b> · {regionWords(v.region, v.region_source)}{" "}
          <a className="rd-lh-a" href={SETUP_HASH}>
            Change it in My setup
          </a>
        </p>
      )}
      <p className="rd-la-said bad" role="status">
        {said}
      </p>
    </div>
  );
}

const WHERE_ID = "rd-la-where";
/** Look around for me pressed with nothing chosen. */
export const WHERE_SAY = "Choose where to look: tick one or more of these.";

/** A find's name: the station's own (RDS), else its channel on a channelled band; null for none
 * (the band's own name isn't one). */
export const findName = (s: LookFind) =>
  s.rds?.ps?.trim() || (s.channel != null && s.label ? s.label : null);

/** On the phone, where the dial is hidden: what the last look found, by group in the radio
 * view's order, every kind of radio; each find shows what is there (with what its kind allows)
 * when pressed. */
export function foundByGroup(
  look: Look,
  groups: readonly LookGroup[],
  bands: readonly Band[],
): Map<string, LookFind[]> {
  const byGroup = new Map<string, LookFind[]>();
  for (const s of look.signals) {
    if (s.spur) continue;
    const g = groupOfBand(
      bands.find((b) => b.id === s.band),
      groups,
    );
    if (g) byGroup.set(g, [...(byGroup.get(g) ?? []), s]);
  }
  return byGroup;
}

export function LookFound({
  look,
  groups,
  bands,
  onShow,
  isKept,
}: {
  look: Look;
  groups: LookGroup[];
  bands: Band[];
  onShow: (mhz: number) => void;
  isKept: (mhz: number) => boolean;
}) {
  const byGroup = foundByGroup(look, groups, bands);
  const shown = groups.filter((g) => byGroup.has(g.id));
  if (!shown.length)
    return <p className="rd-hint">{isLooking(look) ? "Nothing yet." : NOTHING_FOUND}</p>;
  return (
    <div className="rd-found">
      {shown.map((g) => (
        <section key={g.id} className="rd-found-g" aria-labelledby={`rd-found-${g.id}`}>
          <h3 className="rd-h3" id={`rd-found-${g.id}`} tabIndex={-1}>
            {g.name} · {byGroup.get(g.id)!.length}
          </h3>
          <ul className="rd-ents">
            {byGroup.get(g.id)!.map((s) => {
              const b = bands.find((x) => x.id === s.band),
                f = fmtMhz(s.mhz, b?.mode ?? s.mode),
                nm = findName(s);
              const word = foundWord(s.privacy, S.kindRules),
                sub = isKept(s.mhz) ? `${word} · your station` : word;
              return (
                <li key={s.freq_hz}>
                  <button
                    type="button"
                    className="rd-ent"
                    onClick={() => onShow(s.mhz)}
                    aria-label={`${nm ?? `${f} MHz`}, ${sub}: show it`}
                  >
                    <span className="num rd-f">{f}</span>
                    <span className="rd-ent-t">
                      {(nm || s.short) && (
                        <span className={nm ? "rd-nm" : "rd-nm un"}>{nm ?? s.short}</span>
                      )}
                      <span className="rd-sub">{sub}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
