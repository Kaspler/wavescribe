// A radio of your own in the one Keep (KeepDialog.tsx): the sound inputs by the names the Mac gives
// them (reading them asks nothing of the person), how each is guessed to come in, the kind of radio
// it hears with its own tick where that kind asks one, and Test the sound, the first act that
// listens. Adding never waits for a test: one added untested says so on its row. An input that
// sounds like a microphone is added as one, and only an admin's own call after that counts it as a
// cable (CountAsCable), its box never ticked for them. The words are in lib/inputs.ts.
import { useEffect, useState } from "react";
import {
  ActButton,
  Button,
  Check,
  Field,
  NeedLine,
  NeedTick,
  Select,
  cx,
  toast,
  useTold,
} from "../components/ui";
import { type Confirmations, askFor, asksFirst } from "../manage/confirmWords";
import { refreshPage } from "../manage/api";
import type { ConfirmRadioKind } from "../lib/api-types";
import { confirmKind } from "../lib/confirmations";
import { ApiError, v1 } from "../lib/http";
import {
  CABLE_HOW,
  HEARD_CAPTION,
  LEVEL_TITLE,
  type Listed,
  NOT_TESTED,
  OWN_INTRO,
  type InputSays,
  ROOM_KEPT,
  SCANNER_HINT,
  SOUNDS_LIKE_MIC,
  TESTED,
  TESTING,
  type Tested,
  addedVia,
  levelFix,
  testRequest,
  onScale,
  viaGuess,
} from "../lib/inputs";
import { type KindRules, kindLabel, kindWarning, kindsFor } from "../lib/kinds";
import { S } from "../lib/live";
import { emit, useTopics } from "../lib/store";
import { type Need, needAt } from "../lib/needs";
import { ListenTick } from "../radio/need";
import { closeKeep } from "./keep";
import type { KeptStation } from "./keepWords";
import "./keep.css";

export { OWN_INTRO };

type Kind = ConfirmRadioKind["params"]["kind"];
const KINDS: readonly Kind[] = ["broadcast", "amateur", "utility", "private", "digital"];
const kindOf = (k: string): Kind => KINDS.find((x) => x === k) ?? "broadcast";
const said = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** What GET /api/v1/inputs last answered on this page. `here` while it answers: only the page and
 * admin tokens on this computer are told the inputs, so a sound input's own steps (testing it,
 * counting one as a cable, letting a microphone out) go by /api/v1's own rule, never a copy of
 * it. `says`, the server's sentences, said before a choice. */
export const HERE: { here: boolean; says: InputSays | null } = { here: false, says: null };

/** This computer's sound inputs, as the server tells them; else its sentence for why not. */
export async function askInputs(): Promise<{ inputs: Listed[] } | { why: string }> {
  try {
    const v = await v1("GET", "/api/v1/inputs");
    Object.assign(HERE, { here: true, says: v.says });
    return { inputs: v.inputs };
  } catch (e) {
    HERE.here = false;
    return { why: said(e) };
  } finally {
    emit("inputs");
  }
}

export type Test =
  | { at: "none" }
  | { at: "running" }
  | { at: "done"; answer: Tested }
  /** `field`: the form's field the refusal is about (400 bad_language: Language). */
  | { at: "refused"; text: string; field?: "language" };

/** The kinds a radio of your own may be added as, in the server's order: those open now and those
 * a confirmation to listen opens; broadcast where the server gives no rules. */
export function kindsToAdd(rules: KindRules | null | undefined): Kind[] {
  const may = kindsFor(rules, "add");
  if (!rules || !may) return ["broadcast"];
  const open = (k: string) =>
    may.now.includes(k) || may.after.some((a) => a.kind === k && a.act === "listen");
  return Object.keys(rules).filter(open).map(kindOf);
}

/** Test the sound: listening for 10 seconds, then what it found, or the server's refusal. */
export function useInputTest() {
  const [test, setTest] = useState<Test>({ at: "none" });
  const runTest = async (input: Listed | null, language?: string): Promise<Tested | null> => {
    if (!input) return null;
    setTest({ at: "running" });
    try {
      const answer: Tested = await v1(
        "POST",
        "/api/v1/inputs/{id}/test",
        testRequest(input.id, language),
      );
      setTest({ at: "done", answer });
      return answer;
    } catch (e) {
      const bad = e instanceof ApiError && e.code === "bad_language";
      setTest({ at: "refused", text: said(e), ...(bad ? { field: "language" as const } : {}) });
      return null;
    }
  };
  return { test, setTest, runTest };
}

