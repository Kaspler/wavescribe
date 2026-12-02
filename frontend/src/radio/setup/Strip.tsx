// The strip under each antenna: the receiver's scale from 24 to 1766 MHz, low on the left, each
// band lit as the server rates it with that antenna (full where likely, half where possible, dark
// where unlikely). Every strip marks the same points, so a row of them compares at a glance.
import { type BandSpan, type Row, litStyle, segments } from "./light";
import { MARKS, SCALE } from "./model";

const L0 = Math.log(SCALE[0]),
  L1 = Math.log(SCALE[1]);
/** Where `mhz` sits along the scale, 0 to 1. */
export const along = (mhz: number) => Math.min(1, Math.max(0, (Math.log(mhz) - L0) / (L1 - L0)));

function Bands({
  rows,
  bands,
  className,
}: {
  rows: readonly Row[] | null | undefined;
  bands: readonly BandSpan[];
  className: string;
}) {
  return (
    <div className={className}>
      {segments(rows, bands).map((s) => (
        <i
          key={s.band}
          style={{
            left: `${(along(s.lo) * 100).toFixed(2)}%`,
            width: `max(3px, ${((along(s.hi) - along(s.lo)) * 100).toFixed(2)}%)`,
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
}: {
  rows: readonly Row[] | null | undefined;
  bands: readonly BandSpan[];
  now?: readonly Row[] | null;
  big?: boolean;
  label?: string;
  rx?: string | null;
  colours?: Readonly<Record<string, string>>;
}) {
  return (
    <div
      className={big ? "ant-strip is-big" : "ant-strip"}
      style={litStyle(rx, colours)}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <div className="ant-strip-bar">
        <Bands rows={rows} bands={bands} className="ant-strip-lit" />
        {MARKS.map((m) => (
          <span
            key={m}
            className="ant-strip-tick"
            style={{ left: `${(along(m) * 100).toFixed(2)}%` }}
          />
        ))}
      </div>
      {now && <Bands rows={now} bands={bands} className="ant-strip-now" />}
      <div className="ant-strip-marks">
        {MARKS.map((m) => (
          <span key={m} style={{ left: `${(along(m) * 100).toFixed(2)}%` }}>
            {m}
          </span>
        ))}
      </div>
    </div>
  );
}
