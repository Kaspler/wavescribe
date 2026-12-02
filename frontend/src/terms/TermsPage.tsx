// The terms of use: "Before you start", the first thing shown while nothing is accepted; "The terms
// of use have changed" when a new version waits; and the same text read again from Help or
// Settings → About (#/terms). One page that scrolls, with the tick and the button in a bar at its
// foot. The text is the server's Markdown drawn as text (help/markdown.ts, help/Doc.tsx): never
// HTML from the file.
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Button, toast } from "../components/ui";
import { Blocks, type DocCtx } from "../help/Doc";
import { parseMarkdown } from "../help/markdown";
import { go } from "../lib/router";
import { useTopics } from "../lib/store";
import { TS, acceptTerms, canQuit, loadTerms, quitApp, saveCopy, skip } from "./state";
import { W, acceptedLine, changedLead, textBlocks } from "./words";
import { AskedAgain } from "../manage/AskedAgain";
import "./terms.css";

export type TermsMode = "first" | "changed" | "read";

// One small picture per line of the summary: this computer, you, a warning.
const PICS = [
  <svg key="pc" viewBox="0 0 24 24">
    <rect x="4" y="5" width="16" height="10.5" rx="1.5" />
    <path d="M2.5 19h19" />
  </svg>,
  <svg key="you" viewBox="0 0 24 24">
    <circle cx="12" cy="8" r="3.4" />
    <path d="M5 20c.8-3.8 3.6-5.8 7-5.8s6.2 2 7 5.8" />
  </svg>,
  <svg key="warn" viewBox="0 0 24 24">
    <path d="M12 3.5 21.5 20h-19z" />
    <path d="M12 10v4.5M12 17.2v.3" />
  </svg>,
];

const CTX: DocCtx = { here: "TERMS.md", guides: [], anchors: new Map() };

/** Back where the person came from: the place that asked, else the page before. */
function goBack() {
  const back = TS.back;
  TS.back = null;
  if (back) go(back);
  else if (history.length > 1) history.back();
  else go("#/help");
}

export default function TermsPage({ mode }: { mode: TermsMode }) {
  useTopics("terms");
  const v = TS.view;
  const [ticked, setTicked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const h1 = useRef<HTMLHeadingElement>(null);
  const why = useId();
  useEffect(() => {
    loadTerms();
  }, []);
  useEffect(() => {
    h1.current?.focus({ preventScroll: true });
    setTicked(false);
    setError(null);
  }, [mode]);
  const alone = mode !== "read";
  const reading = mode === "read" && !!v?.accepted;
  const heading =
    mode === "first"
      ? v?.heading || W.first
      : mode === "changed"
        ? v?.heading || W.changed
        : W.read;
  useEffect(() => {
    document.title = `${heading} · Wavescribe`;
    return () => {
      document.title = "Wavescribe";
    };
  }, [heading]);
  const blocks = useMemo(() => textBlocks(parseMarkdown(v?.markdown || "")), [v?.markdown]);

  const accept = async () => {
    setBusy(true);
    setError(null);
    const r = await acceptTerms();
    setBusy(false);
    if (!r.ok) {
      setError(r.error);
      setTicked(false);
      return;
    }
    toast(W.accepted);
    if (mode === "read") goBack();
  };
  const save = () => {
    if (!saveCopy()) toast(W.saveFailed, true);
  };
  const notNow = () => (mode === "changed" ? skip() : goBack());

  const lead =
    mode === "first"
      ? W.leadFirst
      : mode === "changed"
        ? v
          ? changedLead(v)
          : ""
        : v
          ? (acceptedLine(v) ?? W.leadNotYet)
          : "";
  return (
    <div className={`terms${alone ? " is-alone" : ""}`}>
      {alone && (
        <header className="terms-top">
          <strong>Wavescribe</strong>
          {mode === "first" && (
            <button type="button" className="terms-skip" onClick={skip}>
              {W.skip}
            </button>
          )}
        </header>
      )}
      <main className="terms-main" id="main" tabIndex={-1}>
        <div className="terms-col">
          {mode === "first" && <p className="terms-eyebrow">{W.eyebrowFirst}</p>}
          <h1 ref={h1} tabIndex={-1}>
            {heading}
          </h1>
          {!v ? (
            <p className="terms-lead">{TS.view === null ? "Loading…" : W.failed}</p>
          ) : !v.available ? (
            <p className="terms-lead">{W.failed}</p>
          ) : (
            <>
              <p className="terms-lead">
                {lead}
                {mode === "changed" && v.what_changed?.length ? ` ${W.whatChanged}` : ""}
              </p>
              {!v.accepted && <AskedAgain what="terms" className="terms-again" />}
              {mode === "changed" && !!v.what_changed?.length && (
                <ul className="terms-what">
                  {v.what_changed.map((x, i) => (
                    <li key={i}>{x}</li>
                  ))}
                </ul>
              )}
              {mode === "changed" && <p className="terms-took">{W.carriesOn}</p>}
              {!!v.summary?.length && (
                <ul className="terms-gist" aria-label="In short">
                  {v.summary.map((line, i) => (
                    <li key={i}>
                      <span className="terms-pic" aria-hidden="true">
                        {PICS[i] ?? null}
                      </span>
                      <p>{line}</p>
                    </li>
                  ))}
                </ul>
              )}
              <div className="terms-ver">
                <span>{v.version ? W.version(v.version) : W.read}</span>
                <Button onClick={save}>{W.save}</Button>
              </div>
              <div className="terms-text">
                <Blocks blocks={blocks} ctx={CTX} />
              </div>
              {reading && (
                <p className="terms-back">
                  <Button icon="back" onClick={goBack}>
                    {W.back}
                  </Button>
                </p>
              )}
            </>
          )}
        </div>
      </main>
      {v?.available && !reading && (
        <div className="terms-foot">
          <label className="terms-agree">
            <input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} />
            {W.tick}
          </label>
          <span className="terms-sp" />
          {error && (
            <p className="terms-error" role="alert">
              {error}
            </p>
          )}
          {mode !== "first" && (
            <button type="button" className="terms-link" onClick={notNow}>
              {W.notNow}
            </button>
          )}
          {mode === "first" && canQuit() && <Button onClick={quitApp}>{W.quit}</Button>}
          <Button
            variant="primary"
            disabled={!ticked}
            busy={busy}
            aria-describedby={ticked ? undefined : why}
            onClick={accept}
          >
            {mode === "first" ? W.acceptContinue : W.accept}
          </Button>
          <span className="sr-only" id={why}>
            {W.tickFirst}
          </span>
        </div>
      )}
    </div>
  );
}
