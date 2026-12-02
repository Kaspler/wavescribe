// Radio · Caught (caught.ts): what the receivers wrote down without keeping it as a station, by
// frequency, newest first: its words, its name, tags and note (the same notes as Find's Caught
// here), Hear it where its sound is kept, and Keep by the panel's own Keep. In the panel beside the
// map (a tab, #/radio/caught) and in the list on a narrow screen (a section). Only the kinds the
// server's table lets it show now (caught.ts). Events (Events.tsx) is its map: a catch chosen here
// lights its dot there, and a dot chosen there shows its catches here.
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { Button, Check, Input, Segmented, Select, Tag, Textarea, toast } from "../components/ui";
import { playReplay } from "../lib/audio";
import { kindName } from "../lib/kinds";
import { S } from "../lib/live";
import { goToLine } from "../lib/view";
import { isoTime, whenLabel } from "../lib/time";
import { waitsForTerms } from "../lib/waitsForTerms";
import { type Band, bandLabel, placeWords } from "../manage/bands";
import { type Catch, type Note, RANGES, type Spot } from "../manage/catches";
import {
  CAUGHT_FILTER,
  CAUGHT_LINE,
  caughtBands,
  caughtLead,
  caughtSettings,
  caughtWhy,
  type CaughtFilter,
  caughtSpots,
  emptyWords,
  hiddenBy,
  noWords,
  soundOf,
  timesWords,
  wordsOf,
} from "./caught";
import { caughtList, radioNotes, saveNote } from "./data";
import { catchLine } from "./links";
import { caughtCtx, ctxOn } from "./CtxMenu";
import { usePoll } from "./hooks";
import { SettingSays } from "./need";
import { fmtMhz } from "./words";

/** How often what was caught is asked for: while it is shown, and otherwise for its count. */
const SHOWN_MS = 10000,
  HIDDEN_MS = 60000;

/** What was caught and noted, asked for as Find's Caught here asks: every 10 s while shown; How
 * far back and the two filters are the tab's own, as long as the page is open. */
export function useCaught(shown: boolean) {
  const [hours, setHours] = useState(24);
  const [filter, setFilter] = useState<CaughtFilter>(CAUGHT_FILTER);
  const list = usePoll(() => caughtList(hours), shown ? SHOWN_MS : HIDDEN_MS);
  const notes = usePoll(radioNotes, HIDDEN_MS);
  // a range chosen: asked again at once
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    list.reload();
  }, [hours]);
  const now = Date.now() / 1000;
  // the kinds Caught shows now: the server's table (offers.ts)
  const rules = S.kindRules;
  const spots = list.data
    ? caughtSpots(list.data, notes.data ?? [], hours, now, filter, rules)
    : null;
  const bands = list.data ? caughtBands(list.data, hours, now, filter.band, rules) : [];
  const hidden = list.data ? hiddenBy(list.data, hours, now, filter, rules) : null;
  return {
    hours,
    setHours,
    filter,
    setFilter,
    bands,
    hidden,
    spots,
    ever: !!list.data?.length,
    error: list.error,
    notes: notes.data ?? [],
    reloadNotes: notes.reload,
  };
}

/** The name noted for a frequency (within a channel's width of it), if any. */
export function notedName(notes: readonly Note[], mhz: number): string | null {
  const n = notes.find((x) => Math.abs(x.freq_hz / 1e6 - mhz) <= 0.003 && x.name?.trim());
  return n?.name ? n.name.trim() : null;
}

/** What a note is about and says: where it is kept (the frequency it was noted at, in Hz), its
 * name, tags and note. */
export interface Noted {
  freq_hz: number;
  name: string;
  tags: string[];
  note: string;
}

/** The note at a frequency (within a channel's width of it), or an empty one to write there:
 * one store, so a name, tags and note written in Selected are Caught's, and the other way round. */
export function notedAt(notes: readonly Note[], mhz: number): Noted {
  const n = notes.find((x) => Math.abs(x.freq_hz / 1e6 - mhz) <= 0.003);
  return n
    ? {
        freq_hz: n.freq_hz,
        name: n.name?.trim() ?? "",
        tags: (n.tags ?? []).filter(Boolean),
        note: n.note?.trim() ?? "",
      }
    : { freq_hz: Math.round(mhz * 1e6), name: "", tags: [], note: "" };
}

/** A frequency's name, tags and note where they are shown with it (Selected, the narrow list):
 * its tags and note, then "Add a name, tags or a note" (or Edit), the same form as in Caught,
 * which closes back onto the button that opened it. */
