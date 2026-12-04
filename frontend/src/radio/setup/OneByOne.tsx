// The receivers one at a time, for the first run's Receivers step: for each, its antenna (the kinds
// in place, "The same kind as A", and the rare splitter that shares A's), what it does (one line,
// Change), Check it, then on to the next. Beside the open receiver, the light: each band likely,
// possible or unlikely with its antenna where it stands, as the server says. Every choice saves as
// it is made, through the same calls My setup uses.
import { useEffect, useRef, useState } from "react";
import { Button, Field, Segmented, act, cx, toast } from "../../components/ui";
import { type Any, v1 } from "../../lib/http";
import { usePoll } from "../../lib/poll";
import { useRadio } from "../../manage/Radio";
import { FirstReceiver } from "../../manage/Receivers";
import { AntennaPicture } from "../antennas/Picture";
import { usbOf } from "../usb";
import { AddOffer } from "./Add";
import { linkAntenna, saveAntenna, setupOf, useCatalogue } from "./api";
import {
  COMMON,
  ROLES,
  ROLE_ORDER,
  type Role,
  footWords,
  foldLine,
  ownOnly,
  roleLead,
  roleOf,
  roleToSend,
  sameKind,
  sharesWith,
} from "./cardWords";
import { CheckSetup } from "./Check";
import { askCheck } from "./checkRun";
import { LightSide } from "./Column";
import {
  type Antenna,
  type AntennaKind,
  type Draft,
  PLACES,
  PLACE_WORDS,
  type Place,
  type Range,
  SCALE,
  type Setup,
  antennaWords,
  scaleOf,
} from "./model";
import { SizeField, savedWords } from "./Picker";
import { freshDongles, isGone, rxEvery, rxName } from "./receivers";
import { Strip } from "./Strip";
import "../../manage/manage.css";
import "./setup.css";
import { rxColours } from "../words";

const lower = (t: string) => t.replace(/^\w/, (c) => c.toLowerCase());
const placeSaid = (a: Antenna) => (a.place ? `, ${PLACE_WORDS[a.place]}` : "");

export function ReceiversOneByOne() {
  const { v, error, reload } = useRadio();
  const [setup, setSetup] = useState<Setup | null>(null);
  // Often while no receiver is set up yet, so one plugged in shows within seconds.
  const { data: rv, reload: reloadRx } = usePoll(
    () => v1("GET", "/api/v1/receivers", { query: { scan: true } }) as Promise<Any>,
    rxEvery(setup ? setup.receivers.length : null),
  );
  const cat = useCatalogue((v as Any)?.antenna_catalogue);
  useEffect(() => {
    if (v) setSetup(setupOf(v as Any, cat));
  }, [v, cat]);
  const [open, setOpen] = useState(0);
  const [done, setDone] = useState<Record<string, boolean>>({});
  if (!v || !setup)
    return (
      <p className="m-loading">{error ? `Couldn't load the receivers: ${error}` : "Loading…"}</p>
    );
  const colours = rxColours(setup.receivers.map((r) => r.id));
  const ids = setup.receivers.map((r) => r.id);
  const devices: Any[] = rv?.devices || [];
  const tools = !!rv?.rtl_sdr;
  const inApp = !!rv?.mac_app;
  const fresh = freshDongles(rv?.dongles, devices);
  const changed = async () => {
    await Promise.all([reload(), reloadRx()]);
  };
  const look = async () => {
    await reloadRx();
  };
  if (!ids.length) {
    return (
      <div className="rc-first">
        {rv && (
          <FirstReceiver
            dongles={fresh}
            tools={tools}
            inApp={inApp}
            usb={usbOf(rv)}
            taken={[]}
            look={look}
            onAdded={changed}
            looking
          />
        )}
      </div>
    );
  }
  const finish = (i: number) => {
    setDone((d) => ({ ...d, [ids[i]]: true }));
    setOpen(i + 1 < ids.length ? i + 1 : -1);
    requestAnimationFrame(() =>
      document
        .getElementById(`rc-${ids[Math.min(i + 1, ids.length - 1)]}`)
        ?.scrollIntoView({ block: "start", behavior: "smooth" }),
    );
  };
  return (
    <div className="rc-list">
      {fresh.length > 0 && (
        <AddOffer
          dongles={fresh}
          tools={tools}
          inApp={inApp}
          taken={ids}
          look={look}
          onAdded={changed}
        />
      )}
      {setup.receivers.map((r, i) => {
        const d = devices.find((x) => x.id === r.id);
        const here = !!d && !isGone(d, rv?.dongles);
        const state = i === open ? "open" : done[r.id] ? "done" : "later";
        return (
          <ReceiverCard
            key={r.id}
            setup={setup}
            colours={colours}
            rx={r.id}
            i={i}
            ids={ids}
            d={d}
            here={here}
            state={state}
            bands={v.bands || []}
            heard={(v.heard || []).map((e: Any) => e.freq_hz / 1e6)}
            onOpen={() => setOpen(i)}
            onDone={() => finish(i)}
            onChange={changed}
          />
        );
      })}
    </div>
  );
}

