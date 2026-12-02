// Receivers: the pieces the pages that use a receiver share: its name, the switch between
// receivers, a dongle put to use in one step, the first receiver set up and one added by its
// serial. Each receiver's own page is in Radio → My setup (radio/setup/).
import { useState } from "react";
import { S } from "../lib/live";
import {
  ActButton,
  Button,
  Field,
  Fold,
  Input,
  LinkButton,
  Table,
  useNeeds,
} from "../components/ui";
import { type Any, docUrl, post } from "./api";
import { APP_TOOLS_GONE, NO_USB, type Usb, usbNote } from "../radio/usb";

/** A receiver as the page names it: receiver "c" is Receiver C, as on a front panel. */
export const rxName = (id: string) => (id.length === 1 ? id.toUpperCase() : id);

/** The watch receiver `r` runs, as its band id or range, from what the page is told of each
 * station; null when it runs none. A watch hears its channels, not where the receiver is tuned. */
export const watchOf = (r: { stations: { id: string; running: boolean }[] }) =>
  r.stations
    .filter((s) => s.running)
    .map((s) => S.byId[s.id]?.watch)
    .find((w) => w != null) ?? null;

/** The first free short id for a new receiver: a, b, c… */
export const nextId = (taken: string[]) =>
  "abcdefghijklmnopqrstuvwxyz".split("").find((c) => !taken.includes(c)) || `rx${taken.length + 1}`;

/** Makes a dongle a receiver as "Use it" does: centred on FM, at the gain that suits most
 * antennas. Both can be changed in its Details on My setup afterwards. */
export async function makeReceiver(serial: string, taken: string[]): Promise<string> {
  const id = nextId(taken);
  await post("/receivers", { id, serial, center_mhz: 98, gain_db: 30 });
  return id;
}

/** Where a page that needs a receiver has none: a dongle that's plugged in becomes one and starts
 * on `what` in one press, without a trip to My setup first. Radio → My setup stays the place to
 * choose among several dongles by serial, and to change a receiver's centre and gain. */
export function UseDongle({
  dongles,
  tools,
  inApp = false,
  usb = NO_USB,
  what,
  then,
  look,
}: {
  dongles: Any[];
  tools: boolean;
  inApp?: boolean;
  usb?: Usb;
  what: string;
  then: (id: string) => Promise<void>;
  look: () => Promise<unknown>;
}) {
  if (!tools || !dongles.length) {
    return (
      <>
        {tools ? (
          <PlugIn usb={usb} />
        ) : (
          <p className="m-line">{inApp ? APP_TOOLS_GONE.see : NO_TOOLS}</p>
        )}
        <div className="m-actions">
          <ActButton
            icon="refresh"
            run={async () => {
              await look();
            }}
          >
            Look again
          </ActButton>
        </div>
        <NotWorking tools inApp={inApp} />
      </>
    );
  }
  // one whose serial another has too isn't put to use: said so, with how to give each its own
  const usable = dongles.filter((d) => !d.shared);
  if (!usable.length) {
    return (
      <>
        <p className="m-line">
          {dongles.length === 1 ? (
            <>A USB receiver is plugged in. {SHARED_SERIAL}</>
          ) : (
            <>
              {dongles.length} USB receivers are plugged in, but each shares its serial with
              another: give each its own first (
              <a className="rd-link" href={docUrl(SHARED_GUIDE)}>
                hardware guide
              </a>
              ).
            </>
          )}
        </p>
        <div className="m-actions">
          <ActButton
            icon="refresh"
            run={async () => {
              await look();
            }}
          >
            Look again
          </ActButton>
        </div>
      </>
    );
  }
  const one = dongles.length === 1;
  return (
    <>
      <p className="m-line">
        {one ? "A USB receiver is" : `${dongles.length} USB receivers are`} plugged in, not in use
        yet.
      </p>
      <div className="m-actions">
        <ActButton
          variant="primary"
          icon="antenna"
          run={async () => then(await makeReceiver(usable[0].serial, []))}
        >
          {one ? "Use it" : "Use one"} and {what.replace(/^\w/, (c) => c.toLowerCase())}
        </ActButton>
        {!one && (
          <LinkButton href="#/radio/setup" variant="ghost">
            Choose by serial
          </LinkButton>
        )}
      </div>
    </>
  );
}

/** What to plug in, when no dongle is in sight. The tools behind it wait under "Not working?". */
const PLUG_IN = (
  <>
    Plug in a small USB radio receiver (sold as “RTL-SDR”) with its antenna; the{" "}
    <a className="rd-link" href={docUrl("HARDWARE.md#what-to-buy")}>
      hardware guide
    </a>{" "}
    says which to buy.
  </>
);

