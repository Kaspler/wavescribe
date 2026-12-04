// The light beside the antenna pages: the receiver's whole scale, upright, low at the bottom, each
// band lit as the server rates it with the antenna where it stands (full where likely, half where
// possible, dark where unlikely), the bands named beside it, a mark wherever something was heard.
// A band's name opens the server's why. Shared by My setup and the first run's receivers.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { type Band, bandLabel } from "../../manage/bands";
import { onDial } from "../../manage/dial";
import { KEY, type Row, likelyNames, litStyle, rowOf, sayLine, segments } from "./light";
import { type Range, SCALE, along } from "./model";
import { bottomNote, topNote } from "../words";

const TICKS = [1, 3, 10, 30, 50, 100, 200, 500, 1000, 1500];
const NAME_ALPHA = { likely: 1, possible: 0.78, unlikely: 0.56 } as const; // never below 4.5:1 on the band

export function Column({
  rows,
  now,
  bands,
  heard,
  gaps,
  picked,
  onPick,
  scale,
}: {
  rows: readonly Row[] | null;
  now: readonly Row[] | null;
  bands: Band[];
  heard: number[];
  gaps: Range[];
  picked?: string | null;
  onPick?: (band: string | null) => void;
  scale: Range;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [h, setH] = useState(640);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setH(Math.max(420, Math.round(e.contentRect.height))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const W = 320,
    top = 44,
    bottom = 64;
  const y = (mhz: number) => top + (1 - along(mhz, scale)) * (h - top - bottom);
  const ends = `${+scale[0].toFixed(3)} to ${topNote(scale[1])}`;
  // Names beside the scale, each as near its band as the ones above and below let it be.
  const shownBands = onDial(bands)
    .slice()
    .sort((a, b) => b.start_mhz - a.start_mhz);
  const gap = 15;
  const labels = shownBands.map((b) => ({ b, mid: Math.sqrt(b.start_mhz * b.stop_mhz) }));
  const placed = labels.map((l) => y(l.mid));
  for (let i = 1; i < placed.length; i++) placed[i] = Math.max(placed[i], placed[i - 1] + gap);
  const limit = h - bottom + 4;
  for (let i = placed.length - 1; i >= 0; i--)
    placed[i] = Math.min(placed[i], i === placed.length - 1 ? limit : placed[i + 1] - gap);
  const heardIn = (b: Band) => heard.some((f) => f >= b.start_mhz && f <= b.stop_mhz);
  const likely = likelyNames(rows, shownBands, bandLabel as (b: unknown) => string);
  const seg = (rs: readonly Row[] | null, x: number, w: number, cls: string) =>
    segments(rs, shownBands).map((s) => (
      <rect
        key={`${cls}-${s.band}`}
        className={cls}
        x={x}
        y={y(s.hi)}
        width={w}
        height={Math.max(3, y(s.lo) - y(s.hi))}
        rx={1}
        style={{ opacity: s.alpha }}
      />
    ));
  return (
    <div ref={box} className="su-col">
      <svg
        width={W}
        height={h}
        viewBox={`0 0 ${W} ${h}`}
        role="group"
        aria-label={
          rows
            ? `The scale from ${ends}.${likely.length ? ` Likely: ${likely.join(", ")}.` : ""}`
            : `The scale from ${ends}, not lit: no antenna set`
        }
      >
        <text className="su-end" x={12} y={18}>
          {topNote(scale[1])}
        </text>
        {TICKS.filter((t) => t > scale[0] && t < scale[1]).map((t) => (
          <g key={t}>
            <line className="su-tick" x1={38} x2={44} y1={y(t)} y2={y(t)} />
            <text className="su-num" x={34} y={y(t) + 3.5} textAnchor="end">
              {t}
            </text>
          </g>
        ))}
        <rect
          className="su-scale"
          x={46}
          y={y(scale[1])}
          width={14}
          height={y(scale[0]) - y(scale[1])}
          rx={2}
        />
        {seg(rows, 46, 14, "su-lit")}
        {now && seg(now, 62, 3, "su-lit su-now")}
        {gaps.map(([lo, hi]) => (
          <g key={lo}>
            <rect
              className="su-gap"
              x={44}
              y={y(hi)}
              width={18}
              height={Math.max(2, y(lo) - y(hi))}
            />
            <text className="su-num" x={34} y={(y(lo) + y(hi)) / 2 + 3.5} textAnchor="end">
              gap
            </text>
          </g>
        ))}
        {heard.map((f, i) => (
          <circle key={i} className="su-heard" cx={53} cy={y(f)} r={2.6} />
        ))}
        {labels.map(({ b, mid }, i) => {
          const on = heardIn(b);
          const r = rowOf(rows, b.id);
          const o = on || !rows ? 1 : NAME_ALPHA[r?.level ?? "unlikely"];
          const name = bandLabel(b);
          const pick = () => onPick?.(picked === b.id ? null : b.id);
          return (
            <g
              key={b.id}
              style={{ opacity: o }}
              className={picked === b.id ? "su-bandname is-picked" : "su-bandname"}
              role={r && onPick ? "button" : undefined}
              tabIndex={r && onPick ? 0 : undefined}
              aria-label={r ? `${name}: ${r.level}` : undefined}
              aria-pressed={r && onPick ? picked === b.id : undefined}
              onClick={r ? pick : undefined}
              onKeyDown={
                r
                  ? (e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        pick();
                      }
                    }
                  : undefined
              }
            >
              <rect
                className="su-band"
                x={68}
                y={y(b.stop_mhz)}
                width={4}
                height={Math.max(2, y(b.start_mhz) - y(b.stop_mhz))}
                rx={1}
              />
              <polyline className="su-lead" points={`74,${y(mid)} 82,${y(mid)} 90,${placed[i]}`} />
              <rect className="su-hit" x={88} y={placed[i] - 9} width={W - 92} height={17} />
              <text className={on ? "su-name is-heard" : "su-name"} x={94} y={placed[i] + 4}>
                {name}
              </text>
            </g>
          );
        })}
        {/* the same foot as Radio's scale (words.ts bottomNote) */}
        <text className="su-end" x={12} y={h - 18}>
          {bottomNote(scale[0])}
        </text>
      </svg>
    </div>
  );
}

/** The light, in the receiver's colour, with its key, what the antenna is tuned for and the bands likely here (the server's
 * lines), the why of the band picked, and the lines said the same for every antenna. */
export function LightSide({
  title,
  rows,
  now,
  bands,
  heard,
  gaps,
  tuned,
  place,
  truth,
  children,
  className,
  rx,
  colours,
  scale = SCALE,
}: {
  title: string;
  /** What the receiver reaches (model.ts scaleOf). */
  scale?: Range;
  rx?: string | null;
  colours?: Readonly<Record<string, string>>;
  rows: readonly Row[] | null;
  now?: readonly Row[] | null;
  bands: Band[];
  heard: number[];
  gaps: Range[];
  tuned?: string | null;
  place?: string | null;
  truth?: (string | null | undefined)[];
  children?: ReactNode;
  className?: string;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const shown = onDial(bands);
  const r = rowOf(rows, picked || "");
  const b = shown.find((x) => x.id === picked);
  const said = rows
    ? sayLine(tuned, likelyNames(rows, shown, bandLabel as (b: unknown) => string))
    : "";
  return (
    <aside
      className={className ? `su-side ${className}` : "su-side"}
      style={litStyle(rx, colours)}
      aria-label={title}
    >
      <div className="su-side-head">
        <p className="su-side-title">{title}</p>
        <p className="su-key">
          {KEY.map(([lv, word]) => (
            <span key={lv} className={`su-key-${lv}`}>
              <i aria-hidden="true" />
              {word}
            </span>
          ))}
        </p>
        {children}
      </div>
      <Column
        rows={rows}
        now={now ?? null}
        bands={bands}
        heard={heard}
        gaps={gaps}
        picked={picked}
        onPick={setPicked}
        scale={scale}
      />
      <div className="su-say" aria-live="polite">
        {!rows ? null : r && b ? (
          <p>
            <b>{bandLabel(b)}:</b> {r.why}
          </p>
        ) : said ? (
          <p>{said}</p>
        ) : null}
        {rows && !r && place && <p className="su-say-2">{place}</p>}
        {rows && !r && <p className="su-say-2">Choose a band to see why.</p>}
        {truth?.filter(Boolean).map((t) => (
          <p key={t} className="su-truth">
            {t}
          </p>
        ))}
      </div>
    </aside>
  );
}
