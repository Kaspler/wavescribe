// While Summary or Ask is off for want of the model that writes (code no_llm), this machine's
// page offers that model where the person is: its name and size, Download (its licence accepted
// first where it asks), the download's progress, a failure with Retry; nothing to download when
// none fits or it is on disk already. Other devices say what they said before. One look at
// /api/manage/models serves every place that shows it; it looks often only while downloading.
import { useEffect, useRef, useState } from "react";
import { S, loadState } from "../lib/live";
import {
  type LlmFor,
  type LlmOffer,
  type ModelsView,
  licenceName,
  llmOffer,
  llmWords,
  modelName,
  progressText,
  roomText,
} from "../lib/models";
import { emit, useTopics } from "../lib/store";
import { v1 } from "../lib/http";
import { Icon } from "../components/Icon";
import { ActButton, Button, Check, LinkButton, cx } from "../components/ui";
import { T } from "./strings";

const FAST_MS = 2000; // while it downloads
const SLOW_MS = 30000;

const L = { view: null as ModelsView | null, users: 0, timer: 0, was: "" };
const offNow = () => S.askCode === "no_llm" || S.digestCode === "no_llm";

async function look(): Promise<void> {
  clearTimeout(L.timer);
  if (!L.users) return;
  if (!document.hidden) {
    try {
      const m = (await v1("GET", "/api/v1/models")) as unknown as ModelsView;
      const o = llmOffer(m);
      // Downloaded, or found on disk: this run takes it up on its own, so the page asks again
      // what is off before it says anything (for a moment, until the run has it).
      if (o?.kind === "here" && L.was !== "here") {
        for (let i = 0; i < 3 && offNow(); i++) {
          await loadState().catch(() => {});
          if (offNow() && i < 2) await new Promise((r) => setTimeout(r, 1000));
        }
      }
      L.was = o?.kind || "";
      L.view = m;
      emit("llmoffer");
    } catch {
      /* the next look tries again */
    }
  }
  if (L.users)
    L.timer = window.setTimeout(look, llmOffer(L.view)?.kind === "downloading" ? FAST_MS : SLOW_MS);
}

/** The offer while `on` (this machine, and the model is what is missing); null before the first
 * look, or from a server that doesn't name the model. */
export function useLlmOffer(on: boolean): LlmOffer | null {
  useTopics("llmoffer");
  useEffect(() => {
    if (!on) return;
    L.users += 1;
    if (L.users === 1) void look();
    const back = () => {
      if (!document.hidden) void look();
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      L.users -= 1;
      document.removeEventListener("visibilitychange", back);
      if (!L.users) clearTimeout(L.timer);
    };
  }, [on]);
  return on ? llmOffer(L.view) : null;
}

/** The offer drawn under Summary's or Ask's sentence. */
export function LlmOfferView({
  o,
  what,
  className,
}: {
  o: LlmOffer;
  what: LlmFor;
  className?: string;
}) {
  const [accepting, setAccepting] = useState(false);
  const [nc, setNc] = useState(false);
  const w = llmWords(o, what);
  // Download, Retry or the licence's button gives way to the progress: the line that says what
  // happens now takes the focus, rather than the page losing it.
  const line = useRef<HTMLParagraphElement>(null);
  const was = useRef(o.kind);
  useEffect(() => {
    if (
      was.current !== o.kind &&
      (document.activeElement === document.body || !document.activeElement)
    )
      line.current?.focus();
    was.current = o.kind;
  }, [o.kind]);
  const e = o.kind === "none" ? null : o.entry;
  const [fits, room] =
    o.kind === "get" ? roomText(o.entry.left_bytes, o.entry.free_bytes) : [true, null];
  const download = async () => {
    await v1("POST", "/api/v1/models/{id}/fetch", { params: { id: e!.id } });
    await look();
  };
  return (
    <div className={cx("llm-offer", className)}>
      <p ref={line} tabIndex={-1} className="llm-line" aria-live="polite">
        {o.kind === "failed" ? <span className="is-trouble">{w.line}</span> : w.line}
      </p>
      {o.kind === "downloading" &&
        (() => {
          const [amount, pace] = progressText(o.job);
          return (
            <div className="llm-progress">
              <progress
                max={100}
                value={
                  o.job.percent ??
                  (o.job.total_bytes ? (100 * (o.job.bytes || 0)) / o.job.total_bytes : undefined)
                }
                aria-label={`${modelName(e!)} downloaded`}
              />
              <span>
                {amount} · {pace}
              </span>
            </div>
          );
        })()}
      {!fits && room && <p className="llm-line is-trouble">{room}</p>}
      {accepting && e ? (
        <div className="llm-accept">
          <p className="llm-line">
            {modelName(e)} is under {licenceName(e.license)}.{" "}
            {e.license_url && (
              <>
                <a href={e.license_url} target="_blank" rel="noopener">
                  Read the licence <Icon name="external" size={12} />
                </a>{" "}
                before accepting.
              </>
            )}
          </p>
          {e.tier === "restricted" && (
            <Check checked={nc} onChange={setNc}>
              I will use it for non-commercial purposes only
            </Check>
          )}
          <span className="llm-acts">
            <ActButton
              size="sm"
              variant="primary"
              done="Accepted"
              disabled={e.tier === "restricted" && !nc}
              run={async () => {
                await v1("POST", "/api/v1/models/{id}/accept", {
                  params: { id: e.id },
                  body: { license: e.license ?? "", non_commercial: nc },
                });
                setAccepting(false);
                await look();
              }}
            >
              I accept {licenceName(e.license)}
            </ActButton>
            <Button size="sm" variant="ghost" onClick={() => setAccepting(false)}>
              Cancel
            </Button>
          </span>
        </div>
      ) : w.act === "settings" ? (
        <LinkButton size="sm" variant="secondary" icon="right" href="#/settings/languages">
          {T.languagesAndModels}
        </LinkButton>
      ) : w.act === "accept" ? (
        <Button size="sm" onClick={() => setAccepting(true)}>
          {w.label}
        </Button>
      ) : w.act ? (
        <ActButton
          size="sm"
          variant="primary"
          icon="download"
          done="Download started"
          disabled={!fits}
          run={download}
        >
          {w.label}
        </ActButton>
      ) : null}
    </div>
  );
}
