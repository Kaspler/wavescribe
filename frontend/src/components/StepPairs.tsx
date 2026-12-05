// The listening bar's tuner, beside the frequency while something plays by hand: two pairs. The
// step (its arrows round the step it moves by, which is also the menu that changes it) and Next
// signal (double arrows round its name, as a radio's seek). An arrow at an end dims, stays
// focusable and says why; each says what it does, and its key, when pointed at or focused. Its
// words are radio/steps.ts pairWords, given from above.
import { useEffect, useId, useRef, useState } from "react";
import { P } from "../lib/prefs";
import { useTopics } from "../lib/store";
import { pressHold } from "./barKeys";
import { Icon, type IconName } from "./Icon";

/** What an arrow is called, says and whether it is at an end (radio/steps.ts PairWord). */
type Word = { label: string; tip: string; end: boolean };

export interface PairsProps {
  /** The arrows' words, down then up. */
  words: { step: [Word, Word]; jump: [Word, Word] };
  /** The step now among the step menu's choices. */
  value: string;
  /** The menu's steps, as radio/tune.ts stepOptions names them; `own` is marked as the band's. */
  options: { value: string; label: string; own?: boolean }[];
  busy: boolean;
  onStep: (n: number) => void;
  onJump: (dir: 1 | -1) => void;
  onPick: (value: string) => void;
  /** Next signal's arrow pointed at or focused (its way), or let go (null). */
  onAim?: (dir: 1 | -1 | null) => void;
}

/** An arrow: dimmed at an end but still focusable, its tip shown when pointed at or focused and
 * read out as its description. `hold`: held down, it goes on (barKeys.ts holding) until let go;
 * from the keyboard it presses once. */
function Arrow(p: {
  icon: IconName;
  word: Word;
  busy: boolean;
  hold?: boolean;
  press: () => void;
  /** Pointed at or focused (true), and let go (false). */
  aim?: (on: boolean) => void;
}) {
  const id = useId();
  const latest = useRef(() => {});
  latest.current = () => !p.busy && p.press();
  const [hold] = useState(() => pressHold(latest));
  const letGo = hold.stop;
  // gone, or the window lost the focus mid-hold: nothing goes on stepping
  useEffect(() => {
    addEventListener("blur", letGo);
    return () => {
      letGo();
      removeEventListener("blur", letGo);
    };
  }, [letGo]);
  return (
    <span className="np-arrow">
      <button
        type="button"
        className={p.word.end ? "np-tb dim" : "np-tb"}
        aria-label={p.word.label}
        aria-disabled={p.word.end || undefined}
        aria-describedby={id}
        onClick={(x) => (!p.hold || x.detail === 0) && latest.current()}
        onPointerDown={(x) => {
          if (!p.hold || x.button !== 0) return;
          x.currentTarget.setPointerCapture?.(x.pointerId);
          hold.start();
        }}
        onPointerUp={letGo}
        onPointerCancel={letGo}
        onLostPointerCapture={letGo}
        onPointerEnter={() => p.aim?.(true)}
        onPointerLeave={() => p.aim?.(false)}
        onFocus={() => p.aim?.(true)}
        onBlur={() => p.aim?.(false)}
      >
        <Icon name={p.icon} size={16} />
      </button>
      <span className="np-tip" role="tooltip" id={id}>
        {p.word.tip}
      </span>
    </span>
  );
}

/** The tuner's keys, shown beside the pairs until one is used (barKeys.ts), then never again in
 * this browser; never on a touch screen. */
export const KEYS_HINT = "↓ ↑ step · ⇧ ten steps · ⌥ next signal";

export function Pairs(p: PairsProps) {
  useTopics("prefs");
  const [down, up] = p.words.step,
    [jd, ju] = p.words.jump;
  const shown = p.options.find((o) => o.value === p.value)?.label ?? p.value;
  const aim = (dir: 1 | -1) => (on: boolean) => p.onAim?.(on ? dir : null);
  return (
    <div className="np-pairs">
      <span className="np-pair" role="group" aria-label="Step">
        <Arrow icon="down" word={down} busy={p.busy} hold press={() => p.onStep(-1)} />
        <span className="np-mid np-pick">
          <span className="np-shown">{shown}</span>
          <Icon name="down" size={12} />
          <select
            aria-label="How far a step goes"
            value={p.value}
            onChange={(x) => p.onPick(x.target.value)}
          >
            {p.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.own ? `${o.label} (the band's own)` : o.label}
              </option>
            ))}
          </select>
        </span>
        <Arrow icon="up" word={up} busy={p.busy} hold press={() => p.onStep(1)} />
      </span>
      <span className="np-pair np-jump" role="group" aria-label="Next signal">
        <Arrow icon="jumpDown" word={jd} busy={p.busy} press={() => p.onJump(-1)} aim={aim(-1)} />
        <span className="np-mid">Next signal</span>
        <Arrow icon="jumpUp" word={ju} busy={p.busy} press={() => p.onJump(1)} aim={aim(1)} />
      </span>
      {!P.stepKeys && <span className="np-hint">{KEYS_HINT}</span>}
    </div>
  );
}