function ReceiverCard({
  setup,
  colours,
  rx,
  i,
  ids,
  d,
  here,
  state,
  bands,
  heard,
  onOpen,
  onDone,
  onChange,
}: {
  setup: Setup;
  colours: Record<string, string>;
  rx: string;
  i: number;
  ids: string[];
  d: Any | undefined;
  here: boolean;
  state: "open" | "done" | "later";
  bands: Any[];
  heard: number[];
  onOpen: () => void;
  onDone: () => void;
  onChange: () => Promise<void>;
}) {
  const me = setup.receivers.find((r) => r.id === rx)!;
  const a = setup.antennas.find((x) => x.id === me.antenna) || null;
  const first = ids[0];
  const firstAnt =
    i > 0 ? setup.antennas.find((x) => x.id === setup.receivers[0]?.antenna) || null : null;
  const role = roleOf(d);
  const [check, setCheck] = useState<{ state: string; problem: boolean } | null>(null);
  // Folded, a receiver says what its check found last.
  useEffect(() => {
    if (state !== "done") return;
    askCheck(rx).then(
      ({ check: run }) =>
        setCheck(
          run
            ? {
                state: run.state,
                problem: (run.steps || []).some((s) => s.state === "problem"),
              }
            : null,
        ),
      () => setCheck(null),
    );
  }, [state, rx]);
  const said = a ? `${savedWords(a, setup.kinds)}${placeSaid(a)}` : null;
  const head = (
    <div className="rc-head">
      <span
        className={`su-chip su-chip-${rx}`}
        style={{ background: colours[rx] }}
        aria-hidden="true"
      >
        {rxName(rx)}
      </span>
      <h3 id={`rc-h-${rx}`}>Receiver {rxName(rx)}</h3>
      <span className="m-hint">
        {d?.serial ? `Serial ending ${String(d.serial).slice(-4)}` : ""}
        {d && !here ? " · not plugged in" : ""}
      </span>
      {state === "done" && (
        <button type="button" className="jy-link rc-change" onClick={onOpen}>
          Change
        </button>
      )}
    </div>
  );
  if (state === "later")
    return (
      <section id={`rc-${rx}`} className="rc is-later" aria-labelledby={`rc-h-${rx}`}>
        {head}
        <p className="m-hint rc-next">Next, once Receiver {rxName(ids[i - 1])} is done.</p>
      </section>
    );
  if (state === "done")
    return (
      <section id={`rc-${rx}`} className="rc is-done" aria-labelledby={`rc-h-${rx}`}>
        {head}
        <p className="rc-fold">{foldLine(said, role, check)}</p>
      </section>
    );
  const shared = sharesWith(a, rx, first);
  const rows = me.reach ?? null;
  const gaps: Range[] = [];
  const t = me.tunes_mhz.slice().sort((x, y) => x[0] - y[0]);
  for (let k = 1; k < t.length; k++)
    if (t[k][0] > t[k - 1][1] && t[k - 1][1] < SCALE[1])
      gaps.push([t[k - 1][1], Math.min(t[k][0], SCALE[1])]);
  const foot = footWords(i, ids, rxName);
  return (
    <section id={`rc-${rx}`} className="rc is-open" aria-labelledby={`rc-h-${rx}`}>
      {head}
      <div className="rc-body">
        <div className="rc-main">
          <h4>Its antenna</h4>
          {i > 0 &&
            firstAnt &&
            (shared ? (
              <div className="rc-same">
                <p>
                  It shares {rxName(first)}'s antenna through a splitter: one light for both, and
                  the check looks at them together.
                </p>
                <button
                  type="button"
                  className="jy-link"
                  onClick={() =>
                    act(async () => {
                      await linkAntenna(rx, null);
                      await onChange();
                    })
                  }
                >
                  It has its own antenna
                </button>
              </div>
            ) : (
              <div className="rc-same">
                <Button
                  aria-pressed={sameKind(firstAnt, a)}
                  onClick={() =>
                    act(async () => {
                      const draft: Draft = {
                        name: "",
                        kind: firstAnt.kind,
                        size_cm: firstAnt.size_cm,
                        place: firstAnt.place,
                        chargers_near: firstAnt.chargers_near,
                        filtered: firstAnt.filtered ?? null,
                        range_mhz: firstAnt.range_mhz ?? null,
                        coated_glass: firstAnt.coated_glass ?? false,
                      };
                      await saveAntenna(draft, ownOnly(a, rx) ? { id: a!.id } : { rx });
                      toast(
                        `Receiver ${rxName(rx)}: ${lower(
                          antennaWords(
                            setup.kinds.find((k) => k.key === firstAnt.kind),
                            firstAnt.size_cm,
                          ),
                        )}`,
                      );
                      await onChange();
                    })
                  }
                >
                  <span className="rc-same-t">
                    The same kind as {rxName(first)}
                    <small>
                      {savedWords(firstAnt, setup.kinds)}
                      {placeSaid(firstAnt)}
                    </small>
                  </span>
                </Button>
                <span className="m-hint">or choose its own below.</span>
              </div>
            ))}
          {!shared && <KindsInPlace setup={setup} rx={rx} a={a} onChange={onChange} />}
          {i > 0 && firstAnt && !shared && (
            <p className="rc-split">
              <button
                type="button"
                className="jy-link"
                onClick={() =>
                  act(async () => {
                    await linkAntenna(rx, firstAnt.id);
                    await onChange();
                  })
                }
              >
                It shares {rxName(first)}'s antenna through a splitter
              </button>
            </p>
          )}

          <h4>What it does</h4>
          <RoleLine rx={rx} d={d} role={role} count={ids.length} onChange={onChange} />

          <h4>Check it</h4>
          {here ? (
            <CheckSetup id={rx} onDone={onChange} />
          ) : (
            <p className="m-hint">
              Plug it in to check it: the check opens it, from its USB cable to its antenna.
            </p>
          )}
        </div>
        <LightSide
          className="rc-light"
          rx={rx}
          colours={colours}
          title={`Receiver ${rxName(rx)} · what's likely`}
          rows={a ? rows : null}
          bands={bands}
          heard={heard}
          gaps={gaps}
          tuned={me.texts?.tuned}
          place={me.texts?.place}
          scale={scaleOf(me.tunes_mhz)}
          truth={[setup.texts?.strong, setup.texts?.height]}
        />
        <div className="rc-strip">
          <Strip
            rows={a ? rows : null}
            bands={setup.bands}
            big
            rx={rx}
            colours={colours}
            scale={scaleOf(me.tunes_mhz)}
            label={a ? me.texts?.tuned || undefined : undefined}
          />
          {a && me.texts?.tuned && <p className="m-hint">{me.texts.tuned}</p>}
        </div>
      </div>
      {foot && (
        <div className="rc-foot">
          <Button variant="primary" onClick={onDone}>
            {foot}
          </Button>
        </div>
      )}
    </section>
  );
}

