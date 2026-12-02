// The line after a receiver's move, beside the receivers: what the move changed, or why it didn't
// happen, with what can be done about it (moved.ts builds it). It holds its place in the row: a
// line too long for it lies over the top of the dial rather than pushing the dial down. A screen
// reader is told it once, from the screen's own live region; the line itself stays quiet.
import { forwardRef } from "react";
import { Button, Lamp } from "../components/ui";
import { useSize } from "./hooks";
import type { Bar, BarAct } from "./moved";

export interface GuardProps {
  bar: Bar;
  /** An action is under way: the bar's buttons wait. */
  busy: boolean;
  onAct: (a: BarAct) => void;
  onClose: () => void;
}

export const Guard = forwardRef<HTMLDivElement, GuardProps>(function Guard(
  { bar, busy, onAct, onClose },
  ref,
) {
  // taller than the row it sits in, it floats over the dial and says so with a shadow
  const [slot, { h: slotH }] = useSize<HTMLDivElement>();
  const [body, { h }] = useSize<HTMLDivElement>();
  const over = slotH > 0 && h > slotH + 1;
  const leave = bar.acts.some((a) => a.act.kind === "leave");
  return (
    <div className="rd-gslot" ref={slot}>
      <div
        ref={(el) => {
          body.current = el;
          if (typeof ref === "function") ref(el);
          else if (ref) ref.current = el;
        }}
        className={`rd-guard t-${bar.tone}${over ? " over" : ""}`}
        role="group"
        aria-label={bar.label ?? "What the last move did"}
        tabIndex={-1}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            onClose();
          }
        }}
      >
        {bar.tone !== "none" && <Lamp state={bar.tone} />}
        <p className="rd-g-t">
          <b>{bar.lead}</b>
          {bar.rest.map((s, i) => (
            <span key={i}> {s}</span>
          ))}
        </p>
        <span className="rd-g-act">
          {bar.acts.map(({ act, label, title }) => (
            <Button
              key={act.kind}
              size="sm"
              variant={act.kind === "undo" || act.kind === "leave" ? "ghost" : "secondary"}
              title={title}
              aria-label={title && title !== label ? `${label}: ${title}` : undefined}
              disabled={busy && act.kind !== "leave"}
              onClick={() => onAct(act)}
            >
              {label}
            </Button>
          ))}
          {!leave && (
            <Button
              size="sm"
              variant="ghost"
              icon="close"
              aria-label="Dismiss"
              title="Dismiss"
              onClick={onClose}
            />
          )}
        </span>
      </div>
    </div>
  );
});