export function NoteBlock({
  n,
  f,
  onNoted,
}: {
  n: Noted;
  f: string;
  onNoted: () => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const edit = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  useEffect(() => {
    if (!editing && was.current) edit.current?.focus();
    was.current = editing;
  }, [editing]);
  const noted = !!(n.name || n.note || n.tags.length);
  return (
    <div className="rd-noted">
      {editing ? (
        <NoteForm
          s={n}
          f={f}
          onDone={async (saved) => {
            setEditing(false);
            if (saved) await onNoted();
          }}
        />
      ) : (
        <>
          {n.tags.length > 0 && (
            <span className="rd-cg-tags">
              {n.tags.map((t) => (
                <Tag key={t}>{t}</Tag>
              ))}
            </span>
          )}
          {n.note && (
            <p className="rd-cg-note" dir="auto">
              {n.note}
            </p>
          )}
          <button ref={edit} type="button" className="rd-link" onClick={() => setEditing(true)}>
            {noted ? "Edit name, tags and note" : "Add a name, tags or a note"}
          </button>
        </>
      )}
    </div>
  );
}
export type CaughtData = ReturnType<typeof useCaught>;

/** Events' choice, as Caught shows it: the catches chosen (on the map or here), choosing one here
 * by its time, `reveal` counting choices made on the map (the first catch chosen comes into view),
 * and whether How far back sits over the map instead of here (beside the map, in Events). */
export interface CaughtPick {
  chosen: readonly number[];
  onPick: (ids: number[]) => void;
  reveal: number;
  rangeAbove?: boolean;
}

/** Where a band is watched, for Caught's empty sentence (scan.ts watchingSay): who watches what
 * whose catches show here ("C is watching Aircraft") and whether more than one does; what is said
 * of the watches whose catches never do; and the band to show (where its watch is stopped). */
export interface Watching {
  words: string | null;
  many: boolean;
  apart: string | null;
  band: { name: string; show: () => void } | null;
}

/** `onKeep`: keeps a frequency with the one Keep, with what was caught there and its noted name;
 * `isKept`: a frequency kept since, which offers no Keep; `onGo`: shows what is there now, as Go
 * to does (the narrow list). With nothing to list: `watching`, the watches running now, with
 * their band; else `onWatch`, a band to watch shown where it is started. */
export function CaughtList({
  c,
  bands,
  onKeep,
  isKept,
  onGo,
  watching = null,
  onWatch,
  phone = false,
  pick,
  map,
}: {
  c: CaughtData;
  bands: Band[];
  onKeep?: (s: Spot) => void;
  isKept?: (mhz: number) => boolean;
  onGo?: (mhz: number) => void;
  watching?: Watching | null;
  onWatch?: () => void;
  phone?: boolean;
  pick?: CaughtPick;
  /** Between the filters and the list: Events' rows, in the narrow list. */
  map?: ReactNode;
}) {
  const range = RANGES.find(([h]) => h === c.hours)?.[1].toLowerCase() ?? "";
  // a band in the words the page names it by
  const named = (id: string) => {
    const b = bands.find((x) => x.id === id);
    return b ? bandLabel(b) : id;
  };
  const by = c.hidden && { band: c.hidden.band && named(c.hidden.band), speech: c.hidden.speech };
  // a dot chosen on the map: its first catch comes into view here
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!pick?.reveal) return;
    root.current?.querySelector<HTMLElement>(".rd-cg-catch.is-sel")?.scrollIntoView({
      block: "nearest",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [pick?.reveal]);
  return (
    <div className={`rd-cg${phone ? " rd-cg-phone" : ""}`} ref={root}>
      {phone ? (
        // one line on a phone; which kinds aren't listed, and why, behind its "?"
        <details className="rd-hint rd-cg-lead rd-cg-why">
          <summary title="Which kinds aren't listed, and why">
            {CAUGHT_LINE}{" "}
            <span className="rd-cg-why-q" aria-hidden="true">
              ?
            </span>
            <span className="sr-only">Which kinds aren't listed, and why</span>
          </summary>
          {caughtWhy((c) => kindName(S.kindNames, c), S.kindRules)}
          {caughtSettings((c) => kindName(S.kindNames, c), S.kindRules).map((said) => (
            <Fragment key={said}>
              {" "}
              <SettingSays says={said} />
            </Fragment>
          ))}
        </details>
      ) : (
        <p className="rd-hint rd-cg-lead">
          {caughtLead((c) => kindName(S.kindNames, c), S.kindRules)}
          {caughtSettings((c) => kindName(S.kindNames, c), S.kindRules).map((said) => (
            <Fragment key={said}>
              {" "}
              <SettingSays says={said} />
            </Fragment>
          ))}
          {pick &&
            " Choose one by its time to see it on the map, or a dot on the map to see it here."}
        </p>
      )}
      <div className="rd-cg-filters">
        {!pick?.rangeAbove && (
          <Segmented
            label="How far back"
            value={String(c.hours)}
            onChange={(x) => c.setHours(+x)}
            options={RANGES.map(([h, l]) => ({ value: String(h), label: l }))}
          />
        )}
        {(c.bands.length > 1 || c.filter.band) && (
          <Select
            aria-label="Band"
            value={c.filter.band ?? ""}
            onChange={(e) => c.setFilter({ ...c.filter, band: e.target.value || null })}
            options={[
              ["", "All bands"],
              ...c.bands.map((id) => [id, named(id)] as [string, string]),
            ]}
          />
        )}
        <Check
          checked={c.filter.speech}
          onChange={(speech) => c.setFilter({ ...c.filter, speech })}
        >
          With speech only
        </Check>
      </div>
      {map}
      {!c.spots ? (
        <p className="rd-hint">
          {c.error ? `What was caught can't be shown: ${c.error}` : "Loading…"}
        </p>
      ) : c.spots.length ? (
        <ul className="rd-cg-list">
          {c.spots.map((s) => (
            <SpotItem
              key={s.freq_hz}
              s={s}
              place={placeWords(s, bands)}
              onKeep={isKept?.(s.mhz) ? undefined : onKeep}
              kept={!!isKept?.(s.mhz)}
              onGo={onGo}
              onNoted={c.reloadNotes}
              pick={pick}
            />
          ))}
        </ul>
      ) : (
        <p className="rd-hint rd-cg-empty">
          {emptyWords(
            range,
            c.ever,
            watching?.words ?? null,
            !!watching?.many,
            watching?.apart ?? null,
            by || null,
          )}
          {watching?.band ? (
            <>
              {" "}
              <button type="button" className="rd-link" onClick={watching.band.show}>
                Show {watching.band.name}
              </button>
            </>
          ) : (
            !watching &&
            !c.ever &&
            onWatch && (
              <>
                {" "}
                <button type="button" className="rd-link" onClick={onWatch}>
                  Watch a band
                </button>
              </>
            )
          )}
        </p>
      )}
    </div>
  );
}

const FIRST = 1;

function SpotItem({
  s,
  place,
  onKeep,
  kept,
  onGo,
  onNoted,
  pick,
}: {
  s: Spot;
  place: string;
  onKeep?: (s: Spot) => void;
  kept: boolean;
  onGo?: (mhz: number) => void;
  onNoted: () => Promise<void>;
  pick?: CaughtPick;
}) {
  const [all, setAll] = useState(false);
  const [editing, setEditing] = useState(false);
  const edit = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  // the form closes back onto the button that opened it
  useEffect(() => {
    if (!editing && was.current) edit.current?.focus();
    was.current = editing;
  }, [editing]);
  const f = fmtMhz(s.mhz, s.mode),
    n = s.catches.length;
  const title = s.name || place || `${f} MHz`;
  const noted = !!(s.name || s.note || s.tags.length);
  // all of them while one beyond the first is chosen (on the map)
  const open = all || s.catches.slice(FIRST).some((x) => pick?.chosen.includes(x.id));
  const shown = open ? s.catches : s.catches.slice(0, FIRST);
  return (
    <li
      className="rd-cg-spot"
      {...ctxOn((t) =>
        caughtCtx(
          `c${s.freq_hz}:${t.closest(".rd-cg-catch")?.getAttribute("data-c") ?? ""}`,
          `${title}, ${f} MHz`,
          t.closest(".rd-cg-spot"),
          t.closest(".rd-cg-catch"),
        ),
      )}
    >
      <div className="rd-cg-head" data-copy={`${f} MHz`}>
        <b dir="auto">{title}</b>
        <span className="rd-cg-sub">
          {[s.name && place, `${f} MHz`, `caught ${timesWords(n)}`].filter(Boolean).join(" · ")}
        </span>
        {(kept || s.tags.length > 0) && (
          <span className="rd-cg-tags">
            {kept && <Tag tone="good">your station</Tag>}
            {s.tags.map((t) => (
              <Tag key={t}>{t}</Tag>
            ))}
          </span>
        )}
      </div>
      <ol className="rd-cg-catches">
        {shown.map((c) => (
          <CatchItem key={c.id} c={c} label={title} pick={pick} />
        ))}
      </ol>
      {editing ? (
        <NoteForm
          s={s}
          f={f}
          onDone={async (saved) => {
            setEditing(false);
            if (saved) await onNoted();
          }}
        />
      ) : (
        s.note && (
          <p className="rd-cg-note" dir="auto">
            {s.note}
          </p>
        )
      )}
      <div className="rd-actions rd-cg-acts">
        {onKeep && (
          <Button
            size="sm"
            icon="plus"
            data-act="keep"
            data-menu="Add as a station…"
            aria-label={`Add ${f} MHz as a station…`}
            onClick={() => onKeep(s)}
          >
            Add as a station…
          </Button>
        )}
        {onGo && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Go to ${f} MHz`}
            onClick={() => onGo(s.mhz)}
          >
            Go to it
          </Button>
        )}
        {!editing && (
          <button
            ref={edit}
            type="button"
            className="rd-link"
            data-act="note"
            onClick={() => setEditing(true)}
          >
            {noted ? "Edit name, tags and note" : "Add a name, tags or a note"}
          </button>
        )}
        {n > FIRST && (
          <button
            type="button"
            className="rd-link"
            aria-expanded={open}
            onClick={() => setAll(!open)}
          >
            {open ? "Only the last" : `All ${n}`}
          </button>
        )}
      </div>
    </li>
  );
}

function CatchItem({ c, label, pick }: { c: Catch; label: string; pick?: CaughtPick }) {
  const words = wordsOf(c),
    sound = soundOf(c, S.kindRules),
    when = whenLabel(c.t_start);
  const on = !!pick?.chosen.includes(c.id);
  // Read this moment: its words in Read, in its station's column or Caught on the air
  const line = catchLine(c, (id) => !!S.byId[id], S.kindRules);
  const time = (
    <time className="num" dateTime={isoTime(c.t_start)}>
      {when}
    </time>
  );
  return (
    <li className={`rd-cg-catch${on ? " is-sel" : ""}`} data-c={c.id}>
      {pick ? (
        <button
          type="button"
          className="rd-cg-at"
          aria-pressed={on}
          onClick={() => pick.onPick([c.id])}
          aria-label={`${label} at ${when}: show it on the map`}
          title="Show it on the map: its dot and its band's row light up."
        >
          {time}
        </button>
      ) : (
        time
      )}
      <div className="rd-cg-w">
        <p dir="auto">{words ? `“${words}”` : <span className="rd-cg-none">{noWords(c)}</span>}</p>
        {line && (
          <button
            type="button"
            className="rd-link rd-cg-read"
            data-act="read"
            aria-label={`Read this moment, ${label} at ${when}`}
            onClick={() => goToLine(line.feed, line.id)}
          >
            Read this moment
          </button>
        )}
      </div>
      {sound.length > 0 && (
        <Button
          size="sm"
          variant="ghost"
          icon="play"
          data-act="hear"
          aria-label={`Hear it, ${label} at ${when}`}
          onClick={() => playReplay(sound, `${label} ${when}`)}
        >
          Hear it
        </Button>
      )}
    </li>
  );
}

function NoteForm({
  s,
  f,
  onDone,
}: {
  s: Noted;
  f: string;
  onDone: (saved: boolean) => Promise<void>;
}) {
  const [name, setName] = useState(s.name);
  const [tags, setTags] = useState(s.tags.join(", "));
  const [note, setNote] = useState(s.note);
  const [busy, setBusy] = useState(false);
  const id = `rd-cg-${s.freq_hz}`;
  const save = async () => {
    setBusy(true);
    try {
      await saveNote(s.freq_hz, {
        name: name.trim(),
        note: note.trim(),
        tags: tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      toast("Saved");
      await onDone(true);
    } catch (e) {
      if (!waitsForTerms(e)) toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form
      className="rd-cg-form"
      aria-label={`About ${f} MHz`}
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onDone(false);
        }
      }}
    >
      <label htmlFor={`${id}-name`}>Name</label>
      <Input
        id={`${id}-name`}
        autoFocus
        value={name}
        maxLength={80}
        onChange={(e) => setName(e.target.value)}
      />
      <label htmlFor={`${id}-tags`}>
        Tags <span className="rd-hint">separated by commas</span>
      </label>
      <Input id={`${id}-tags`} value={tags} onChange={(e) => setTags(e.target.value)} />
      <label htmlFor={`${id}-note`}>Note</label>
      <Textarea
        id={`${id}-note`}
        rows={2}
        value={note}
        maxLength={2000}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="rd-actions">
        <Button type="submit" size="sm" variant="primary" busy={busy}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onDone(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
