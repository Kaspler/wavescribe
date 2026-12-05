// The head of a lane showing a close-up (closeup.ts): what it shows (the receiver, the band, the
// part and what the receiver does), and a chip for each band in the window, with Whole window to
// give the lanes back. Over the picture, whose press hears: a press here does only what it says.
import { Icon } from "../components/Icon";
import { closeEdges, type CloseView, type LaneClose, partWords } from "./closeup";
import { rxName } from "./words";

const keep = (e: React.SyntheticEvent) => e.stopPropagation();

/** Past the receiver's window (closeEdges): left empty, "Outside A's window" and, where the band
 * would fit, a way to move the receiver so it takes in all of it; the edge a line in the
 * receiver's colour, with where it is. */
export function CloseEdges(p: { close: LaneClose; h: number }) {
  const c = p.close,
    who = rxName(c.rx);
  return closeEdges(c, p.h).map((e, i) => (
    <div key={e.mhz}>
      <div
        className="rd-cu-out"
        style={{ top: e.outside[0], height: e.outside[1] - e.outside[0] }}
        onPointerDown={keep}
        onPointerUp={keep}
        onClick={keep}
      >
        {i === 0 && (
          <span className="rd-cu-outw">
            <b>Outside {who}'s window</b>
            {c.move && c.label && (
              <button type="button" className="rd-cu-move" onClick={c.move}>
                <Icon name={e.y > p.h / 2 ? "arrowDown" : "arrowUp"} size={13} aria-hidden="true" />
                Move {who} to take in all of {c.label}
              </button>
            )}
          </span>
        )}
      </div>
      <i className={`rd-cu-edge${e.y > p.h / 2 ? " foot" : ""}`} style={{ top: e.y }}>
        <span>{e.words}</span>
      </i>
    </div>
  ));
}

/** `refused`: the server's words for why it shows nothing finer (closeupRows.ts useCloseup), said
 * in place of the line for a band with nothing on the air, which can't be known then. */
export function CloseHead(p: { view: CloseView; words: string; refused?: string | null }) {
  const v = p.view;
  return (
    <div className="rd-cu-head" onPointerDown={keep} onPointerUp={keep} onClick={keep}>
      <span className="rd-cu-cap">
        <span className="rd-rxc">{rxName(v.rx)}</span>
        {v.label && <b>{v.label}</b>}
        <span className="num">· {partWords(v.shown)}</span>
        <span className="rd-cu-w">· {p.words}</span>
      </span>
      <span className="rd-cu-chips" role="group" aria-label="What the close-up shows">
        <button type="button" className="rd-cu-chip" aria-pressed={false} onClick={v.close}>
          Whole window
        </button>
        {v.chips.map((c) => (
          <button
            key={c.id}
            type="button"
            className={`rd-cu-chip${c.id === v.band ? " on" : ""}`}
            aria-pressed={c.id === v.band}
            onClick={() => v.choose(c.id)}
          >
            {c.label}
            {c.inPart && <small> in part</small>}
          </button>
        ))}
      </span>
      {p.refused ? (
        <p className="rd-cu-quiet" role="status">
          {p.refused}
        </p>
      ) : (
        v.quiet && (
          <p className="rd-cu-quiet">
            <b>{v.quiet.line}</b> {v.quiet.busy}
          </p>
        )
      )}
    </div>
  );
}
