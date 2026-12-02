// Radio's settings that live beside the other settings: the radio view they read (useRadio), the
// region's line and its choice (My setup's Where you are), what is kept of each kind of radio
// (Settings → Storage and privacy) and a scan's progress (My setup's Details)
// (src/wavescribe/radio/service.py).
import { useEffect, useState } from "react";
import {
  ConfirmButton,
  Field,
  Section,
  Select,
  Switch,
  Table,
  Tag,
  act,
  cx,
  toast,
} from "../components/ui";
import { type Any, ApiError, del, get, post, useEvery, useLoad } from "./api";
import { ConfirmTick, ConfirmedLine, WaitingLines } from "./Confirm";
import {
  type Act,
  type Ask,
  type Confirmations,
  type Given,
  askOf,
  asksFirst,
  daysWords,
  takingBack,
  takingBackCount,
} from "./confirmWords";
import { type Band, placeWords } from "./bands";
import type { Receiver } from "./dial";
import { heldByRegion } from "../radio/setup/receivers";
import { EarTakeSetting } from "../radio/EarTakeSetting";
import { askCard } from "../shell/cardAsk";
import { daysOf, foundLine, heardEver, keptLine, kindLabel, kindWords } from "../lib/kinds";

const REGION_NAMES: Record<string, string> = {
  cept: "Europe (CEPT)",
  "1": "Africa, Middle East, rest of Region 1",
  "2": "The Americas (Region 2)",
  "3": "Asia-Pacific (Region 3)",
  jp: "Japan",
};
const REGION_SOURCE: Record<string, string> = {
  page: "chosen here",
  config: "from the stations file",
  // Neither chosen: the time zone says where this Mac is, before the region setting (which says
  // how dates and money are written, and moves with nobody).
  zone: "guessed from this Mac's time zone: until you choose, each frequency counts as the strictest kind any region gives it",
  locale:
    "guessed from this Mac's region setting: until you choose, each frequency counts as the strictest kind any region gives it",
  // Nothing on this Mac says where it is: a plan is in use, but from nowhere, so nothing "from".
  none: "not chosen, and nothing on this Mac says where it is: until you choose, each frequency counts as the strictest kind any region gives it",
};
/** Where the region came from, said after it on the pages that list bands. */
const REGION_FROM: Record<string, string> = {
  config: ", from the stations file",
  zone: ", from this Mac's time zone",
  locale: ", from this Mac's region",
};
// Set by a region line's "Change": My setup then puts the focus on the region's choice.
let toRegion = false;

/** Where you are, as its detail says it (the band plan and where it was taken from), in one quiet
 * line, and the way to its setting, under Where you are in Radio → My setup. */
export function RegionLine({
  v,
}: {
  v: { region: string; region_source: string } | null | undefined;
}) {
  if (!v?.region) return null;
  return (
    <p className="m-hint rd-region-line">
      <b>Where you are</b> · band plan for {REGION_NAMES[v.region] || v.region}
      {REGION_FROM[v.region_source] || ""}.{" "}
      <a
        className="rd-link"
        href="#/radio/setup"
        onClick={() => {
          toRegion = true;
        }}
        aria-label="Change where you are, in Radio → My setup"
      >
        Change
      </a>
    </p>
  );
}

const days = (n: number) => (n === 1 ? "1 day" : `${+n.toFixed(1)} days`);

/** The radio view (`/api/manage/radio`), as far as the page decides on it; the rest passes through. */
export interface RadioView {
  receivers: Receiver[];
  bands: Band[];
  /** The region whose band plan applies (the Mac's own where none was chosen), and where it came
   * from: "page", "config" or "locale". */
  region: string;
  region_source: string;
  [field: string]: Any;
}

/** The radio view and the scan in progress, shared by the pages about radio. */
export function useRadio() {
  const { data: v, error, reload } = useLoad(() => get<RadioView>("/radio"));
  const [job, setJob] = useState<Any | null>(null);
  const running = !!job && !["done", "error"].includes(job.phase);
  useEffect(() => {
    if (v?.scan) setJob(v.scan);
  }, [v]);
  useEvery(
    800,
    async () => {
      const { scan } = await get("/radio/scan");
      setJob(scan);
      if (scan && ["done", "error"].includes(scan.phase)) reload();
    },
    running,
  );
  useEvery(10000, reload, !running); // receivers change elsewhere too (stations started, retuned)
  return { v, error, reload, job, setJob, running };
}

const loading = (error: string | null) => (
  <p className="m-loading">{error ? `Couldn't load the radio: ${error}` : "Loading…"}</p>
);