/** The kind of radio a radio of your own hears (`start` at first), and the kind's own tick while
 * listening to it isn't confirmed: its sentence, as the server says it, and its warning;
 * `untick`, while it isn't given; `confirm`, its own call once given (adding or changing a
 * station never confirms a kind). */
export function useKindChoice(on: boolean, start = "broadcast") {
  const [conf, setConf] = useState<Confirmations | null>(null);
  const [kind, setKind] = useState<Kind>(kindOf(start));
  const [ok, setOk] = useState(false);
  useEffect(() => {
    if (!on) return;
    v1("GET", "/api/v1/radio/confirmations")
      .then((c) => setConf(c as unknown as Confirmations)) // allowed: the view confirmWords reads
      .catch(() => {});
  }, [on]);
  const names = conf?.kind_names ?? S.kindNames;
  const asks = asksFirst(conf, kind) ? (askFor(conf, kind, "listen")?.says ?? null) : null;
  return {
    kind,
    setKind: (k: string) => {
      setKind(kindOf(k));
      setOk(false);
    },
    kinds: kindsToAdd(conf?.kind_rules ?? S.kindRules).map((k): [string, string] => [
      k,
      kindLabel(names, k),
    ]),
    tick: asks ? { says: asks, warning: kindWarning(names, kind), ok, setOk } : null,
    untick: !!asks && !ok,
    confirm: async () => {
      if (asks && ok) await confirmKind(kind, "listen");
    },
  };
}
export type KindChoice = Pick<
  ReturnType<typeof useKindChoice>,
  "kind" | "setKind" | "kinds" | "tick"
>;

/** The form's own radio, while Keep adds one; null for every other way in. */
export type OwnRadio = NonNullable<ReturnType<typeof useOwnRadio>>;

export function useOwnRadio(on: boolean, language: string) {
  const [list, setList] = useState<Listed[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pickedId, setPicked] = useState<string | null>(null);
  const [saysCable, setSaysCable] = useState(false);
  const k = useKindChoice(on);
  const { test, setTest, runTest } = useInputTest();
  // added as a microphone though it may be a cable: the admin's step after it
  const [made, setMade] = useState<KeptStation | null>(null);
  const look = async () => {
    setError(null);
    const got = await askInputs();
    if ("inputs" in got) setList(got.inputs);
    else setError(`Couldn't list the sound inputs: ${got.why}`);
  };
  useEffect(() => {
    if (on) void look();
  }, [on]);
  if (!on) return null;
  const picked = list?.find((i) => i.id === pickedId) ?? null;
  return {
    list,
    error,
    look,
    picked,
    pick: (id: string) => {
      setPicked(id);
      setSaysCable(false);
      setTest({ at: "none" });
    },
    saysCable,
    setSaysCable,
    via: picked ? addedVia(picked, saysCable) : null,
    kind: k.kind,
    setKind: k.setKind,
    kinds: k.kinds,
    tick: k.tick,
    untick: k.untick,
    test,
    runTest: () => runTest(picked, language),
    /** What adds it, beside the form's own fields; the kind's tick, given, is confirmed first by
     * its own call (adding a station never confirms a kind). */
    body: async () => {
      await k.confirm();
      const input = picked && {
        device: picked.name,
        key: picked.key,
        via: addedVia(picked, saysCable),
      };
      return { ...(input ? { input } : {}), privacy: k.kind };
    },
    /** Added: its test is remembered for its row; true where the admin's step follows. */
    added: (st: KeptStation): boolean => {
      if (test.at === "done") TESTED.set(st.id, test.answer);
      if (picked?.cable !== "admin") return false;
      setMade(st);
      void refreshPage(); // the dialog stays for the admin's step
      return true;
    },
    made,
  };
}

