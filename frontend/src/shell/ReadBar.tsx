// Read's own bar (the shell's Read): Live or Earlier, one field to search or ask, Summary, and Aa
// with the reading choices only; the look's choices live under Settings → Display
// (shell/DisplayPage.tsx). Under the header in Read (App.tsx).
import { useRef, useState } from "react";
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import { Button, Segmented, useDismiss } from "../components/ui";
import { CommandField } from "../reading/Header";
import { About, ReadingChoices } from "../reading/Settings";
import { SummaryButton } from "../reading/Summary";
import { firstScreen } from "../reading/firstChoices";
import "./shell.css";

export type When = "live" | "earlier";

/** Earlier needs the store: without one (a run that keeps nothing) the bar has no switch, and no
 * search or summary either. While the first screen asks what to hear there is no bar at all: with
 * nothing to read, Aa would change nothing. */
export function ReadBar({ when, onWhen }: { when: When; onWhen: (w: When) => void }) {
  useTopics("state");
  if (firstScreen(S)) return null;
  const kept = S.hasStore && S.stations.length > 0;
  return (
    <div className="rbar">
      {kept && (
        <Segmented<When>
          label="Live or earlier"
          value={when}
          onChange={onWhen}
          options={[
            { value: "live", label: "Live" },
            { value: "earlier", label: "Earlier" },
          ]}
        />
      )}
      {kept && <CommandField />}
      <span className="rbar-end">
        {kept && <SummaryButton />}
        <ReadingButton />
      </span>
    </div>
  );
}

const READING = "Text size and languages";

/** Aa: the language this device reads in, the text's size, the original beside a translation. */
export function ReadingButton() {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  return (
    <span className="menu-anchor">
      <Button
        ref={btn}
        variant="ghost"
        icon="type"
        aria-label={READING}
        title={READING}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      />
      {open && (
        <div ref={pop} className="pop settings" role="dialog" aria-label={READING}>
          <div className="settings-body">
            <ReadingChoices />
            <About />
          </div>
        </div>
      )}
    </span>
  );
}