/** Settings → Storage and privacy: what's kept of each kind of radio. */
export function RadioKept() {
  const { v, error, reload } = useRadio();
  if (!v) return loading(error);
  return <Kept v={v} reload={reload} />;
}

// -- finding: sweep a band, list what's there ---------------------------------------------------

/** What where you are decides, said under its heading in My setup. */
export const REGION_WHY =
  "The band plan used where you are. It names each band and says what kind of radio is on it, and the kind sets what is kept and what Wavescribe asks you first.";

/** The region's choice, and the radio stations waiting on a change of it, as My setup shows it under
 * Where you are. `held`: how many radio stations the region change would make less strict, each
 * waiting for the operator's word on its own card. */
export function RegionChoice({
  v,
  reload,
  held,
}: {
  v: Any;
  reload: () => Promise<void>;
  held: number;
}) {
  useEffect(() => {
    if (!toRegion) return;
    toRegion = false;
    const el = document.getElementById("rd-region");
    if (!el) return;
    el.focus({ preventScroll: true });
    // The receivers above load on their own and push it down: it stays in view while they do.
    const centre = () => {
      if (document.activeElement === el) el.scrollIntoView({ block: "center" });
    };
    centre();
    const grows = new ResizeObserver(centre);
    for (const part of el.closest("main")?.children ?? [document.body]) grows.observe(part);
    const done = setTimeout(() => grows.disconnect(), 2000);
    return () => {
      clearTimeout(done);
      grows.disconnect();
    };
  }, []);
  return (
    <>
      <div className="m-form">
        <Field
          id="rd-region"
          label="Band plan"
          hint={
            REGION_SOURCE[v.region_source] ? `Now ${REGION_SOURCE[v.region_source]}.` : undefined
          }
        >
          <Select
            id="rd-region"
            value={v.region}
            onChange={(e) =>
              act(async () => {
                await post("/radio/region", { region: e.target.value });
                await reload();
              }, "Region changed")
            }
            options={v.regions.map((r: string) => [r, REGION_NAMES[r] || r])}
          />
        </Field>
        <EarTakeSetting />
      </div>
      {held > 0 && <HeldStations n={held} />}
    </>
  );
}

/** The radio stations a change of region left at their earlier, stricter kind of radio, each named
 * to open its card in Read, where the change is confirmed (the card's region guard). Counted until
 * their names are in. */
function HeldStations({ n }: { n: number }) {
  const { data } = useLoad(() => get("/stations"), [n]);
  const held = heldByRegion(data?.stations as Any[] | undefined);
  const open = (s: Any) => (
    <a
      key={s.id}
      className="rd-link"
      href={`#/s/${s.id}`}
      title="Opens its card in Read"
      onClick={() => askCard(s.id)}
    >
      {s.name}
    </a>
  );
  const names = held.map((s, i) => (
    <span key={s.id}>
      {i === 0 ? "" : i === held.length - 1 ? " and " : ", "}
      {open(s)}
    </span>
  ));
  return (
    <div className="m-note" role="status">
      <p>
        {!held.length ? (
          <>
            {n === 1 ? "One radio station keeps its" : `${n} radio stations keep their`} earlier,
            stricter kind of radio until you confirm the change on{" "}
            {n === 1 ? "its card" : "each one's card"}, in Read.
          </>
        ) : held.length === 1 ? (
          <>
            {names} keeps its earlier, stricter kind of radio until you confirm the change on its
            card.
          </>
        ) : (
          <>
            These radio stations keep their earlier, stricter kind of radio until you confirm the
            change on each one's card: {names}.
          </>
        )}
      </p>
    </div>
  );
}

export function ScanProgress({ job, bands }: { job: Any; bands: Band[] }) {
  const mmss = (s: number) =>
    `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  // A band scanned (the job names its band) is called as the page calls it; a range is said as
  // the server says it.
  const what = placeWords({ band: job.band, channel: null, label: job.what }, bands);
  let text: string;
  switch (job.phase) {
    case "starting":
      text = "Starting…";
      break;
    case "sweep":
      text = `Sweeping ${what}: step ${job.done} of ${job.total}`;
      break;
    case "watch":
      text = `Watching ${what}: ${mmss(job.done)} of ${mmss(job.total)} (${job.note || "sweeping"}), ${job.signals?.length || 0} found so far`;
      break;
    case "rds":
      text = `Reading station names: group ${job.done + 1} of ${job.total}`;
      break;
    case "done":
      text = job.learn_spurs
        ? `Learnt ${job.spurs} of the receiver's own signals in ${job.seconds} s`
        : `${what}: ${job.signals.length} signals in ${job.seconds} s`;
      break;
    default:
      text = job.error === "cancelled" ? "Scan stopped." : `The scan failed: ${job.error}`;
  }
  const busy = !["done", "error"].includes(job.phase);
  if (busy && job.paused?.length) text += `. ${job.paused.join(", ")} paused until the scan ends.`;
  return (
    <p
      className={cx(
        "m-line rd-progress",
        job.phase === "error" && job.error !== "cancelled" && "is-trouble",
      )}
      role="status"
    >
      {busy && (
        <progress
          max={job.total || 1}
          value={job.phase === "starting" ? undefined : job.done}
          aria-hidden="true"
        />
      )}
      <span>{text}</span>
    </p>
  );
}

