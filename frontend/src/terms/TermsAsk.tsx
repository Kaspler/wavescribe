// What waits for the terms of use asks for them in one small panel, wherever the person was: Hear and
// Keep, a receiver, a model download, Ask, a summary, a test send. "Read the terms" opens them and,
// once accepted, brings the person back to where they were; they press again themselves.
import { useEffect, useRef } from "react";
import { Button } from "../components/ui";
import { go } from "../lib/router";
import { emit, useTopics } from "../lib/store";
import { TS, closeAsk } from "./state";
import { W } from "./words";
import "./terms.css";

export function TermsAsk() {
  useTopics("terms");
  const a = TS.asked;
  const read = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!a) return;
    read.current?.focus({ preventScroll: true });
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeAsk();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [a]);
  if (!a || TS.view?.accepted || location.hash === "#/terms") return null;
  const open = () => {
    TS.back = a.back;
    closeAsk();
    go("#/terms");
  };
  return (
    <section
      className="terms-ask"
      role="dialog"
      aria-labelledby="terms-ask-h"
      aria-describedby="terms-ask-p"
    >
      <h2 id="terms-ask-h">{W.askHead}</h2>
      <p id="terms-ask-p">{W.ask(a.what)}</p>
      <div className="terms-ask-acts">
        <Button ref={read} variant="primary" onClick={open}>
          {W.askRead}
        </Button>
        <Button variant="ghost" onClick={closeAsk}>
          {W.notNow}
        </Button>
      </div>
    </section>
  );
}

/** After "Not now" on a changed text: said once, under the header, until it is accepted. */
export function TermsBanner() {
  useTopics("terms");
  const v = TS.view;
  if (!v?.required || !v.changed || v.accepted || !TS.skipped) return null;
  return (
    <div className="terms-banner" role="status">
      <span>{W.banner}</span>
      <Button
        size="sm"
        onClick={() => {
          TS.skipped = false;
          emit("terms");
        }}
      >
        {W.bannerSee}
      </Button>
    </div>
  );
}
