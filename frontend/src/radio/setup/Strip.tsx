// The strip under each antenna: the receiver's scale, from the lowest it reaches (24 MHz, or 0.5
// with an upconverter) to the highest, low on the left, each band lit as the server rates it
// with that antenna (full where likely, half where possible, dark where unlikely). Every strip
// of one receiver marks the same points, so a row of them compares at a glance.
import { type BandSpan, type Row, litStyle, segments } from "./light";
import { type Range, SCALE, along, marksOn } from "./model";

function Bands({
  rows,
  bands,
  className,
  scale,
}: {
  rows: readonly Row[] | null | undefined;
  bands: readonly BandSpan[];
  className: string;
  scale: Range;
}) {
  return (
    <div className={className}>
      {segments(rows, bands).map((s) => (
        <i
          key={s.band}
          style={{
            left: `${(along(s.lo, scale) * 100).toFixed(2)}%`,
            width: `max(3px, ${((along(s.hi, scale) - along(s.lo, scale)) * 100).toFixed(2)}%)`,
            opacity: s.alpha,
          }}
        />
      ))}
    </div>
  );
}

export function Strip({
  rows,
  bands,
  now,
  big = false,
  label,
  rx,
  colours,
  scale = SCALE,
}: {
  rows: readonly Row[] | null | undefined;
  bands: readonly BandSpan[];
  now?: readonly Row[] | null;
  big?: boolean;
  label?: string;
  rx?: string | null;
  colours?: Readonly<Record<string, string>>;
  /** What the receiver reaches (model.ts scaleOf). */
  scale?: Range;
}) {
  const marks = marksOn(scale);
  return (
    <div
      className={big ? "ant-strip is-big" : "ant-strip"}
      style={litStyle(rx, colours)}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <div className="ant-strip-bar">
        <Bands rows={rows} bands={bands} className="ant-strip-lit" scale={scale} />
        {marks.map((m) => (
          <span
            key={m}
            className="ant-strip-tick"
            style={{ left: `${(along(m, scale) * 100).toFixed(2)}%` }}
          />
        ))}
      </div>
      {now && <Bands rows={now} bands={bands} className="ant-strip-now" scale={scale} />}
      <div className="ant-strip-marks">
        {marks.map((m) => (
          <span key={m} style={{ left: `${(along(m, scale) * 100).toFixed(2)}%` }}>
            {m}
          </span>
        ))}
      </div>
    </div>
  );
}