// -- adding: a frequency found on the air becomes a station ----------------------------------------

// -- what this machine has heard ---------------------------------------------------------------

// -- what is kept of each kind of radio: the user decides -------------------------------------------

const KEEP: [string, string][] = [
  ["never", "Never: shown live only"],
  ["1", "1 day"],
  ["3", "3 days"],
  ["7", "7 days"],
  ["30", "30 days"],
  ["keep", "Like broadcast stations"],
];
/** For a kind nothing of which is heard (the server's kind_rules: no hear now or after), what is
 * kept is where and when it was found, so "shown live only" isn't what Never means. */
const keepFor = (hearable: boolean): [string, string][] =>
  hearable ? KEEP : KEEP.map(([k, l]) => [k, k === "never" ? "Not kept" : l] as [string, string]);

function Kept({ v, reload }: { v: Any; reload: () => Promise<void> }) {
  // Every kind the server keeps a policy for, in its order; broadcast's is the row above.
  const classes = Object.keys(v.policies ?? {}).filter((c) => c !== "broadcast");
  const changed = classes.some((c) => v.policies[c].changed?.length);
  const confs = (v.confirmations ?? null) as Confirmations | null;
  return (
    <Section
      id="rd-kept"
      title="What's kept of each kind of radio"
      description="You decide what Wavescribe keeps of radio that isn't broadcast, and whether it may leave this machine. The defaults are cautious, because in many countries such radio may be heard but not recorded or passed on. Choose what the law where you are allows: that's your responsibility, not Wavescribe's."
      actions={
        changed && (
          <ConfirmButton
            size="sm"
            confirm="Back to the cautious defaults"
            onConfirm={() =>
              act(async () => {
                await del("/radio/policy");
                await reload();
              }, "Back to the defaults")
            }
          >
            Defaults
          </ConfirmButton>
        )
      }
    >
      <div className="rd-kept-table">
        <Table
          caption="What's kept of each kind of radio"
          cols={[
            { label: "Kind of radio" },
            { label: "Kept for" },
            { label: "Audio kept" },
            { label: "Leaves this machine" },
          ]}
        >
          <tr>
            <td>
              <strong>{kindLabel(confs?.kind_names, "broadcast")}</strong>
              {kindWords(confs?.kind_names, "broadcast") && (
                <span className="rd-sub">{kindWords(confs?.kind_names, "broadcast")}</span>
              )}
            </td>
            <td colSpan={3} className="m-muted">
              Like any station: How long it's kept, above, applies.
              {foundLine(confs?.kind_rules, "broadcast") && (
                <span className="rd-sub rd-found-line">
                  {foundLine(confs?.kind_rules, "broadcast")}
                </span>
              )}
            </td>
          </tr>
          {classes.map((cls) => (
            <KeptRow key={cls} cls={cls} p={v.policies[cls]} confs={confs} reload={reload} />
          ))}
        </Table>
      </div>
      <p className="m-hint">
        Changes apply at once, also to what's already kept: a shorter time removes older text within
        a minute.{" "}
        {/* Each row says how long where its finds were heard is kept (found_line); this is for a server without it. */}
        {!classes.some((c) => foundLine(confs?.kind_rules, c)) &&
          'Where private radio was found is kept as long as its text: with "Never", only until Wavescribe stops, and choosing "Never" again removes what was saved of it at once. '}
        "Leaves this machine" covers the text feed, webhooks, mesh messages and other Wavescribes
        following this one. An alert carries what was said where that kind's text is kept.
      </p>
    </Section>
  );
}

/** One kind of radio: what is kept of it, and under it what it asks. Keeping more than the default
 * or letting it leave asks once for the kind: the server refuses the change until then, and its
 * sentence appears here, in place, unticked; ticking confirms and makes the change. What the person
 * chose that waits for a confirmation says so with its choices; what was confirmed can be taken
 * back here. */
