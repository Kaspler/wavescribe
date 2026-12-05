// Adding a band watch from Radio (WatchPanel.tsx): through /api/v1, the person's tick confirming
// the kind the server asks for by its own call.
import { confirmingOnce } from "../lib/confirmations";
import { v1 } from "../lib/http";

/** A band watch added and started on receiver `dev` (`spec`: a band's id, or [lo_mhz, hi_mhz]);
 * `retune` says yes to moving it. Where the server asks first for its kind of radio, the kind the
 * person ticked (`ticked`) is confirmed by its own call (lib/confirmations confirmingOnce). */
export const addWatch = (
  name: string,
  { dev, spec }: { dev: string; spec: string | [number, number] },
  retune: boolean,
  ticked: string | null,
) =>
  confirmingOnce(ticked, () =>
    v1("POST", "/api/v1/stations", {
      body: { name, device: dev, watch: spec, language: "auto", start: true, retune },
    }),
  );

/** Which tick confirms a watch's kind of radio, and whether it is given. `ackFor`: the kind
 * asked, the band's own (`bandKind`) or another the server named; the band's own is ticked
 * outside the panel where the band view asks it (`acked`), any other in the panel (`ack`).
 * `kind`: the kind the person's tick confirms when the server asks first, null where it isn't
 * given. */
export function watchTick(
  ackFor: string | null,
  bandKind: string,
  acked: boolean | undefined,
  ack: boolean,
) {
  const outside = acked !== undefined && ackFor === bandKind,
    ticked = outside ? acked : ack;
  return { outside, ticked, kind: ackFor && ticked ? ackFor : null };
}