/** Where no dongle is listed and the tools are there: what to plug in, and what the server says
 * of USB (radio/usb.ts). macOS seeing none adds what to check if one is plugged in; the tools
 * failing, or not reaching one macOS sees, says so in place of it, the tool's own line under
 * Details. */
function PlugIn({ usb }: { usb: Usb }) {
  const note = usbNote(usb);
  if (note && note.kind !== "unseen") {
    return (
      <>
        <p className="m-line">{note.text}</p>
        <ToolSaid detail={note.detail} />
      </>
    );
  }
  return (
    <p className="m-line">
      {PLUG_IN}
      {note && ` ${note.text}`}
    </p>
  );
}

/** The radio tool's own words, where it said any, under a small Details fold that starts closed. */
export function ToolSaid({ detail }: { detail: string }) {
  return detail ? (
    <Fold id="rx-tool-said" summary="Details" className="adv">
      <p className="m-hint">
        <code>{detail}</code>
      </p>
    </Fold>
  ) : null;
}

/** Without the rtl-sdr tools no dongle can be seen, plugged in or not: that comes first. In the
 * Mac app, which carries its own, the app's words instead (APP_TOOLS_GONE): never a command. */
const NO_TOOLS = (
  <>
    Wavescribe can't see USB receivers yet: the rtl-sdr tools it uses aren't installed. Install them
    with <code>brew install librtlsdr</code>, then look again.
  </>
);

/** Why a plugged-in dongle may not show, and the tools Wavescribe needs to see one. */
export function NotWorking({ tools, inApp = false }: { tools: boolean; inApp?: boolean }) {
  return (
    <Fold id="rx-trouble" summary="Not working?" open={!tools} className="adv">
      {!tools && inApp && <p className="m-line">{APP_TOOLS_GONE.finds}</p>}
      {!tools && !inApp && (
        <p className="m-line">
          Wavescribe finds and tunes USB receivers with the rtl-sdr tools, which aren't installed.
          Install them with <code>brew install librtlsdr</code>, then look again.
        </p>
      )}
      <p className="m-hint">
        A receiver that doesn't show: try another USB port or cable, and allow it if macOS asks.{" "}
        <code>rtl_test</code> in a terminal lists the receivers the tools can see. One another
        program holds is listed but can't be used until that program lets it go.
      </p>
    </Fold>
  );
}

/** Scanning can't start without the receiver tools. The Mac app carries its own, so there one
 *  missing means reinstalling; elsewhere, installing them. */
export function ToolsMissing({ inApp }: { inApp: boolean }) {
  return inApp ? (
    <p className="m-trouble">{APP_TOOLS_GONE.scan}</p>
  ) : (
    <p className="m-trouble">
      Scanning needs the rtl-sdr tools: <code>brew install librtlsdr</code>.
    </p>
  );
}

/** Beside a dongle whose serial another on USB has too (the server's `shared`): Wavescribe opens a
 * dongle by its serial, so it can't tell those apart, and Use it waits until each has its own. */
export const SHARED_GUIDE = "HARDWARE.md#first-steps-with-the-dongles";
export const SHARED_SERIAL = (
  <>
    Shares its serial with another receiver: give each its own first (
    <a className="rd-link" href={docUrl(SHARED_GUIDE)}>
      hardware guide
    </a>
    ).
  </>
);

/** Said while a setup page looks for a first receiver every few seconds (`looking`). */
const LOOKING = "Looking for receivers: one shows here a few seconds after it's plugged in.";

/** Dongles on USB that nothing uses yet, each one click from being a receiver; or what to plug in.
 * `looking`: the page asks every few seconds (radio/setup/receivers.ts), and says so. */
