// What an FM station sends along with its sound (RDS), where the page shows a station: quietly,
// and only what it sends. What is on ("Now: <title> · <artist>" from RadioText Plus, else its
// radiotext), "Traffic announcement now" while it flags one, and its programme type; behind a
// small disclosure, the other frequencies it is on and its own clock. The first time a device
// shows any of it, one line says what it is, with the way to the guide. All of it is the
// station's own text (lib/rds.ts): drawn as text, never as markup or a link.
import { useState } from "react";
import { docHash } from "../help/links";
import {
  RDS_EXPLAIN,
  RDS_GUIDE,
  type RdsInfo,
  TRAFFIC_NOW,
  alsoOn,
  firstSight,
  programmeName,
  sendsMore,
  stationClock,
  trafficNow,
  whatsOn,
} from "../lib/rds";
import { cx } from "./ui";

/** The one line for a newcomer, on the first sight of a station's text on this device. */
function Explain({ className }: { className?: string }) {
  const [first] = useState(() => firstSight());
  if (!first) return null;
  return (
    <p className={cx("rds-explain", className)}>
      {RDS_EXPLAIN} <a href={docHash(RDS_GUIDE)}>What it can say</a>
    </p>
  );
}

/** The other frequencies and the station's clock, folded: there only when it sends them. */
function More({ r, mhz }: { r: RdsInfo; mhz?: number | null }) {
  const af = alsoOn(r, mhz),
    clock = stationClock(r);
  if (!af && !clock) return null;
  return (
    <details className="rds-more">
      <summary>More from the station</summary>
      {af && <p className="num">{af}</p>}
      {clock && <p className="num">{clock}</p>}
    </details>
  );
}

/** The parts that sit in a reading column's meta line, as its spans. */
export function RdsMeta({ r }: { r: RdsInfo | null }) {
  if (!r) return null;
  const on = whatsOn(r),
    type = programmeName(r);
  return (
    <>
      {on && (
        <span className="col-rds" dir="auto" title={on}>
          {on}
        </span>
      )}
      {trafficNow(r) && <span className="rds-ta">{TRAFFIC_NOW}</span>}
      {type && (
        <span className="rds-type" dir="auto">
          {type}
        </span>
      )}
    </>
  );
}

/** Under a reading column's meta line: the first-sight line, and the fold. */
export function RdsUnder({ r, mhz }: { r: RdsInfo | null; mhz?: number | null }) {
  if (!r || !sendsMore(r, mhz)) return null;
  return (
    <div className="rds-under">
      <Explain />
      <More r={r} mhz={mhz} />
    </div>
  );
}

/** On Radio, for a broadcast station heard or kept: each part a quiet line. */
export function RdsBlock({ r, mhz }: { r: RdsInfo | null; mhz?: number | null }) {
  if (!r || !sendsMore(r, mhz)) return null;
  const on = whatsOn(r),
    type = programmeName(r);
  return (
    <div className="rds-block">
      {on && <p dir="auto">{on}</p>}
      {trafficNow(r) && <p className="rds-ta">{TRAFFIC_NOW}</p>}
      {type && (
        <p className="rds-type" dir="auto">
          {type}
        </p>
      )}
      <More r={r} mhz={mhz} />
      <Explain />
    </div>
  );
}