/** The inputs, how the chosen one comes in, and the kind of radio with its tick. */
export function OwnRadioPart({
  own,
  missing,
  told,
}: {
  own: OwnRadio;
  missing: readonly Need[];
  told: boolean;
}) {
  const tickNeed = needAt(missing, "keep-tick");
  return (
    <div className="own">
      <InputList own={own} need={needAt(missing, "keep-input")} told={told} />
      {own.picked && <ViaNote own={own} i={own.picked} />}
      <KindField k={own} id="own-kind" need={tickNeed} told={told} />
    </div>
  );
}

/** Kind of radio, with the scanner's hint, and the kind's own tick under it, never ticked for
 * them. */
export function KindField({
  k,
  id,
  need,
  told,
}: {
  k: KindChoice;
  id: string;
  need?: Need;
  told: boolean;
}) {
  return (
    <>
      <Field id={id} label="Kind of radio" hint={SCANNER_HINT}>
        <Select
          id={id}
          value={k.kind}
          onChange={(e) => k.setKind(e.target.value)}
          options={k.kinds}
        />
      </Field>
      {k.tick && (
        <div className={cx("keep-tick", need && "is-needed")} data-need={need?.id}>
          <ListenTick
            id="keep-tick"
            says={k.tick.says}
            warning={k.tick.warning}
            checked={k.tick.ok}
            onChange={k.tick.setOk}
          />
          {need && <NeedLine need={need} told={told} />}
        </div>
      )}
    </>
  );
}

function InputList({ own, need, told }: { own: OwnRadio; need?: Need; told: boolean }) {
  const list = own.list;
  return (
    <fieldset className={cx("own-ins", need && "is-needed")} data-need={need?.id}>
      <legend className="field-label">
        Sound comes in through
        {need && <span className="field-need">Needed</span>}
      </legend>
      {list === null ? (
        <p className="m-hint" role="status">
          {own.error ?? "Looking for sound inputs…"}
        </p>
      ) : !list.length ? (
        <div className="own-none">
          <p className="m-line">No sound input is here. Plug one in, then look again.</p>
          <ActButton size="sm" variant="ghost" icon="refresh" run={own.look}>
            Look again
          </ActButton>
        </div>
      ) : (
        list.map((i) => (
          <label key={i.id} className={cx("own-in", own.picked?.id === i.id && "is-on")}>
            <input
              type="radio"
              name="own-in"
              checked={own.picked?.id === i.id}
              disabled={!!i.station}
              onChange={() => own.pick(i.id)}
            />
            <span className="own-in-name">{i.name}</span>
            <span className="own-in-via">
              {i.station ? `heard by ${S.byId[i.station]?.name ?? i.station}` : viaGuess(i)}
            </span>
          </label>
        ))
      )}
      {need && <NeedLine need={need} told={told} />}
    </fieldset>
  );
}

/** How the chosen input comes in: a cable says how one is plugged; one the person may say is a
 * cable offers that, unticked; a microphone says it hears the room. */
function ViaNote({ own, i }: { own: OwnRadio; i: Listed }) {
  return (
    <div className="own-via">
      {i.cable === "yours" && (
        <Check checked={own.saysCable} onChange={own.setSaysCable}>
          This is a cable from a radio
        </Check>
      )}
      {i.cable === "admin" && <p className="m-hint">{SOUNDS_LIKE_MIC}</p>}
      {own.via === "cable" ? (
        <p className="m-hint">{CABLE_HOW}</p>
      ) : (
        <p className="m-hint own-room">
          {HERE.says?.room} {ROOM_KEPT}
        </p>
      )}
    </div>
  );
}

/** What the test found: the level in a word, on the station list's scale, the server's sentence,
 * what to do, and the words it heard where the server says them. */