/** The antenna kinds in place: the usual ones, the rest one step deeper, and the chosen one's length
 * and place. Choosing saves; a receiver's own antenna is changed in place, never another's. */
function KindsInPlace({
  setup,
  rx,
  a,
  onChange,
}: {
  setup: Setup;
  rx: string;
  a: Antenna | null;
  onChange: () => Promise<void>;
}) {
  const kinds = setup.kinds;
  const k = kinds.find((x) => x.key === a?.kind) || null;
  const [which, setWhich] = useState<string | null>(null);
  const group = setup.groups.find((g) => g.key === (which ?? k?.group_key)) || null;
  const [size, setSize] = useState<number | null>(a?.size_cm ?? null);
  useEffect(() => {
    setSize(a?.size_cm ?? null);
  }, [a?.id, a?.size_cm]);
  const [range, setRange] = useState<[string, string]>(["", ""]);
  useEffect(() => {
    setRange([String(a?.range_mhz?.[0] ?? ""), String(a?.range_mhz?.[1] ?? "")]);
  }, [a?.id, a?.range_mhz?.[0], a?.range_mhz?.[1]]);
  const timer = useRef<number | undefined>(undefined);
  const later = (f: () => Promise<void>) => {
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => act(f), 450);
  };
  // Choosing saves: this receiver's own antenna changes in place; a shared or no antenna makes a new one.
  const save = async (patch: Partial<Draft>) => {
    const kind = patch.kind ?? a?.kind;
    if (!kind) return;
    const kk = kinds.find((x) => x.key === kind);
    const sameKindNow = kind === a?.kind;
    const said =
      "size_cm" in patch ? (patch.size_cm ?? null) : sameKindNow ? (a?.size_cm ?? null) : null;
    const draft: Draft = {
      name: a?.name || "",
      kind,
      // a kind with a usual length starts there; a magnetic whip starts with none said
      size_cm: kk?.size ? (said ?? (kk.size.assumed === false ? null : kk.size.default_cm)) : null,
      place: patch.place !== undefined ? patch.place : (a?.place ?? null),
      chargers_near: a?.chargers_near ?? false,
      filtered:
        "filtered" in patch ? (patch.filtered ?? null) : sameKindNow ? (a?.filtered ?? null) : null,
      range_mhz:
        "range_mhz" in patch
          ? (patch.range_mhz ?? null)
          : sameKindNow
            ? (a?.range_mhz ?? null)
            : null,
      coated_glass: patch.coated_glass ?? a?.coated_glass ?? false,
    };
    await saveAntenna(draft, ownOnly(a, rx) ? { id: a!.id } : { rx });
    await onChange();
  };
  const tileOf = (x: AntennaKind | { group: string }) => {
    const isGroup = "group" in x && !("key" in x);
    const g = isGroup ? setup.groups.find((y) => y.key === (x as { group: string }).group)! : null;
    const kx = isGroup ? null : (x as AntennaKind);
    const key = g ? `group:${g.key}` : kx!.key;
    const on = g ? group?.key === g.key : a?.kind === kx!.key;
    const pic = g ? kinds.find((y) => y.group_key === g.key)?.picture || "glass" : kx!.picture;
    return (
      <button
        key={key}
        type="button"
        className={cx("ant-tile rc-tile", on && "is-on")}
        aria-pressed={on}
        onClick={() =>
          g
            ? setWhich(g.key)
            : act(async () => {
                setWhich(null);
                await save({ kind: kx!.key });
              })
        }
      >
        <AntennaPicture
          picture={pic}
          small
          cm={kx?.size && kx.size.assumed !== false ? kx.size.default_cm : null}
        />
        <span className="ant-tile-name">{g ? g.name : kx!.name}</span>
      </button>
    );
  };
  const singles = kinds.filter((x) => !x.group);
  const common = COMMON.map((key) =>
    key === "glass"
      ? setup.groups[0]
        ? { group: setup.groups[0].key }
        : null
      : singles.find((x) => x.key === key) || null,
  ).filter((x): x is AntennaKind | { group: string } => !!x);
  const rest = [
    ...singles.filter((x) => !COMMON.includes(x.key)),
    ...setup.groups.slice(1).map((g) => ({ group: g.key })),
  ];
  const inRest = !!k && singles.some((x) => x.key === k.key && !COMMON.includes(x.key));
  return (
    <>
      <div
        className="ant-tiles rc-tiles"
        role="group"
        aria-label={`Which antenna does Receiver ${rxName(rx)} have?`}
      >
        {common.map(tileOf)}
      </div>
      {rest.length > 0 && (
        <details className="rc-more" open={inRest || undefined}>
          <summary>More kinds ({rest.length})</summary>
          <div className="ant-tiles rc-tiles">{rest.map(tileOf)}</div>
        </details>
      )}
      {group && (
        <div className="ant-which rc-which" role="group" aria-label="Which one is it?">
          <p className="ant-which-q">Which one is it?</p>
          {kinds
            .filter((g) => g.group_key === group.key)
            .map((g) => (
              <button
                key={g.key}
                type="button"
                className={cx("ant-which-opt", a?.kind === g.key && "is-on")}
                aria-pressed={a?.kind === g.key}
                onClick={() =>
                  act(async () => {
                    await save({ kind: g.key });
                    setWhich(null);
                  })
                }
              >
                <AntennaPicture picture={g.picture} small />
                <span>
                  <strong>{g.name}</strong>
                  <span className="ant-tile-sub">{g.looks}</span>
                </span>
              </button>
            ))}
        </div>
      )}
      {k && a && (
        <div className="rc-chosen">
          <AntennaPicture picture={k.picture} small cm={k.size ? size : null} />
          <div className="rc-chosen-body">
            <p>
              <strong>{antennaWords(k, null)}</strong>
            </p>
            {k.looks && <p className="m-hint">{k.looks}</p>}
            {k.size && (
              <SizeField
                k={k}
                tag={`rc-${rx}`}
                size={size}
                onSize={(cm) => {
                  setSize(cm);
                  later(() => save({ size_cm: cm }));
                }}
              />
            )}
            {k.filtered === "maybe" && (
              <Field label="Is a filter built in?">
                <Segmented
                  label="Is a filter built in?"
                  value={a.filtered == null ? "unsure" : a.filtered ? "yes" : "no"}
                  onChange={(v) =>
                    act(() => save({ filtered: v === "unsure" ? null : v === "yes" }))
                  }
                  options={[
                    { value: "yes", label: "Yes" },
                    { value: "no", label: "No" },
                    { value: "unsure", label: "Not sure" },
                  ]}
                />
              </Field>
            )}
            {k.labelled_mhz && (
              <Field label="The range printed on it, if it says">
                <span className="ant-range2">
                  {[0, 1].map((n) => (
                    <input
                      key={n}
                      className="input"
                      aria-label={n ? "To, in MHz" : "From, in MHz"}
                      inputMode="numeric"
                      placeholder={n ? "to" : "from"}
                      value={range[n]}
                      onChange={(e) => {
                        const r: [string, string] = n
                          ? [range[0], e.target.value.replace(/[^\d.]/g, "")]
                          : [e.target.value.replace(/[^\d.]/g, ""), range[1]];
                        setRange(r);
                        if ((r[0] && r[1] && +r[1] > +r[0]) || (!r[0] && !r[1]))
                          later(() => save({ range_mhz: r[0] && r[1] ? [+r[0], +r[1]] : null }));
                      }}
                    />
                  ))}
                  <span className="m-hint">MHz</span>
                </span>
              </Field>
            )}
            <div className="rc-row">
              <span className="m-hint">Where is it?</span>
              <Segmented
                label="Where is it?"
                value={(a.place ?? "") as Place}
                onChange={(p) => act(() => save({ place: p }))}
                options={PLACES.map(([value, label]) => ({ value, label }))}
              />
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/** What the receiver does, as one line with Change; the choice is the server's (its default until chosen). */
function RoleLine({
  rx,
  d,
  role,
  count,
  onChange,
}: {
  rx: string;
  d: Any | undefined;
  role: Role;
  count: number;
  onChange: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  if (!d) return <p className="m-hint">{ROLES[role].name}.</p>;
  if (!open) {
    return (
      <p className="rc-role">
        <span>
          <b>{ROLES[role].name}.</b> {ROLES[role].words}
        </span>
        <button type="button" className="jy-link" onClick={() => setOpen(true)}>
          Change
        </button>
      </p>
    );
  }
  const choose = (r: Role) =>
    act(async () => {
      await v1("POST", "/api/v1/receivers/{id}/role", {
        params: { id: rx },
        body: { role: roleToSend(r, d) },
      });
      await onChange();
      setOpen(false);
    });
  return (
    <div className="rc-roles">
      <p className="m-hint">{roleLead(count)}</p>
      <div role="radiogroup" aria-label={`What Receiver ${rxName(rx)} does`}>
        {ROLE_ORDER.map((r) => (
          <label key={r} className={cx("rc-roleopt", r === role && "is-on")}>
            <input
              type="radio"
              name={`role-${rx}`}
              checked={r === role}
              onChange={() => choose(r)}
            />
            <span>
              <b>{ROLES[r].name}</b>
              <span className="m-hint">{ROLES[r].words}</span>
            </span>
          </label>
        ))}
      </div>
    </div>
  );
}
