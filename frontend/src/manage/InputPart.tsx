// A radio of your own in its station's settings (the card's editor, StationEditor in Stations.tsx):
// its kind of radio, and under it how it comes in. A microphone's let-out switch is never on for
// them: only an admin, on the Mac Wavescribe runs on, turns it on, and the page says so plainly
// anywhere else. An input the person may say is a cable offers that; one that sounds like a
// microphone offers the admin's own step to count it as a cable, and once counted, to count it as
// a microphone again. Each is its own call.
import { useEffect, useState } from "react";
import { ActButton, Check, Switch, useTold } from "../components/ui";
import type { UpdateStation } from "../lib/api-types";
import { v1 } from "../lib/http";
import { type Listed, type Via } from "../lib/inputs";
import { useTopics } from "../lib/store";
import { needAt } from "../lib/needs";
import { CountAsCable, HERE, KindField, askInputs, useKindChoice } from "../shell/OwnRadio";
import { StationEditor } from "./Stations";

const said = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** The station's settings, and for a radio of your own, how it comes in. */
export function EditorAndInput(props: Parameters<typeof StationEditor>[0]) {
  return (
    <>
      <StationEditor {...props} />
      {props.s.kind === "input" && <InputPart s={props.s} reload={props.reload} />}
    </>
  );
}

/** A station on a sound input as the stations list says it. */
interface Viewed {
  id: string;
  name: string;
  privacy?: string | null;
  input?: { via: Via; keeps_sound: boolean; leaves: boolean | null } | null;
}

export const LET_OUT = "Let what it writes down leave this Mac";
export const ADMIN_ONLY = "Only an admin, on the Mac Wavescribe runs on, can change this.";

/** Its input as GET /api/v1/inputs lists it (who may count it as a cable), while plugged in:
 * unplugged, it isn't listed, so no cable step shows until it is plugged in again. Where the
 * server doesn't tell this page the inputs (HERE), its steps are only said. */
function InputPart({ s, reload }: { s: Viewed; reload: () => Promise<void> }) {
  const [listed, setListed] = useState<Listed | null>(null);
  useEffect(() => {
    void askInputs().then(
      (got) => "inputs" in got && setListed(got.inputs.find((i) => i.station === s.id) ?? null),
    );
  }, [s.id]);
  return <InputSettings s={s} reload={reload} listed={listed} />;
}

export function InputSettings({
  s,
  reload,
  listed,
}: {
  s: Viewed;
  reload: () => Promise<void>;
  listed: Listed | null;
}) {
  useTopics("inputs");
  const start = s.privacy || "broadcast";
  const k = useKindChoice(true, start);
  const [trouble, setTrouble] = useState<string | null>(null);
  const told = useTold();
  const inp = s.input;
  if (!inp) return null;
  const change = async (body: UpdateStation["body"]) => {
    setTrouble(null);
    try {
      await v1("POST", "/api/v1/stations/{id}", { params: { id: s.id }, body });
      await reload();
    } catch (e) {
      setTrouble(said(e));
    }
  };
  const need = k.untick ? needAt(MISSING, "keep-tick") : undefined;
  return (
    <div className="m-form own-edit">
      <KindField k={k} id={`ed-${s.id}-kind`} need={need} told={told.is("keep-tick")} />
      {k.kind !== start && (
        <ActButton
          size="sm"
          variant="secondary"
          run={async () => {
            if (k.untick) return told.tell("keep-tick");
            await k.confirm();
            await change({ privacy: k.kind });
          }}
        >
          Save the kind
        </ActButton>
      )}
      {inp.via === "microphone" && <LetOut id={s.id} leaves={!!inp.leaves} reload={reload} />}
      {listed?.cable === "yours" && (
        <Check
          checked={inp.via === "cable"}
          onChange={(v) => change({ input: { via: v ? "cable" : "microphone" } })}
        >
          This is a cable from a radio
        </Check>
      )}
      {listed?.cable === "admin" && inp.via === "microphone" && (
        <CountAsCable st={s} done={reload} />
      )}
      {listed?.cable === "admin" && inp.via === "cable" && (
        <MicrophoneAgain id={s.id} reload={reload} />
      )}
      {trouble && (
        <p className="m-line" role="alert">
          {trouble}
        </p>
      )}
    </div>
  );
}

const MISSING = [{ id: "keep-tick", say: "Tick this to listen to this kind of radio." }];

export const COUNTED_CABLE =
  "An admin counts it as a cable: its sound is kept and can be played, and what it writes down goes where its kind of radio's goes.";

/** An input that sounds like a microphone, counted as a cable by an admin: their own call takes
 * it back, here only. */
export function MicrophoneAgain({ id, reload }: { id: string; reload: () => Promise<void> }) {
  const [trouble, setTrouble] = useState<string | null>(null);
  const back = async () => {
    setTrouble(null);
    try {
      await v1("POST", "/api/v1/stations/{id}/microphone", {
        params: { id },
        body: { leaves: false },
      });
      await reload();
    } catch (e) {
      setTrouble(said(e));
    }
  };
  return (
    <div className="own-step">
      <p className="m-hint">
        {COUNTED_CABLE} {!HERE.here && ADMIN_ONLY}
      </p>
      {HERE.here && (
        <ActButton size="sm" variant="secondary" icon="mic" run={back}>
          Count it as a microphone again
        </ActButton>
      )}
      {trouble && (
        <p className="m-line" role="alert">
          {trouble}
        </p>
      )}
    </div>
  );
}

/** Whether what a microphone writes down may leave this Mac: off until an admin, here, turns it
 * on, with the room said beside it in the server's words. */
export function LetOut({
  id,
  leaves,
  reload,
}: {
  id: string;
  leaves: boolean;
  reload: () => Promise<void>;
}) {
  const [trouble, setTrouble] = useState<string | null>(null);
  const turn = async (v: boolean) => {
    setTrouble(null);
    try {
      await v1("POST", "/api/v1/stations/{id}/microphone", {
        params: { id },
        body: { leaves: v },
      });
      await reload();
    } catch (e) {
      setTrouble(said(e));
    }
  };
  return (
    <div className="own-letout">
      {HERE.here ? (
        <Switch checked={leaves} onChange={turn} label={LET_OUT} />
      ) : (
        <p className="m-line">
          {leaves
            ? "What it writes down may leave this Mac."
            : "What it writes down stays on this Mac."}
        </p>
      )}
      <p className="m-hint">{HERE.here ? HERE.says?.room : ADMIN_ONLY}</p>
      {trouble && (
        <p className="m-line" role="alert">
          {trouble}
        </p>
      )}
    </div>
  );
}
