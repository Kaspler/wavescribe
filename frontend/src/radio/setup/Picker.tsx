// Choosing a receiver's antenna: pictures drawn to scale, each with the strip of what is likely
// with it (the server's levels). Pointing at one previews it; the chosen one, with its length and
// place, is asked of the server as it is said (GET /radio/antenna_reach); "Use this one" keeps it;
// "Keep …", Esc or closing put it back.
import { useEffect, useRef, useState } from "react";
import { v1 } from "../../lib/http";
import { ANTENNA_NAME_MAX } from "../../lib/limits";
import { andWords } from "../../lib/words";
import {
  ActButton,
  Button,
  Check,
  ConfirmButton,
  Field,
  Input,
  NeedLine,
  Segmented,
  act,
  cx,
  toast,
  useTold,
} from "../../components/ui";
import { AntennaPicture } from "../antennas/Picture";
import { forgetAntenna, linkAntenna, saveAntenna } from "./api";
import type { Row } from "./light";
import {
  type Antenna,
  type AntennaKind,
  type Draft,
  PLACES,
  PLACE_WORDS,
  type Place,
  type Range,
  type ReachRow,
  type Setup,
  type Texts,
  antennaWords,
  lengthUnsaid,
  reachQuery,
  refusal,
  hfAdvice,
  scaleOf,
  stripEnds,
} from "./model";
import { Strip } from "./Strip";
import "./setup.css";
import { rxColours } from "../words";

const rxName = (id: string) => (id.length === 1 ? id.toUpperCase() : id);
/** What a tile or the chosen card stands for: a kind (with a length where it has one), the white
 * sticks before saying which, or an antenna already saved. */
interface Pick {
  tile: string;
  kind: string | null;
  existing: string | null;
}
/** What the picker shows on the light: the antenna previewed or chosen (its levels and what it is
 * tuned for, as the server says), and, while another one is previewed, what the receiver has now. */
export interface Preview {
  rows: Row[] | null;
  now: Row[] | null;
  title: string | null;
  tuned: string | null;
}

export function savedWords(a: Antenna, kinds: AntennaKind[]): string {
  const k = kinds.find((x) => x.key === a.kind);
  const what = antennaWords(k, a.size_cm);
  return a.name && a.name !== what
    ? `${a.name}: ${what.replace(/^\w/, (c) => c.toLowerCase())}`
    : what;
}

