// Go to a frequency: for people who know a number. Enter shows it, as a click there would; Escape
// clears it (and, as anywhere on the screen, what is shown). Nothing is asked of the server: what
// isn't a frequency, or is past what the receivers reach, is said at once under the field. With
// `digits`, a digit 1 to 9 typed anywhere on the screen (but a field, a dialog or a menu) starts a
// number here (0 shows the whole scale).
import { useEffect, useRef, useState } from "react";
import { Input } from "../components/ui";
import { goTo, startDigit } from "./goto";
import type { Reach } from "./travel";

/** `onGo` shows the frequency and gives the sentence a screen reader hears for it. */
export function GoTo({
  id,
  reaches,
  onGo,
  digits = false,
}: {
  id: string;
  reaches: readonly Reach[];
  onGo: (mhz: number) => string;
  digits?: boolean;
}) {
  const [text, setText] = useState("");
  const [said, setSaid] = useState<{ n: number; text: string; bad: boolean } | null>(null);
  const n = useRef(0);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!digits) return;
    const on = (e: KeyboardEvent) => {
      const d = startDigit(e);
      if (!d) return;
      e.preventDefault();
      setText(d);
      setSaid(null);
      field.current?.focus();
    };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, [digits]);
  const go = (e: React.FormEvent) => {
    e.preventDefault();
    const r = goTo(text, reaches);
    if (!r) return setSaid(null);
    if ("error" in r) return setSaid({ n: ++n.current, text: r.error, bad: true });
    setSaid({ n: ++n.current, text: onGo(r.mhz), bad: false });
    // the next number typed replaces this one
    field.current?.select();
  };
  const bad = !!said?.bad;
  return (
    <form className="rd-goto" onSubmit={go} noValidate>
      <label htmlFor={id}>
        Go to<span className="sr-only"> a frequency</span>
      </label>
      <Input
        ref={field}
        id={id}
        value={text}
        placeholder="101.5 MHz"
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="go"
        aria-invalid={bad || undefined}
        aria-describedby={bad ? `${id}-msg` : undefined}
        onChange={(e) => {
          setText(e.target.value);
          if (bad) setSaid(null);
        }}
        onBlur={() => {
          if (bad) setSaid(null);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            setText("");
            setSaid(null);
          }
        }}
      />
      <p className="rd-goto-msg" id={`${id}-msg`} aria-live="polite">
        {said && (
          <span key={said.n} className={said.bad ? "rd-goto-err" : "sr-only"}>
            {said.text}
          </span>
        )}
      </p>
    </form>
  );
}
