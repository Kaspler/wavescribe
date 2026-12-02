// The one panel a click to hear may need (hearAsk.ts): the kind's own question (the person's tick,
// never given for them), what a receiver borrowed there leaves meanwhile, or the look around or
// scan holding the one that reaches it. One panel, once: a kind asks only the first time, and
// "Don't ask again" (never ticked for the person) makes taking a receiver go by itself after. A
// look (a receiver moved there to look) asks only what the receiver leaves, the same way.
import { useEffect, useRef, useState } from "react";
import { Button, Check, useTold } from "../components/ui";
import { useTopics } from "../lib/store";
import {
  closeHearPanel,
  HEAR_ASK_TOPIC,
  hearPanel,
  busyLine,
  panelTitle,
  type HearPanel,
} from "./hearAsk";
import { ListenTick } from "./need";
import { leavesWords } from "./loan";

const TICK = "hear-ask-tick";

export function HearAskDialog() {
  useTopics(HEAR_ASK_TOPIC);
  const p = hearPanel(),
    box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = box.current;
    if (!d) return;
    if (p && !d.open) d.showModal();
    if (!p && d.open) d.close();
  }, [p?.n]);
  return (
    <dialog
      ref={box}
      className="rd-ask"
      aria-labelledby="rd-ask-h"
      onClose={closeHearPanel}
      onPointerDown={(e) => {
        if (e.target === box.current) closeHearPanel();
      }}
    >
      {p && <Asking key={p.n} p={p} />}
    </dialog>
  );
}

function Asking({ p }: { p: HearPanel }) {
  const [tick, setTick] = useState(false),
    [always, setAlways] = useState(false);
  const told = useTold();
  const listen = () => {
    if (p.tick && !tick) return told.tell(TICK);
    p.go({
      acknowledge: tick,
      take: !!p.wouldStop,
      always: !!p.wouldStop && always,
      stopLook: false,
      whenDone: false,
    });
  };
  return (
    <form
      method="dialog"
      className="rd-ask-in"
      onSubmit={(e) => {
        e.preventDefault();
        listen();
      }}
    >
      <h2 id="rd-ask-h">
        {p.verb === "look"
          ? `Look at ${panelTitle(p)} with Receiver ${(p.wouldStop?.receiver ?? p.looking?.receiver ?? "").toUpperCase()}?`
          : `Listen to ${panelTitle(p)}?`}
      </h2>
      {p.tick && (
        <ListenTick
          id={TICK}
          says={p.tick.says}
          warning={p.tick.warning}
          checked={tick}
          onChange={setTick}
          told={told}
        />
      )}
      {p.wouldStop && (
        <>
          <p className="rd-ask-l">
            {p.wouldStop.words || leavesWords(p.wouldStop, p.verb === "look" ? "look" : "listen")}
          </p>
          <Check checked={always} onChange={setAlways}>
            Don't ask again: always do this
          </Check>
        </>
      )}
      {p.looking ? (
        <>
          <p className="rd-ask-l">{busyLine(p.looking)}</p>
          <div className="rd-actions">
            <Button
              variant="primary"
              type="button"
              onClick={() =>
                p.tick && !tick
                  ? told.tell(TICK)
                  : p.go({
                      acknowledge: tick,
                      take: false,
                      always: false,
                      stopLook: false,
                      whenDone: true,
                    })
              }
            >
              {p.verb === "look" ? "Look when it's done" : "Listen when it's done"}
            </Button>
            <Button
              variant="secondary"
              type="button"
              onClick={() =>
                p.tick && !tick
                  ? told.tell(TICK)
                  : p.go({
                      acknowledge: tick,
                      take: false,
                      always: false,
                      stopLook: true,
                      whenDone: false,
                    })
              }
            >
              {p.verb === "look"
                ? `Stop ${p.looking.what === "scanning" ? "the scan" : "the look around"} and look here`
                : `Stop ${p.looking.what === "scanning" ? "the scan" : "looking"} and listen now`}
            </Button>
            <Button variant="ghost" type="button" onClick={closeHearPanel}>
              Not now
            </Button>
          </div>
        </>
      ) : (
        <div className="rd-actions">
          <Button variant="primary" type="submit">
            {p.verb === "look" ? "Look here" : "Listen here"}
          </Button>
          <Button variant="ghost" type="button" onClick={closeHearPanel}>
            Not now
          </Button>
        </div>
      )}
    </form>
  );
}