function KeptRow({
  cls,
  p,
  confs,
  reload,
}: {
  cls: string;
  p: Any;
  confs: Confirmations | null;
  reload: () => Promise<void>;
}) {
  const [pending, setPending] = useState<{ ask: Ask; changes: Any } | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  // the server writes a kind's days as a number, "keep" or "never"; so does the choice here
  const d = daysOf(p.text_days);
  const value = d === null ? "keep" : d === 0 ? "never" : String(d);
  const hearable = heardEver(confs?.kind_rules, cls);
  const keep = keepFor(hearable);
  const options =
    keep.some(([k]) => k === value) || d === null
      ? keep
      : [...keep, [value, days(d)] as [string, string]];
  const label = kindLabel(confs?.kind_names, cls, confs?.kinds?.[cls]?.name);
  const line = keptLine(confs?.kind_rules, cls);
  const found = foundLine(confs?.kind_rules, cls);
  const set = async (changes: Any) => {
    setSaid(null);
    try {
      await post(`/radio/policy/${cls}`, changes);
      setPending(null);
      toast("Saved");
      await reload();
    } catch (e) {
      const ask = e instanceof ApiError ? askOf(e.data) : null;
      if (ask) setPending({ ask, changes });
      else toast((e as Error).message, true);
    }
  };
  const k = confs?.kinds?.[cls];
  const given = (Object.entries(k?.acts ?? {}) as [Act, Given][]).filter(([, g]) => g);
  const waiting = (confs?.waiting ?? []).filter((w) => w.kind === cls);
  // A time chosen that waits for its confirmation with no line of its own (from the stations file).
  const held = p.held ?? {};
  if (
    "text_days" in held &&
    !("text_days_held" in held) &&
    !waiting.some((w) => w.act === "keep_more")
  ) {
    waiting.push({
      kind: cls,
      act: "keep_more",
      line: `You chose to keep its text for ${daysWords(daysOf(held.text_days))}: it is kept for ${daysWords(d)} until you confirm you may keep more.`,
    });
  }
  const more = pending || waiting.length > 0 || given.length > 0 || said;
  return (
    <>
      <tr className={more ? "rd-kept-row has-more" : "rd-kept-row"}>
        <td>
          <span className="rd-kind">
            <strong>{label}</strong>
            {asksFirst(confs, cls) && <Tag tone="muted">asks first</Tag>}
            {p.changed?.length > 0 && (
              <Tag tone="muted" title={`Changed from the default: ${p.changed.join(", ")}`}>
                changed
              </Tag>
            )}
          </span>
          {kindWords(confs?.kind_names, cls) && (
            <span className="rd-sub">{kindWords(confs?.kind_names, cls)}</span>
          )}
        </td>
        <td data-label="Kept for">
          <Select
            aria-label={`${label}: how long it's kept`}
            value={value}
            options={options}
            onChange={(e) =>
              set({
                text_days:
                  e.target.value === "keep" || e.target.value === "never"
                    ? e.target.value
                    : +e.target.value,
              })
            }
          />
          {line && <span className="rd-sub rd-kept-line">{line}</span>}
          {found && <span className="rd-sub rd-kept-line rd-found-line">{found}</span>}
        </td>
        <td data-label="Audio kept">
          {hearable ? (
            <Switch
              label={`${label}: keep audio`}
              hideLabel
              checked={p.audio}
              onChange={(on) => set({ audio: on })}
            />
          ) : (
            <span className="m-muted">nothing to hear</span>
          )}
        </td>
        <td data-label="Leaves this machine">
          <Switch
            label={`${label}: may leave this machine`}
            hideLabel
            checked={p.export}
            onChange={(on) => set({ export: on })}
          />
        </td>
      </tr>
      {more && (
        <tr className="rd-kept-asks">
          <td colSpan={4}>
            {pending && (
              <div className="cf-ask" data-need={`confirm-${cls}`}>
                <ConfirmTick ask={pending.ask} then={() => set(pending.changes)} />
                <button type="button" className="cf-link" onClick={() => setPending(null)}>
                  Not now: leave it as it is
                </button>
              </div>
            )}
            {waiting.length > 0 && <WaitingLines lines={waiting} confs={confs} then={reload} />}
            {given.length > 0 && (
              <ul className="cf-givens" aria-label={`${label}: confirmed`}>
                {given.map(([a, g]) => (
                  <ConfirmedLine
                    key={a}
                    kind={cls}
                    act={a}
                    given={g}
                    back={takingBack(confs, cls, a)}
                    backCount={takingBackCount(confs, cls, a)}
                    onChanged={async (w) => {
                      setSaid(w);
                      await reload();
                    }}
                  />
                ))}
              </ul>
            )}
            {said && (
              <p className="cf-said" role="status">
                {said}
              </p>
            )}
          </td>
        </tr>
      )}
    </>
  );
}
