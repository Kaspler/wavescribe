// Found, beside Your stations and Caught (found.ts): every place where something was found and
// every place saved by hand, newest first, each with its band, what was learnt about it and its
// state ("on the air", "quiet", "not seen since 14:02", "saved by you"); a band filter; ticks for
// Add as stations (the plan sheet, with them ticked), Check again (a walk over their windows only)
// and Forget. A row's click shows it on the scale and in Selected; Enter or a double-click hears it.
import { useState } from "react";
import { ApiError } from "../lib/http";
import { Button, Check, Select, toast } from "../components/ui";
import { S } from "../lib/live";
import { whenLabel } from "../lib/time";
import { type Band, bandLabel } from "../manage/bands";
import { foundCalls } from "./found";
import { type FoundList as Found, foundBands, foundName, type FoundRow, foundState } from "./found";
import { usePoll } from "../lib/poll";
import { quiet } from "./offers";
import { choosePlanFinds, PLAN_HASH } from "./plan";
import { fmtMhz } from "./words";

const SHOWN_MS = 10000,
  HIDDEN_MS = 60000;

/** Found's list, asked for often while its tab is open, and the rows ticked: kept by the screen,
 * so a row's click (which shows it under Selected) doesn't lose them. */
export function useFound(shown: boolean) {
  const [band, setBand] = useState<string | null>(null);
  const [ticked, setTicked] = useState<number[]>([]);
  // asked again at once for a band chosen, and as the tab opens
  const list = usePoll<Found | null>(() => foundCalls.list(band), shown ? SHOWN_MS : HIDDEN_MS, {
    key: `${band}|${shown}`,
  });
  return {
    band,
    setBand,
    list: list.data,
    error: list.error,
    reload: list.reload,
    ticked,
    setTicked,
  };
}
export type FoundData = ReturnType<typeof useFound>;

export function FoundList({
  f,
  bands,
  onShow,
  onHear,
  onChecked,
}: {
  f: FoundData;
  bands: readonly Band[];
  /** Shows a place on the scale and in Selected. */
  onShow: (mhz: number) => void;
  /** Hears a place, by the one hearing panel's rules. */
  onHear: (mhz: number, name: string | null) => void;
  /** Check again started a look: the screen follows it. */
  onChecked: () => void;
}) {
  const { ticked, setTicked } = f;
  const [busy, setBusy] = useState<string | null>(null);
  const rows = f.list?.rows ?? [];
  const tick = (id: number, on: boolean) =>
    setTicked((t) => (on ? [...t.filter((x) => x !== id), id] : t.filter((x) => x !== id)));
  const chosen = ticked.filter((id) => rows.some((r) => r.id === id));
  const name = (id: string) => {
    const b = bands.find((x) => x.id === id);
    return b ? bandLabel(b) : id;
  };
  const run = async (what: string, go: () => Promise<void>) => {
    setBusy(what);
    try {
      await go();
    } catch (e) {
      toast(e instanceof ApiError || e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(null);
    }
  };
  const addAll = () => {
    choosePlanFinds(chosen.map(String));
    location.hash = PLAN_HASH;
  };
  const checkAll = () =>
    run("check", async () => {
      await foundCalls.check(chosen);
      onChecked();
    });
  const forgetAll = () =>
    run("forget", async () => {
      for (const id of chosen) await foundCalls.forget(id);
      setTicked([]);
      f.reload();
    });
  const head = (
    <div className="rd-fd-head">
      <Select
        aria-label="Band"
        value={f.band ?? ""}
        onChange={(e) => f.setBand(e.target.value || null)}
        options={[
          ["", "All bands"],
          ...foundBands(rows).map((b): [string, string] => [b, name(b)]),
        ]}
      />
    </div>
  );
  if (!f.list)
    return (
      <div className="rd-fd">
        {head}
        <p className="rd-hint">{f.error ? `Found can't be shown: ${f.error}` : "Loading…"}</p>
      </div>
    );
  return (
    <div className="rd-fd">
      {head}
      {chosen.length > 0 && (
        <div className="rd-actions rd-fd-acts" role="group" aria-label={`${chosen.length} chosen`}>
          <Button size="sm" icon="plus" onClick={addAll}>
            Add as stations
          </Button>
          <Button
            size="sm"
            variant="secondary"
            icon="refresh"
            busy={busy === "check"}
            onClick={checkAll}
          >
            Check again
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon="trash"
            busy={busy === "forget"}
            onClick={forgetAll}
          >
            Forget
          </Button>
        </div>
      )}
      {rows.length ? (
        <ul className="rd-fd-list">
          {rows.map((r) => (
            <Row
              key={r.id}
              r={r}
              band={r.band ? name(r.band) : null}
              on={ticked.includes(r.id)}
              onTick={(v) => tick(r.id, v)}
              onShow={onShow}
              onHear={onHear}
            />
          ))}
        </ul>
      ) : (
        <p className="rd-hint">
          {f.band ? "Nothing found on this band yet." : "Nothing found yet."}
        </p>
      )}
    </div>
  );
}

function Row({
  r,
  band,
  on,
  onTick,
  onShow,
  onHear,
}: {
  r: FoundRow;
  band: string | null;
  on: boolean;
  onTick: (v: boolean) => void;
  onShow: (mhz: number) => void;
  onHear: (mhz: number, name: string | null) => void;
}) {
  const f = fmtMhz(r.mhz, null),
    nm = foundName(r),
    state = foundState(r, whenLabel);
  const label = `${nm ? `${nm}, ` : ""}${f} MHz${band ? `, ${band}` : ""}, ${state}`;
  return (
    <li className={`rd-fd-row s-${r.state}${r.saved ? " saved" : ""}`}>
      <Check checked={on} onChange={onTick}>
        <span className="sr-only">Choose {label}</span>
      </Check>
      <span
        className="rd-fd-main"
        role="button"
        tabIndex={0}
        aria-label={`${label}. Enter hears it`}
        onClick={() => onShow(r.mhz)}
        onDoubleClick={() => onHear(r.mhz, nm)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            onHear(r.mhz, nm);
          } else if (e.key === " ") {
            e.preventDefault();
            onShow(r.mhz);
          }
        }}
      >
        <span className="rd-fd-t">
          {r.new && r.state !== "saved" && !quiet(S.kindRules, r.privacy) && (
            <b className="rd-new" aria-hidden="true">
              New
            </b>
          )}
          <span className="num">{f}</span>
          {nm && <span className="rd-fd-nm"> {nm}</span>}
        </span>
        <span className="rd-fd-s" aria-hidden="true">
          {[band, state].filter(Boolean).join(" · ")}
        </span>
      </span>
    </li>
  );
}
