// A radio of your own on Radio: one chip per station on a sound input, after the receivers and
// before Add a receiver, with its lamp. Pressed, its row: the kind of radio, how it comes in and
// what is done with it; then the live level and the last words while it runs, else what the last
// test on this page found ("Not tested yet" before one), or why it hears nothing in the server's
// words; Test the sound only while it is stopped, never unplugged, and only where the server tells
// this page the inputs (an admin, on this computer: HERE); Settings; Start or Stop.
import { useEffect, useRef, useState } from "react";
import { ActButton, Button, Lamp, cx, useDismiss } from "../components/ui";
import { Icon } from "../components/Icon";
import { v1 } from "../lib/http";
import { NOT_PLUGGED_ROW, type OwnRow, TESTED, inputMark, ownRow } from "../lib/inputs";
import { kindLabel } from "../lib/kinds";
import { langNameEn } from "../lib/lang";
import { S, pressStart, pressStop } from "../lib/live";
import { useTopics } from "../lib/store";
import type { Station } from "../lib/types";
import { askCard } from "../shell/cardAsk";
import { HERE, Scale, TestResult, askInputs, useInputTest } from "../shell/OwnRadio";

/** The stations on a sound input, in the stations' order. */
export function OwnChips() {
  useTopics("state", "status", "inputs");
  const some = S.stations.some((s) => s.input);
  useEffect(() => {
    if (some) void askInputs(); // whether its steps are this page's, and the server's words
  }, [some]);
  return (
    <>
      {S.stations
        .filter((s) => s.input)
        .map((s) => (
          <OwnChip key={s.id} st={s} />
        ))}
    </>
  );
}

function OwnChip({ st }: { st: Station }) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null),
    box = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, box]);
  const mark = inputMark(st);
  if (!st.input || !mark) return null;
  const row = ownRow({ ...st, input: st.input }, S.live[st.id], TESTED.get(st.id));
  const id = `rd-own-${st.id}`;
  return (
    <span className="rd-add rd-own">
      <button
        ref={btn}
        type="button"
        className={cx("rd-rxchip rd-ownchip", row.lamp === "trouble" && "in-trouble")}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <Lamp state={row.lamp} />
        <Icon name={mark.icon} size={14} aria-hidden="true" />
        <span className="w">{st.name}</span>
        <span className="sr-only">, {mark.name}</span>
      </button>
      {open && (
        <div
          ref={box}
          id={id}
          className="pop rd-addpop rd-ownpop"
          role="dialog"
          aria-label={st.name}
        >
          <OwnRowView st={st} row={row} />
        </div>
      )}
    </span>
  );
}

/** "Broadcast radio · USB Audio Device · translated into English": its kind, how it comes in (the
 * input's name where this page may know it), and what is done with it. */
export function ownLine(st: Station, device?: string | null): string {
  const does =
    st.transcribe === false
      ? "sound only"
      : st.translate_to.length
        ? `translated into ${st.translate_to.map(langNameEn).join(", ")}`
        : "written down";
  const via = st.input?.via === "cable" ? "by cable" : "by microphone";
  return [kindLabel(S.kindNames, st.privacy || "broadcast"), device || via, does].join(" · ");
}

/** Its row: what it is, how it sounds now or last sounded, and what can be done. */
export function OwnRowView({ st, row }: { st: Station; row: OwnRow }) {
  const device = useDevice(st.id);
  const { test, setTest, runTest } = useInputTest();
  const testIt = async () => {
    const got = await askInputs();
    if (!("inputs" in got)) return setTest({ at: "refused", text: got.why });
    const found = got.inputs.find((i) => i.station === st.id);
    if (!found) return setTest({ at: "refused", text: NOT_PLUGGED_ROW });
    const answer = await runTest(found);
    if (answer) TESTED.set(st.id, answer);
  };
  const last = st.running ? S.utts[st.id]?.at(-1)?.text : null;
  return (
    <div className="own-row">
      <h2 className="own-row-h">{st.name}</h2>
      <p className="m-hint">{ownLine(st, device)}</p>
      {test.at === "none" ? (
        <div className={cx("own-test", row.level && `is-${row.level}`)} role="status">
          {(row.word || row.says) && (
            <p className="own-level">
              {row.word && <b>{row.word}</b>} {row.says && <span>{row.says}</span>}
            </p>
          )}
          {st.running && <Scale db={row.db} />}
          {row.fix && <p className="m-hint">{row.fix}</p>}
          {last && (
            <p className="own-words" lang={st.language} dir="auto">
              {last}
            </p>
          )}
        </div>
      ) : (
        <TestResult own={{ test, via: st.input?.via ?? null }} />
      )}
      <div className="m-actions">
        {row.testable && HERE.here && (
          <ActButton size="sm" variant="secondary" icon="pulse" run={testIt}>
            {test.at === "done" ? "Test again" : "Test the sound"}
          </ActButton>
        )}
        <Button size="sm" variant="ghost" icon="gear" onClick={() => askCard(st.id, true)}>
          Settings
        </Button>
        {S.canControl && (
          <ActButton
            size="sm"
            variant="ghost"
            icon={st.running ? "stop" : "play"}
            run={async () => void (st.running ? pressStop(st.id) : pressStart(st.id))}
          >
            {st.running ? "Stop" : "Start"}
          </ActButton>
        )}
      </div>
    </div>
  );
}

/** The input's name, where this page may know it (the stations list says it on this machine). */
function useDevice(id: string): string | null {
  const [device, setDevice] = useState<string | null>(null);
  useEffect(() => {
    v1("GET", "/api/v1/stations")
      .then((v) => setDevice(v.stations.find((s) => s.id === id)?.input?.device ?? null))
      .catch(() => {});
  }, [id]);
  return device;
}
