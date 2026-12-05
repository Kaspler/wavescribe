// A lane folded to one line while another receiver's lane shows a close-up (closeup.ts
// foldLanes): its letter, what it sees and what it does; a click gives the lanes back as they were.
import { Icon } from "../components/Icon";
import type { Span } from "./scale";
import { fmtRange, rxName } from "./words";
import "./closeup.css";

export function Fold(p: {
  id: string;
  colour: string;
  span: Span;
  /** What it does (words.ts Job words): "writing 2 stations", "free"… */
  words: string;
  top: number;
  h: number;
  w: number;
  onOpen: () => void;
}) {
  const range = `${fmtRange(p.span[0], p.span[1])} MHz`;
  // its colour as a variable, beside where it is (a style that names a variable needs no cast)
  const style = { top: p.top, height: p.h, width: p.w, "--c": p.colour };
  return (
    <button
      type="button"
      className="rd-fold"
      style={style}
      aria-label={`Receiver ${rxName(p.id)}'s lane, folded: ${range}, ${p.words}. Open the lanes again`}
      onClick={p.onOpen}
    >
      <span className="rd-rxc">{rxName(p.id)}</span>
      <span className="num">{range}</span>
      <span className="rd-fold-w">· {p.words}</span>
      <span className="rd-fold-o" aria-hidden="true">
        Open
        <Icon name="down" size={12} />
      </span>
    </button>
  );
}
