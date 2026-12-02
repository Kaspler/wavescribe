// A station's translation when it gave way, in its column: the server's calm sentence while it is
// paused (its words are still written down and alerts still work), then, on the Wavescribe
// machine, once it has resumed, the offer to translate the lines it left untranslated, a request's
// progress ("12 of 40 lines") with Stop, and what came of it. The same offer sits behind a "no
// translation" chip whose line had none because the Mac was busy or no model was ready
// (LaterMenuBody, in the chip's menu).
import { useEffect, useState } from "react";
import {
  LATER_ACTION,
  type LaterRequest,
  isEnded,
  laterWords,
  moreToAsk,
  pausedOf,
  refusalWords,
} from "../lib/later";
import { S } from "../lib/live";
import { type MenuApi, MenuItem } from "../lib/menu";
import { useTopics } from "../lib/store";
import { hm } from "../lib/time";
import type { Station } from "../lib/types";
import { Button, NeedLine, toast } from "../components/ui";
import { ApiError } from "../manage/api";
import { LT, dismissLater, loadLater, requestFor, startLater, stopLater } from "./later";

const lines = (n: number) => `${n} line${n === 1 ? "" : "s"}`;

/** A refusal or failure in plain words. */
function said(e: unknown, name: string): string {
  if (e instanceof ApiError)
    return refusalWords(e.code, name, e.message, Number(e.data?.skipped) || 0);
  return refusalWords(undefined, name, e instanceof Error ? e.message : String(e));
}

/** Starts a request for the station; the toast says it started, a refusal comes back as words. */
async function ask(st: Station): Promise<string | null> {
  try {
    const r = await startLater(st.id);
    toast(
      r
        ? `Translating ${lines(r.total)} of ${st.name} behind what is being said now`
        : "Translating",
    );
    return null;
  } catch (e) {
    return said(e, st.name);
  }
}

export function TranslationNote({ st }: { st: Station }) {
  useTopics("later", "status");
  const manage = S.manage;
  const [busy, setBusy] = useState<"ask" | "stop" | null>(null);
  const [why, setWhy] = useState<string | null>(null);
  useEffect(() => {
    if (manage) void loadLater();
  }, [manage, st.id]);
  const paused = pausedOf(S.live[st.id]?.translation_paused);
  const req = manage ? requestFor(st.id) : null;
  const resumed = manage ? LT.resumed[st.id] : undefined;
  const running = !!req && !isEnded(req);
  // Offered once translation runs again: after a pause this page saw end, or after a request
  // that stopped short or found more than it took.
  const offer =
    manage && S.canControl && !paused && !running && (!!resumed || (!!req && moreToAsk(req)));
  const closable = manage && !running && (!!req || (!paused && !!resumed));
  if (!paused && !req && !resumed && !why) return null;
  const press = async () => {
    setBusy("ask");
    setWhy(await ask(st));
    setBusy(null);
  };
  const stop = async (r: LaterRequest) => {
    setBusy("stop");
    try {
      await stopLater(r.id);
      setWhy(null);
    } catch (e) {
      setWhy(said(e, st.name));
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="col-tr">
      {paused && (
        <p>
          {paused.message}
          {paused.lines ? ` ${lines(paused.lines)} left untranslated so far.` : ""}
        </p>
      )}
      {!paused && resumed && !req && (
        <p>
          Translation resumed at <span className="num">{hm(resumed.at)}</span>.{" "}
          {lines(resumed.lines)} said while it was paused {resumed.lines === 1 ? "has" : "have"} no
          translation.
        </p>
      )}
      {req && <p className="col-tr-req">{laterWords(req)}</p>}
      {why && (
        <p className="col-tr-why" role="status">
          {why}
        </p>
      )}
      {(running || offer || closable) && (
        <div className="col-tr-actions">
          {running && S.canControl && (
            <Button
              size="sm"
              variant="secondary"
              icon="stop"
              busy={busy === "stop"}
              onClick={() => void stop(req!)}
            >
              Stop
            </Button>
          )}
          {offer && (
            <Button
              size="sm"
              variant="secondary"
              icon="languages"
              busy={busy === "ask"}
              onClick={() => void press()}
            >
              {LATER_ACTION}
            </Button>
          )}
          {closable && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setWhy(null);
                dismissLater(st.id);
              }}
            >
              Put this away
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** In the menu of a "no translation" chip whose line could be translated afterwards: why it has
 * none, then the offer, or the station's request with Stop while one runs. */
export function LaterMenuBody({ st, hint, menu }: { st: Station; hint: string; menu: MenuApi }) {
  useTopics("later");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<string | null>(null);
  useEffect(() => {
    void loadLater();
    setWhy(null);
  }, [menu.of]);
  const req = requestFor(st.id);
  const running = !!req && !isEnded(req);
  const note = `${menu.id}-why`;
  const press = async () => {
    if (busy) return;
    setBusy(true);
    const refused = await ask(st);
    setBusy(false);
    if (refused) setWhy(refused);
    else menu.close(true);
  };
  const stop = async () => {
    if (busy || !req) return;
    setBusy(true);
    try {
      await stopLater(req.id);
      menu.close(true);
    } catch (e) {
      setWhy(said(e, st.name));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <p className="menu-pop-note" id={note}>
        {hint}
      </p>
      {running && <p className="menu-pop-note">{laterWords(req!)}</p>}
      {running ? (
        <MenuItem onSelect={() => void stop()} aria-busy={busy || undefined}>
          Stop translating these lines
        </MenuItem>
      ) : (
        <MenuItem
          onSelect={() => void press()}
          aria-busy={busy || undefined}
          aria-describedby={note}
        >
          {LATER_ACTION}
        </MenuItem>
      )}
      {why && <NeedLine need={{ id: `${menu.id}-refused`, say: why }} told />}
    </>
  );
}
