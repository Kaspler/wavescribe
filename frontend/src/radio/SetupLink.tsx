// The way to My setup, at the right of the receivers bar (and in the list's head): a plain link
// while My setup has nothing to ask, a button while it has (a receiver not plugged in, or one with
// no antenna chosen), with why beside it for a screen reader and on hover.
import type { RadioReceiver, RadioView } from "./data";
import { SETUP_HASH, setupAsks } from "./none";
import { setupOf } from "./setup/api";
import type { Trouble } from "./trouble";
import { rxName } from "./words";

/** What My setup asks of these receivers, as the radio view and their troubles say. */
export function setupWhy(v: Pick<RadioView, "receivers" | "antenna_kinds" | "antennas">, trouble: (rx: RadioReceiver) => Trouble | null | undefined): string | null {
  const setup = setupOf({ receivers: v.receivers.map((rx) => ({ ...rx, serial: rx.serial ?? "" })), antenna_kinds: v.antenna_kinds, antennas: v.antennas });
  return setupAsks(
    v.receivers.filter((rx) => trouble(rx) === "unplugged").map((rx) => rxName(rx.id)),
    setup.receivers.filter((r) => !r.antenna).map((r) => rxName(r.id)),
  );
}

export function SetupLink({ why }: { why: string | null }) {
  if (!why) return <a className="rd-setup" href={SETUP_HASH}>My setup</a>;
  return (
    <a className="btn btn-secondary btn-sm rd-setup is-ask" href={SETUP_HASH} title={why} aria-describedby="rd-setup-why">
      My setup<span className="sr-only" id="rd-setup-why">{why}</span>
    </a>
  );
}