export function FirstReceiver({
  dongles,
  tools,
  inApp = false,
  usb = NO_USB,
  taken,
  look,
  onAdded,
  looking = false,
}: {
  dongles: Any[];
  tools: boolean;
  inApp?: boolean;
  usb?: Usb;
  taken: string[];
  look: () => unknown;
  looking?: boolean;
  onAdded: () => Promise<void>;
}) {
  if (!tools || !dongles.length) {
    return (
      <>
        {tools ? <PlugIn usb={usb} /> : <p className="m-line">{PLUG_IN}</p>}
        {/* Where the page asks every few seconds: the wait reads as working, not stuck. */}
        {tools && looking && (
          <p className="rx-looking" role="status">
            <span className="rx-looking-dot" aria-hidden="true" />
            {LOOKING}
          </p>
        )}
        <div className="m-actions">
          <ActButton
            icon="refresh"
            run={async () => {
              await look();
            }}
          >
            Look again
          </ActButton>
        </div>
        <NotWorking tools={tools} inApp={inApp} />
      </>
    );
  }
  const usable = dongles.some((d) => !d.shared);
  return (
    <>
      <p className="m-line">
        {dongles.length === 1 ? "A USB receiver is" : `${dongles.length} USB receivers are`} plugged
        in.{usable && " Use one; what it listens to can be changed afterwards."}
      </p>
      <Table
        caption="USB receivers plugged in"
        cols={[{ label: "Receiver" }, { label: "Serial" }, { label: "", width: "1%" }]}
      >
        {dongles.map((d, i) => (
          <tr key={`${d.serial}-${i}`}>
            <td>
              {/* the server's name for it; an older server gives only its maker and product */}
              {d.name || [d.vendor || d.maker, d.product || d.model].filter(Boolean).join(" ")}
              {d.held_elsewhere?.reason && (
                <span className="rd-sub">In use: {d.held_elsewhere.reason}</span>
              )}
              {d.shared && <span className="rd-sub">{SHARED_SERIAL}</span>}
            </td>
            <td className="mono">{d.serial}</td>
            <td className="rd-act">
              {/* one whose serial another has: not offered until each has its own (said beside) */}
              {!d.shared && (
                <ActButton
                  size="sm"
                  icon="plus"
                  done="Receiver added"
                  run={async () => {
                    await makeReceiver(d.serial, taken);
                    await onAdded();
                  }}
                >
                  Use it
                </ActButton>
              )}
            </td>
          </tr>
        ))}
      </Table>
      <NotWorking tools={tools} inApp={inApp} />
    </>
  );
}

/** A receiver added by its serial, with its id, centre and gain chosen: for one the list of USB
 * receivers plugged in doesn't show. */
export function DeviceForm({
  pre,
  onDone,
  onCancel,
}: {
  pre: Any;
  onDone: () => Promise<void>;
  onCancel: () => void;
}) {
  const [id, setId] = useState(pre.id || "");
  const [serial, setSerial] = useState(pre.serial || "");
  const [center, setCenter] = useState("");
  const [gain, setGain] = useState("30");
  // What it still needs, said where it is asked (lib/needs.ts): Save is never greyed out for it.
  const missing = [
    ...(id.trim() ? [] : [{ id: "dv-id", say: "Give it a short id, such as a." }]),
    ...(serial.trim() ? [] : [{ id: "dv-serial", say: "Give its serial, as rtl_test lists it." }]),
    ...(center ? [] : [{ id: "dv-center", say: "Give the frequency it's tuned to, in MHz." }]),
  ];
  const { told, need, press } = useNeeds(missing);
  return (
    <div className="m-panel">
      <div className="m-panel-head">
        <h4>Add a receiver by serial</h4>
        <Button size="sm" variant="ghost" icon="close" aria-label="Close" onClick={onCancel} />
      </div>
      <div className="m-form m-form-4">
        <Field id="dv-id" need={need("dv-id")} told={told} label="Id" hint="Short: a, b, c…">
          <Input id="dv-id" value={id} placeholder="a" onChange={(e) => setId(e.target.value)} />
        </Field>
        <Field
          id="dv-serial"
          need={need("dv-serial")}
          told={told}
          label="Serial"
          hint="Unique per receiver (rtl_eeprom sets it)."
        >
          <Input
            id="dv-serial"
            value={serial}
            className="mono"
            onChange={(e) => setSerial(e.target.value)}
          />
        </Field>
        <Field
          id="dv-center"
          need={need("dv-center")}
          told={told}
          label="Tuned to (MHz)"
          hint="Its centre: between the stations you want, so all lie within ±1 MHz."
        >
          <Input
            id="dv-center"
            type="number"
            step={0.1}
            value={center}
            placeholder="e.g. 95.0"
            onChange={(e) => setCenter(e.target.value)}
          />
        </Field>
        <Field id="dv-gain" label="Gain (dB)" hint="Start at 30; lower it if overload shows.">
          <Input
            id="dv-gain"
            type="number"
            step={0.1}
            value={gain}
            onChange={(e) => setGain(e.target.value)}
          />
        </Field>
      </div>
      <div className="m-actions">
        <ActButton
          variant="primary"
          done={missing.length ? undefined : "Receiver added"}
          run={press(async () => {
            await post("/receivers", {
              id: id.trim(),
              serial: serial.trim(),
              center_mhz: +center,
              gain_db: +gain,
            });
            await onDone();
          })}
        >
          Save
        </ActButton>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
