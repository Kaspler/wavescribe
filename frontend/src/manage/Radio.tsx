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
import { type Any, ApiError, v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { ConfirmTick, ConfirmedLine, type KindOfRadio, WaitingLines } from "./Confirm";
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
import type { RadioView } from "../radio/data";
import { scanDone } from "../radio/look";
import { heldByRegion } from "../radio/setup/receivers";
import { EarTakeSetting } from "../radio/EarTakeSetting";
import { askCard } from "../shell/cardAsk";
import { daysOf, foundLine, kindLabel, kindWords } from "../lib/kinds";
import { chosenDays, KEPT_COLS, keptFoot, keptKinds, keptRow } from "./kept";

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

/** The radio view and the scan in progress, shared by the pages about radio. */
export function useRadio() {
  const [job, setJob] = useState<Any | null>(null);
  const running = !!job && !["done", "error"].includes(job.phase);
  // receivers change elsewhere too (stations started, retuned); a scan asks for itself instead
  const {
    data: v,
    error,
    reload,
  } = usePoll(
    async () => (await v1("GET", "/api/v1/radio")) as unknown as RadioView,
    running ? null : 10000,
  );
  const scan = usePoll(() => v1("GET", "/api/v1/radio/scan"), 800, { on: running });
  useEffect(() => {
    if (v?.scan) setJob(v.scan);
  }, [v]);
  useEffect(() => {
    if (!scan.data) return;
    setJob(scan.data.scan);
    if (scan.data.scan && ["done", "error"].includes(scan.data.scan.phase)) reload();
  }, [scan.data]);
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
                const r = await v1("POST", "/api/v1/radio/region", {
                  body: { region: e.target.value },
                });
                await reload();
                // What it did to what was found, in the server's words, else that it changed.
                toast(r.says ?? "Region changed");
              })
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
  const { data } = usePoll(() => v1("GET", "/api/v1/stations"), null, { key: n });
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
      // what the server warns of what it swept, in its words (over medium wave: that it offers no
      // stations there yet, and how to add one)
      text = scanDone(text, job);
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

function Kept({ v, reload }: { v: Any; reload: () => Promise<void> }) {
  // Every kind the server keeps a policy for, in its order; broadcast's is the row above.
  const classes = keptKinds(v.policies);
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
                await v1("DELETE", "/api/v1/radio/policy");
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
        <Table caption="What's kept of each kind of radio" cols={KEPT_COLS}>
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
      <p className="m-hint">{keptFoot(confs?.kind_rules, classes)}</p>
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
  const { value, options, hearable, line, found } = keptRow(confs?.kind_rules, cls, p.text_days);
  const label = kindLabel(confs?.kind_names, cls, confs?.kinds?.[cls]?.name);
  const set = async (changes: Any) => {
    setSaid(null);
    try {
      await v1("POST", "/api/v1/radio/policy/{cls}", {
        params: { cls: cls as KindOfRadio },
        body: changes,
      });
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
            onChange={(e) => set({ text_days: chosenDays(e.target.value) })}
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