export function AntennaPicker({
  setup,
  rx,
  at,
  onDone,
  onCancel,
  onPreview,
}: {
  setup: Setup;
  rx?: string;
  /** Opened at this antenna (Your antennas' line asking its length): it is the one changed, and
   * the focus goes to its length. */
  at?: string;
  onDone: () => Promise<void> | void;
  onCancel: () => void;
  onPreview?: (p: Preview | null) => void;
}) {
  const { kinds, antennas, groups } = setup;
  const me = setup.receivers.find((r) => r.id === rx);
  const scale = scaleOf(me?.tunes_mhz);
  const colours = rxColours(setup.receivers.map((r) => r.id));
  const current = antennas.find((a) => a.id === (at ?? me?.antenna)) || null;
  const kindOf = (key: string | null) => kinds.find((k) => k.key === key);

  const [pick, setPick] = useState<Pick | null>(
    current ? { tile: `saved:${current.id}`, kind: current.kind, existing: current.id } : null,
  );
  const [size, setSize] = useState<number | null>(current?.size_cm ?? null);
  const [place, setPlace] = useState<Place | null>(current?.place ?? null);
  const [chargers, setChargers] = useState(current?.chargers_near ?? false);
  const [filtered, setFiltered] = useState<boolean | null>(current?.filtered ?? null);
  const [range, setRange] = useState<[string, string]>([
    String(current?.range_mhz?.[0] ?? ""),
    String(current?.range_mhz?.[1] ?? ""),
  ]);
  const [coated, setCoated] = useState(current?.coated_glass ?? false);
  const [name, setName] = useState(current?.name ?? "");
  const [hover, setHover] = useState<{ title: string; rows: Row[] } | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLDivElement>(null);
  // The sheet opens with the focus on its question, not on a picture (which would preview it).
  useEffect(() => {
    const first =
      (at && root.current?.querySelector<HTMLElement>(`[id="ant-len-${tag}"]`)) ||
      root.current?.querySelector<HTMLElement>("h4");
    first?.focus({ preventScroll: !at });
  }, []);

  const k = kindOf(pick?.kind ?? null);
  const group = pick?.tile.startsWith("group:")
    ? groups.find((g) => `group:${g.key}` === pick.tile) || null
    : k?.group_key
      ? groups.find((g) => g.key === k.group_key) || null
      : null;
  const lower = (t: string) => t.replace(/^\w/, (c) => c.toLowerCase());
  const rangeSaid: Range | null = range[0] && range[1] ? [+range[0], +range[1]] : null;
  const draft: Draft | null = k
    ? {
        name: name.trim(),
        kind: k.key,
        size_cm: k.size ? size : null,
        place,
        chargers_near: chargers,
        filtered: k.filtered === "maybe" ? filtered : null,
        range_mhz: k.labelled_mhz ? rangeSaid : null,
        coated_glass: place === "indoors" || place === "window" ? coated : false,
      }
    : null;
  // What the chosen one gives, asked of the server as it is said.
  const [asked, setAsked] = useState<{ rows: ReachRow[]; texts: Texts } | null>(null);
  const query = draft && !refusal(draft, kinds) ? reachQuery(draft, rx) : null;
  const q = query && JSON.stringify(query); // asked again only when what is said changes
  useEffect(() => {
    if (!query) {
      setAsked(null);
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      v1("GET", "/api/v1/radio/antenna_reach", { query }).then(
        (x) => {
          if (live) setAsked({ rows: x.reach as ReachRow[], texts: (x.texts as Texts) || {} });
        },
        () => {
          if (live) setAsked(null);
        },
      );
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);
  const draftRows: Row[] | null = k ? (asked?.rows ?? null) : group ? group.reach : null;
  const nowRows: Row[] | null = current?.reach ?? null;
  const shown = hover?.rows ?? draftRows;
  const shownTitle =
    hover?.title ?? (k ? lower(antennaWords(k, size)) : group ? lower(group.name) : null);
  const tuned = hover
    ? (kinds.find((x) => lower(x.name) === hover.title)?.texts?.tuned ?? null)
    : k
      ? (asked?.texts.tuned ?? null)
      : null;

  const choose = (p: Pick) => {
    setPick(p);
    const a = antennas.find((x) => x.id === p.existing);
    const kk = kindOf(p.kind);
    if (a) {
      setSize(a.size_cm);
      setPlace(a.place);
      setChargers(a.chargers_near);
      setName(a.name);
      setFiltered(a.filtered ?? null);
      setRange([String(a.range_mhz?.[0] ?? ""), String(a.range_mhz?.[1] ?? "")]);
      setCoated(a.coated_glass ?? false);
    } else {
      // A length said stays with its kind; a kind whose length is assumed starts at its usual one;
      // a magnetic whip starts with none said.
      setSize(
        kk?.size
          ? kk.key === k?.key && size != null
            ? size
            : kk.size.assumed === false
              ? null
              : kk.size.default_cm
          : null,
      );
      if (kk?.key !== k?.key) {
        setFiltered(null);
        setRange(["", ""]);
      }
      if (pick?.existing) {
        setName("");
      }
    }
    requestAnimationFrame(() =>
      card.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }),
    );
  };

  // A light elsewhere on the page (My setup's) follows the preview, and lets go on closing.
  const previewKey = JSON.stringify([shown, hover ? nowRows : null, tuned]);
  useEffect(() => {
    onPreview?.({ rows: shown, now: hover ? nowRows : null, title: shownTitle, tuned });
  }, [previewKey, shownTitle]);
  useEffect(() => () => onPreview?.(null), []);

  const existing = antennas.find((a) => a.id === pick?.existing) || null;
  const changed =
    !!existing &&
    !!draft &&
    (existing.kind !== draft.kind ||
      (existing.size_cm ?? null) !== draft.size_cm ||
      (existing.place ?? null) !== draft.place ||
      existing.chargers_near !== draft.chargers_near ||
      (existing.name || "") !== draft.name ||
      (existing.filtered ?? null) !== (draft.filtered ?? null) ||
      JSON.stringify(existing.range_mhz ?? null) !== JSON.stringify(draft.range_mhz ?? null) ||
      !!existing.coated_glass !== !!draft.coated_glass);
  const why = draft ? refusal(draft, kinds) : null;
  // Use this one is never greyed out for a choice still to make: pressed, it points at the
  // pictures (or which white stick it is) and says so there
  const told = useTold();
  const tag = rx ?? (at ? `a-${at}` : "new");
  const KIND = `ant-kind-${tag}`,
    WHICH = `ant-which-${tag}`;
  const missing = draft ? null : pick?.tile.startsWith("group:") ? WHICH : KIND;
  const others = existing ? existing.receivers.filter((r) => r !== rx) : [];

  const use = async () => {
    if (!draft) return;
    // With no receiver named, the antenna is kept as one of yours, for a receiver to come.
    if (existing && !changed) {
      if (rx) await linkAntenna(rx, existing.id);
    } else await saveAntenna(draft, { id: existing?.id, rx });
    const said = antennaWords(k, draft.size_cm).replace(/^\w/, (c) => c.toLowerCase());
    toast(rx ? `Receiver ${rxName(rx)}: ${said}` : `Kept: ${said}`);
    await onDone();
  };

  const tiles: {
    key: string;
    title: string;
    sub?: string;
    picture: string;
    cm: number | null;
    rows: Row[];
    p: Pick;
  }[] = [
    ...antennas.map((a) => ({
      key: `saved:${a.id}`,
      title: a.name || antennaWords(kindOf(a.kind), a.size_cm),
      sub: a.receivers.length
        ? `On Receiver ${andWords(a.receivers.map(rxName))}`
        : "On no receiver",
      picture: kindOf(a.kind)?.picture || a.kind,
      cm: a.size_cm,
      rows: a.reach || [],
      p: { tile: `saved:${a.id}`, kind: a.kind, existing: a.id },
    })),
  ];
  const kindTiles: {
    key: string;
    title: string;
    picture: string;
    cm: number | null;
    rows: Row[];
    p: Pick;
  }[] = [
    ...kinds
      .filter((x) => !x.group)
      .map((x) => ({
        key: x.key,
        title: x.name,
        picture: x.picture,
        cm: x.size?.assumed === false ? null : (x.size?.default_cm ?? null),
        rows: x.reach || [],
        p: { tile: x.key, kind: x.key, existing: null },
      })),
  ];
  // Each group of kinds (the white sticks) shares one tile, after the discone, as in the catalogue.
  groups.forEach((g, n) => {
    const first = kinds.find((x) => x.group_key === g.key);
    const at = kindTiles.findIndex((t) => t.key === "discone") + 1 + n || kindTiles.length;
    kindTiles.splice(at, 0, {
      key: `group:${g.key}`,
      title: g.name,
      picture: first?.picture || "glass",
      cm: null,
      rows: g.reach,
      p: { tile: `group:${g.key}`, kind: null, existing: null },
    });
  });

  const tile = (t: (typeof tiles)[number] | (typeof kindTiles)[number], sub?: string) => {
    const on =
      pick?.tile === t.key ||
      (t.key.startsWith("group:") && !!k?.group_key && t.key === `group:${k.group_key}`);
    return (
      <button
        key={t.key}
        type="button"
        className={cx("ant-tile", on && "is-on")}
        aria-pressed={on}
        onPointerEnter={() =>
          setHover({ title: t.key.startsWith("saved:") ? t.title : lower(t.title), rows: t.rows })
        }
        onPointerLeave={() => setHover(null)}
        onFocus={(e) => {
          if (e.currentTarget.matches(":focus-visible"))
            setHover({ title: lower(t.title), rows: t.rows });
        }}
        onBlur={() => setHover(null)}
        onClick={() => choose(t.p)}
      >
        <AntennaPicture picture={t.picture} small cm={t.cm} />
        <Strip rows={t.rows} bands={setup.bands} rx={rx} colours={colours} scale={scale} />
        <span className="ant-tile-name">{t.title}</span>
        {sub && <span className="ant-tile-sub">{sub}</span>}
      </button>
    );
  };

  const sentence = shown ? (
    <>
      {!hover && current && pick?.existing === current.id && !changed ? "Now" : "With this one"}:{" "}
      {shownTitle}.{tuned ? ` ${tuned}` : ""}
      {nowRows && hover ? " The thin line under it is what you have now." : ""}
    </>
  ) : (
    <>Not set yet. Point at a picture to see what is likely with it.</>
  );

  return (
    <div
      ref={root}
      className="ant-sheet"
      role="group"
      aria-labelledby={`ant-h-${tag}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onCancel();
        }
      }}
    >
      <div className="ant-sheet-head">
        <div>
          <h4 id={`ant-h-${tag}`} tabIndex={-1}>
            {rx ? "Which one looks like yours?" : "Which antenna do you have?"}
          </h4>
          <p className="m-hint">
            Each is drawn to scale, beside a person or a hand. The strip under it is what is likely
            with it, {stripEnds(scale)}.
          </p>
          {hfAdvice(scale) && <p className="m-hint ant-hf">{hfAdvice(scale)}</p>}
        </div>
        <Button
          size="sm"
          variant="ghost"
          icon="close"
          aria-label="Close and keep the antenna as it was"
          onClick={onCancel}
        />
      </div>

      <div className="ant-preview" aria-live="polite">
        <Strip
          rows={shown}
          bands={setup.bands}
          now={hover && nowRows ? nowRows : null}
          big
          rx={rx}
          colours={colours}
          scale={scale}
        />
        <p className="ant-sentence">{sentence}</p>
      </div>

      {pick && (k || group) && (
        <div ref={card} className="ant-card">
          <AntennaPicture
            picture={
              k?.picture || kinds.find((x) => x.group_key === group?.key)?.picture || "glass"
            }
            cm={k?.size ? size : null}
            labelled
          />
          <div className="ant-card-body">
            <h5>{k ? antennaWords(k, null) : group?.name}</h5>
            <p className="ant-card-look">
              {(group && !k?.group_key ? group.looks : k?.looks) || group?.looks || ""}
            </p>
            {group && (
              <div
                className="ant-which"
                role="group"
                aria-label="Which one is it?"
                data-need={missing === WHICH ? WHICH : undefined}
              >
                <p className="ant-which-q">Which one is it?</p>
                {missing === WHICH && told.is(WHICH) && (
                  <NeedLine
                    key={told.key(WHICH)}
                    need={{ id: WHICH, say: "Choose which one it is." }}
                    told
                  />
                )}
                {kinds
                  .filter((g) => g.group_key === group.key)
                  .map((g) => (
                    <button
                      key={g.key}
                      type="button"
                      className={cx("ant-which-opt", k?.key === g.key && "is-on")}
                      aria-pressed={k?.key === g.key}
                      onPointerEnter={() =>
                        setHover({ title: lower(antennaWords(g, null)), rows: g.reach || [] })
                      }
                      onPointerLeave={() => setHover(null)}
                      onClick={() =>
                        choose({ tile: `group:${group.key}`, kind: g.key, existing: null })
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
            {k && asked && (
              <p className="ant-card-hears">
                {asked.texts.tuned}
                {asked.texts.place ? ` ${asked.texts.place}` : ""}
              </p>
            )}
            {k?.note && (
              <p className="ant-card-note">
                {k.note}
                {/[.!?]$/.test(k.note) ? "" : "."}
              </p>
            )}
            {k?.pointed && <p className="ant-card-note">Has to be pointed at what it hears.</p>}
            {k?.size && <SizeField k={k} tag={tag} size={size} onSize={setSize} />}
            {k?.filtered === "maybe" && (
              <Field label="Is a filter built in?">
                <Segmented
                  label="Is a filter built in?"
                  value={filtered == null ? "unsure" : filtered ? "yes" : "no"}
                  onChange={(v) => setFiltered(v === "unsure" ? null : v === "yes")}
                  options={[
                    { value: "yes", label: "Yes" },
                    { value: "no", label: "No" },
                    { value: "unsure", label: "Not sure" },
                  ]}
                />
              </Field>
            )}
            {k?.labelled_mhz && (
              <Field label="The range printed on it, if it says">
                <span className="ant-range2">
                  <Input
                    aria-label="From, in MHz"
                    inputMode="numeric"
                    value={range[0]}
                    placeholder="from"
                    onChange={(e) => setRange([e.target.value.replace(/[^\d.]/g, ""), range[1]])}
                  />
                  <span>to</span>
                  <Input
                    aria-label="To, in MHz"
                    inputMode="numeric"
                    value={range[1]}
                    placeholder="to"
                    onChange={(e) => setRange([range[0], e.target.value.replace(/[^\d.]/g, "")])}
                  />
                  <span className="m-hint">MHz</span>
                </span>
              </Field>
            )}
            {k && (
              <>
                <Field label="Where is it?">
                  <Segmented
                    label="Where is it?"
                    value={(place ?? "") as Place}
                    onChange={(v) => setPlace(v)}
                    options={PLACES.map(([value, label]) => ({ value, label }))}
                  />
                </Field>
                {(place === "indoors" || place === "window") && (
                  <>
                    <Check checked={coated} onChange={setCoated}>
                      The windows near it are metal-coated (energy-saving glass)
                    </Check>
                    {coated && setup.texts?.coated && (
                      <p className="m-hint ant-check-hint">{setup.texts.coated}</p>
                    )}
                  </>
                )}
                <Check checked={chargers} onChange={setChargers}>
                  Chargers, a computer or LED lamps are close to it
                </Check>
                <p className="m-hint ant-check-hint">They add hiss that can hide weak stations.</p>
                <Field id={`ant-name-${tag}`} label="Its name, if you like">
                  <Input
                    id={`ant-name-${tag}`}
                    value={name}
                    maxLength={ANTENNA_NAME_MAX}
                    placeholder="e.g. On the balcony"
                    onChange={(e) => setName(e.target.value)}
                  />
                </Field>
              </>
            )}
            {existing && others.length > 0 && (
              <p className="m-hint">
                Receiver {andWords(others.map(rxName))} {others.length > 1 ? "have" : "has"} this
                one too, through a splitter: a change here changes it there.
              </p>
            )}
          </div>
        </div>
      )}

      <div className="m-actions ant-actions">
        <ActButton
          variant="primary"
          icon="check"
          disabled={!!why}
          run={async () => (missing ? told.tell(missing) : use())}
        >
          Use this one
        </ActButton>
        <Button variant="ghost" onClick={onCancel}>
          {current
            ? `Keep ${savedWords(current, kinds).replace(/^\w/, (c) => c.toLowerCase())}`
            : "Cancel"}
        </Button>
        <span className="m-spacer" />
        {current && rx && (
          <ActButton
            variant="ghost"
            size="sm"
            run={async () => {
              await linkAntenna(rx, null);
              toast(`Receiver ${rxName(rx)}: no antenna set`);
              await onDone();
            }}
          >
            Set no antenna
          </ActButton>
        )}
        {existing && (
          <ConfirmButton
            size="sm"
            icon="trash"
            confirm="Forget it"
            onConfirm={() =>
              act(async () => {
                const off = await forgetAntenna(existing.id);
                toast(
                  off.length
                    ? `Forgotten; Receiver ${andWords(off.map(rxName))} ${off.length > 1 ? "have" : "has"} no antenna now`
                    : "Forgotten",
                );
                await onDone();
              })
            }
          >
            Forget this antenna
          </ConfirmButton>
        )}
      </div>
      {why && draft && (
        <p className="m-hint" role="status">
          {why}
        </p>
      )}

      <div data-need={missing === KIND ? KIND : undefined}>
        {missing === KIND && told.is(KIND) && (
          <NeedLine
            key={told.key(KIND)}
            need={{ id: KIND, say: "Choose the picture that looks like yours." }}
            told
          />
        )}
        {tiles.length > 0 && (
          <>
            <h5 className="ant-group-h">Yours</h5>
            <div className="ant-tiles">{tiles.map((t) => tile(t, t.sub))}</div>
          </>
        )}
        <h5 className="ant-group-h">{tiles.length ? "Another kind" : "Kinds"}</h5>
        <div className="ant-tiles">{kindTiles.map((t) => tile(t))}</div>
      </div>
    </div>
  );
}

/** The antenna line on a receiver: what it has and what that hears, and the picker in place. */
export function ReceiverAntenna({
  setup,
  rx,
  onChange,
  onPreview,
  onOpen,
}: {
  setup: Setup;
  rx: string;
  onChange: () => Promise<void>;
  onPreview?: (p: Preview | null) => void;
  onOpen?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const me = setup.receivers.find((r) => r.id === rx);
  const a = setup.antennas.find((x) => x.id === me?.antenna) || null;
  const k = setup.kinds.find((x) => x.key === a?.kind);
  const back = useRef<HTMLDivElement>(null);
  const close = () => {
    setOpen(false);
    requestAnimationFrame(() => back.current?.querySelector<HTMLElement>("button")?.focus());
  };
  if (open)
    return (
      <AntennaPicker
        setup={setup}
        rx={rx}
        onCancel={close}
        onPreview={onPreview}
        onDone={async () => {
          await onChange();
          close();
        }}
      />
    );
  const place = a?.place ? PLACE_WORDS[a.place] : null;
  return (
    <div ref={back} className="ant-line">
      {a && <AntennaPicture picture={k?.picture || a.kind} small cm={a.size_cm} />}
      <div className="ant-line-text">
        <span className="ant-line-label">Antenna</span>
        {a ? (
          <>
            <span>
              <strong>{savedWords(a, setup.kinds)}</strong>
              {place ? <span className="ant-line-place"> · {place}</span> : null}
            </span>
            {/* its line where its length is said; a length not said is asked once, under Your antennas */}
            {a.texts?.tuned && !lengthUnsaid(a) && <span className="m-hint">{a.texts.tuned}</span>}
          </>
        ) : (
          <span className="m-hint">
            Not set. Choose the one you have, and Wavescribe can tell what is likely with it.
          </span>
        )}
      </div>
      <Button
        size="sm"
        variant="secondary"
        icon="antenna"
        onClick={() => {
          onOpen?.();
          setOpen(true);
        }}
      >
        {a ? "Change antenna" : "Choose its antenna"}
      </Button>
    </div>
  );
}

/** An antenna's length: a slider where the kind has a usual length; for a magnetic whip, whose
 * length nobody can guess, a number that stays empty (and unsaid) until the person knows it. */
export function SizeField({
  k,
  tag,
  size,
  onSize,
}: {
  k: AntennaKind;
  tag: string;
  size: number | null;
  onSize: (cm: number | null) => void;
}) {
  const r = k.size!;
  const id = `ant-len-${tag}`;
  if (r.assumed === false) {
    return (
      <Field id={id} label="How long is it? If you know">
        <span className="ant-len">
          <Input
            id={id}
            inputMode="numeric"
            value={size == null ? "" : String(size)}
            placeholder="cm"
            onChange={(e) => {
              const t = e.target.value.replace(/\D/g, "");
              onSize(t ? Math.min(r.max_cm, +t) : null);
            }}
          />
          <span className="m-hint">
            cm, from {r.min_cm} to {r.max_cm}
          </span>
        </span>
      </Field>
    );
  }
  return (
    <Field
      id={id}
      label={r.label === "per arm" ? "How long is each arm?" : "How far is it pulled out?"}
    >
      <input
        id={id}
        className="ant-range"
        type="range"
        min={r.min_cm}
        max={r.max_cm}
        step={r.step_cm}
        value={size ?? r.default_cm}
        onChange={(e) => onSize(+e.target.value)}
        aria-valuetext={`${size ?? r.default_cm} cm`}
      />
      <span className="ant-range-out">
        <span className="mono">{size ?? r.default_cm} cm</span>
      </span>
    </Field>
  );
}