export function TestResult({ own }: { own: Pick<OwnRadio, "test" | "via"> }) {
  const t = own.test;
  if (t.at === "running")
    return (
      <p className="m-line own-testing" role="status">
        {TESTING}
      </p>
    );
  if (t.at === "refused")
    return (
      <div className="own-refused" role="alert">
        <p className="m-line">{t.text}</p>
        {t.field === "language" && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => document.getElementById("keep-lang")?.focus()}
          >
            Change the language
          </Button>
        )}
      </div>
    );
  if (t.at !== "done") return null;
  const a = t.answer;
  const fix = levelFix(a.level, own.via ?? a.via);
  return (
    <div className={cx("own-test", `is-${a.level}`)} role="status">
      <p className="own-level">
        <b>{LEVEL_TITLE[a.level]}</b> <span>{a.says}</span>{" "}
        <span className="num own-secs">{a.heard_s} s</span>
      </p>
      <Scale db={a.level_db} />
      {fix && <p className="m-hint">{fix}</p>}
      <HeardWords heard={a.heard} />
    </div>
  );
}

/** A level on the station list's own scale. */
export function Scale({ db }: { db: number | null | undefined }) {
  const lv = { "--lv": onScale(db).toFixed(3) } as React.CSSProperties; // allowed: a custom property
  return (
    <span className="own-scale" style={lv} aria-hidden="true">
      <span className="own-scale-lit" />
    </span>
  );
}

/** The words the test heard, grey as untranslated text is; else the server's sentence on why
 * there are none; nothing from a server that says the level only. */
function HeardWords({ heard }: { heard?: Tested["heard"] }) {
  if (heard?.state === "words" && heard.words)
    return (
      <>
        <p className="own-words" lang={heard.language ?? undefined} dir="auto">
          {heard.words}
        </p>
        <p className="m-hint">{HEARD_CAPTION}</p>
      </>
    );
  return heard?.says ? <p className="m-hint">{heard.says}</p> : null;
}

/** Test the sound, beside Add: never in Add's way, and "Not tested yet" while it isn't. With no
 * input chosen it points at the list (`onNeed`). */
export function TestButton({ own, onNeed }: { own: OwnRadio; onNeed: () => void }) {
  return (
    <>
      <ActButton
        variant="secondary"
        icon="pulse"
        run={async () => (own.picked ? own.runTest() : onNeed())}
      >
        {own.test.at === "done" ? "Test again" : "Test the sound"}
      </ActButton>
      {own.test.at === "none" && <p className="m-hint own-untested">{NOT_TESTED}</p>}
    </>
  );
}

/** After an input that sounds like a microphone is added as one (`st`): the admin's own call to
 * count it as a cable, its box unticked, with what that means; on this Mac only. */
export function CountAsCable({
  st,
  done,
}: {
  own?: OwnRadio;
  st: Pick<KeptStation, "id" | "name">;
  /** In the station's settings: what follows it there, instead of closing the dialog. */
  done?: () => Promise<void>;
}) {
  useTopics("inputs");
  const [ok, setOk] = useState(false);
  const [trouble, setTrouble] = useState<string | null>(null);
  const told = useTold();
  const count = async () => {
    if (!ok) return told.tell("own-cable");
    try {
      await v1("POST", "/api/v1/stations/{id}/microphone", {
        params: { id: st.id },
        body: { leaves: true, cable: true },
      });
    } catch (e) {
      return setTrouble(said(e));
    }
    toast(`${st.name} counts as a cable.`);
    if (done) return done();
    closeKeep();
    await refreshPage();
  };
  return (
    <div className={cx("own-step", !done && "keep-body")}>
      {!done && <p className="m-line" role="status">{`${st.name} added, as a microphone.`}</p>}
      {HERE.here ? (
        <>
          <NeedTick
            id="own-cable"
            checked={ok}
            onChange={setOk}
            told={told}
            say="Tick this to count it as a cable."
          >
            It is a cable from a radio: count it as one
          </NeedTick>
          <p className="m-hint">{HERE.says?.cable}</p>
          {trouble && (
            <p className="m-line" role="alert">
              {trouble}
            </p>
          )}
        </>
      ) : (
        <p className="m-hint">
          Only an admin, on the Mac Wavescribe runs on, can count it as a cable.
        </p>
      )}
      <div className="m-actions keep-actions">
        {HERE.here && (
          <ActButton variant="primary" run={count}>
            Count it as a cable
          </ActButton>
        )}
        {!done && (
          <Button variant="ghost" onClick={closeKeep}>
            Keep it a microphone
          </Button>
        )}
      </div>
    </div>
  );
}
