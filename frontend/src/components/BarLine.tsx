// The listening bar's line under what plays, and its one press while the squelch keeps it quiet:
// drawn by components/NowPlaying.tsx from its view (playingBar.ts).
import { Fragment } from "react";
import { Button } from "./ui";
import type { BarView } from "./playingBar";

/** The line under what plays: the band and the receiver, what it hears, the note for its kind,
 * the squelch keeping it quiet, a warning or a note, and the end of the band a step met. */
export function SubLine({ v, atEdge }: { v: BarView; atEdge: string | null }) {
  const parts: [string, string | null | undefined][] = [
    ["", v.sub],
    ["np-hears", v.hears],
    ["np-hears", v.hearNote],
    ["np-hears", v.squelch],
    ["np-warn", v.warn],
    ["np-note", v.note],
    ["np-edge", atEdge],
  ];
  const shown = parts.filter(([, t]) => t);
  if (!shown.length) return null;
  return (
    <span className="np-sub">
      {shown.map(([c, t], i) => (
        <Fragment key={c + i}>
          {i > 0 && " · "}
          {!c ? (
            t
          ) : c === "np-edge" ? (
            <span className="np-note" role="status">
              {t}
            </span>
          ) : (
            <span className={c}>{t}</span>
          )}
        </Fragment>
      ))}
    </span>
  );
}

/** While the squelch keeps what plays quiet: one press opens it (radio/ear.ts openSquelch). */
export function OpenSquelch({ busy, press }: { busy: boolean; press: () => void }) {
  return (
    <div className="np-near">
      <Button size="sm" busy={busy} onClick={() => !busy && press()}>
        Open the squelch
      </Button>
    </div>
  );
}
