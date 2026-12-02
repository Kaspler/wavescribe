// One setting line for Settings: whether taking a receiver from what it does, to listen or to look
// somewhere else, asks first each time or goes by itself (radio.ear.take, on the server). The
// panel's "Don't ask again" sets the same. A kind's own question is never skipped by it: that tick
// is always the person's. In Settings → Radio, under the band plan.
import { useEffect, useState } from "react";
import { Field, Segmented, toast } from "../components/ui";
import { loanCalls } from "./data";
import type { TakeChoice } from "./loan";

const CHOICES: { value: TakeChoice; label: string }[] = [
  { value: "ask", label: "Ask each time" },
  { value: "always", label: "Always" },
];

export function EarTakeSetting() {
  const [take, setTake] = useState<TakeChoice>("ask");
  useEffect(() => {
    let on = true;
    void loanCalls.take().then((t) => on && setTake(t));
    return () => {
      on = false;
    };
  }, []);
  const choose = (t: TakeChoice) => {
    const was = take;
    setTake(t);
    loanCalls.remember(t).catch(() => {
      setTake(was);
      toast("Not saved: Wavescribe didn't answer", true);
    });
  };
  return (
    <Field label="Borrow a receiver to listen or look">
      <Segmented
        label="Borrow a receiver to listen or look"
        value={take}
        onChange={choose}
        options={CHOICES}
      />
    </Field>
  );
}
