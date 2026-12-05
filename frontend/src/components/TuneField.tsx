// The listening bar's frequency while something plays by hand: typed over, Enter goes there,
// Escape leaves it as it was. Written in the unit the page writes there (radio/words.ts
// tunerFigure): kHz on medium wave and shortwave. What is typed goes on with the field's unit,
// which radio/goto.ts reads a bare number by.
import { useState } from "react";

export type TuneUnit = "MHz" | "kHz";

export function TuneField(p: {
  shown: string;
  unit: TuneUnit;
  onEnter: (text: string, unit: TuneUnit) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const value = draft ?? p.shown,
    size = Math.max(4, value.length);
  return (
    <span className="np-f np-tune">
      <input
        className="np-fin"
        value={value}
        inputMode="decimal"
        spellCheck={false}
        size={size}
        style={{ width: `${size + 0.5}ch` }}
        aria-label={`Frequency in ${p.unit}: type another and press Enter`}
        title="Type another frequency and press Enter"
        onFocus={(x) => x.currentTarget.select()}
        onChange={(x) => setDraft(x.target.value)}
        onBlur={() => setDraft(null)}
        onKeyDown={(x) => {
          if (x.key === "Enter") {
            x.preventDefault();
            p.onEnter(x.currentTarget.value, p.unit);
            x.currentTarget.blur();
          } else if (x.key === "Escape") {
            x.preventDefault();
            setDraft(null);
            x.currentTarget.blur();
          }
        }}
      />
      <span className="np-unit" aria-hidden="true">
        {p.unit}
      </span>
    </span>
  );
}
