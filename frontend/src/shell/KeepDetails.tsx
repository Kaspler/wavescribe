// What a newcomer needn't decide in the one Keep (KeepDialog.tsx), folded away under Details: the
// use first, the enthusiast's detail after. An address: which goes first when busy; a frequency on
// the air: its kind of signal and the receiver that tunes it.
import { Field, Fold, Input, Select } from "../components/ui";
import type { Need } from "../lib/needs";
import { fmtMhz } from "../radio/words";
import type { KeepMark } from "./keepWords";

type Value = [string, (v: string) => void];

/** `changed`: a receiver chosen clears the dialog's question and refusal. */
export function KeepDetails({
  mark,
  does,
  prio: [prio, setPrio],
  mode,
  device: [device, setDevice],
  need,
  told,
  changed,
}: {
  mark?: KeepMark;
  does: string;
  prio: Value;
  mode: Value;
  device: Value;
  need?: Need;
  told: boolean;
  changed: () => void;
}) {
  const rxs = mark?.receivers || [];
  const shown = mark
    ? !mark.live && (rxs.length > 1 || mark.bandMode !== undefined)
    : does !== "listen";
  if (!shown) return null;
  return (
    <Fold id="keep-details" summary="Details" className="keep-details">
      <div className="m-form keep-form">
        {!mark && does !== "listen" && (
          <Field
            id="keep-prio"
            label="Transcribe first when busy"
            hint="1 goes first: when the Mac falls behind, lower numbers are written down and translated first."
          >
            <Input
              id="keep-prio"
              type="number"
              min={1}
              max={99}
              value={prio}
              onChange={(e) => setPrio(e.target.value)}
              className="input-short"
            />
          </Field>
        )}
        {mark && <SignalField mark={mark} mode={mode} />}
        {mark && rxs.length > 1 && (
          <Field
            id="keep-rx"
            need={need}
            told={told}
            label="Receiver"
            hint={
              rxs.find((r) => r.id === device)?.moves
                ? `Moves receiver ${device.toUpperCase()} to ${fmtMhz(mark.mhz, mode[0] || mark.mode)} MHz.`
                : "The receiver that tunes it."
            }
          >
            <Select
              id="keep-rx"
              value={device}
              onChange={(e) => {
                setDevice(e.target.value);
                changed();
              }}
              options={rxs.map((r) => [r.id, r.label])}
            />
          </Field>
        )}
      </div>
    </Fold>
  );
}

/** How the signal carries sound, "" for the band's usual. */
function SignalField({ mark, mode: [mode, setMode] }: { mark: KeepMark; mode: Value }) {
  return (
    <Field
      id="keep-mode"
      label="Kind of signal"
      hint="How the signal carries sound (demodulation). The band usually tells; change it only if the sound is garbled."
    >
      <Select
        id="keep-mode"
        value={mode}
        onChange={(e) => setMode(e.target.value)}
        options={[
          [
            "",
            mark.bandMode
              ? `Usual for the band (${mark.bandMode.toUpperCase()})`
              : "Usual for the band",
          ],
          ["wfm", "FM broadcast (wide FM)"],
          ["nfm", "Two-way radio (narrow FM): walkie-talkies, boats, amateurs"],
          ["am", "AM: aircraft, medium wave"],
        ]}
      />
    </Field>
  );
}
