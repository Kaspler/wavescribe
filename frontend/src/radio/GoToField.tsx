// Go to a frequency: for people who know a number. Enter shows it, as a click there would; Escape
// clears it (and, as anywhere on the screen, what is shown). Nothing is asked of the server: what
// isn't a frequency, or is past what the receivers reach, is said at once under the field. With
// `digits`, a digit 1 to 9 typed anywhere on the screen (but a field, a dialog or a menu) starts a
// number here (0 shows the whole scale).
import { type FocusEvent, useEffect, useRef, useState } from "react";
import { Input } from "../components/ui";
import { goTo, goToHint, type GoToBand, type Offer, startDigit } from "./goto";
import type { Reach } from "../lib/reach";

/** Whether focus leaves the field for another part of its own form: the offer beside it. */
function toOwnForm(e: FocusEvent<HTMLInputElement>): boolean {
  const to = e.relatedTarget;
  return to instanceof Node && !!e.currentTarget.form?.contains(to);
}

/** `onGo` shows the frequency and gives the sentence a screen reader hears for it. */
export function GoTo({
  id,
  reaches,
  bands = [],
  onGo,
  digits = false,
}: {
  id: string;
  reaches: readonly Reach[];
  /** The band plan as the server gives it: kHz offered where the digits name a broadcast channel
   * below 30 MHz, and the server's sentence for a band none here reaches. */
  bands?: readonly GoToBand[];
  onGo: (mhz: number) => string;
  digits?: boolean;
}) {
  const [text, setText] = useState("");
  const [said, setSaid] = useState<{
    n: number;
    text: string;
    bad: boolean;
    offer?: Offer;
  } | null>(null);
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
    const r = goTo(text, reaches, bands);
    if (!r) return setSaid(null);
    if ("error" in r) return setSaid({ n: ++n.current, text: r.error, bad: true, offer: r.offer });
    setSaid({ n: ++n.current, text: onGo(r.mhz), bad: false, offer: r.offer });
    // the next number typed replaces this one
    field.current?.select();
  };
  const bad = !!said?.bad;
  // the kHz offered: gone there as if typed with its k
  const take = (o: Offer) => {
    setText(`${+(o.mhz * 1000).toFixed(3)}k`);
    setSaid({ n: ++n.current, text: onGo(o.mhz), bad: false });
  };
  return (
    <form className="rd-goto" onSubmit={go} noValidate>
      <label htmlFor={id}>
        Go to<span className="sr-only"> a frequency</span>
      </label>
      <Input
        ref={field}
        id={id}
        value={text}
        placeholder={goToHint(reaches)}
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="go"
        aria-invalid={bad || undefined}
        aria-describedby={bad ? `${id}-msg` : undefined}
        onChange={(e) => {
          setText(e.target.value);
          if (bad || said?.offer) setSaid(null);
        }}
        onBlur={(e) => {
          // not while going to the offer beside it
          const toOffer = toOwnForm(e);
          if ((bad || said?.offer) && !toOffer) setSaid(null);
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
        {said?.offer && <OfferLink offer={said.offer} take={take} />}
      </p>
    </form>
  );
}

/** The kHz offered beside the field, and the button that goes there. */
function OfferLink({ offer, take }: { offer: Offer; take: (o: Offer) => void }) {
  return (
    <span className="rd-goto-offer">
      {offer.words && <>{offer.words} </>}
      <button type="button" className="rd-link" onClick={() => take(offer)}>
        Go there
      </button>
    </span>
  );
}
