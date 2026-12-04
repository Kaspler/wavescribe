// The calls that confirm a kind of radio, or take a confirmation back (/api/v1;
// src/wavescribe/radio/confirmations.py): every place that confirms makes these, and nothing else
// confirms.
import type { ConfirmRadioKind, ConfirmStation } from "./api-types";
import { v1 } from "./http";

type Kind = ConfirmRadioKind["params"]["kind"];
type Act = ConfirmRadioKind["params"]["act"];
/** A kind of radio, as a station's change of region names the one it now counts as. */
export type RegionKind = NonNullable<NonNullable<ConfirmStation["body"]>["follow_region"]>;

const at = (kind: string, act: Act) => ({ params: { kind: kind as Kind, act } });

/** Ticking: the confirmation's own call. */
export const confirmKind = (kind: string, act: Act) =>
  v1("POST", "/api/v1/radio/confirmations/{kind}/{act}", at(kind, act));

/** Taking it back: the answer says what that stopped (`stopped`, `taking_back`). */
export const takeBack = async (kind: string, act: Act) =>
  (await v1("DELETE", "/api/v1/radio/confirmations/{kind}/{act}", at(kind, act))) as unknown as {
    stopped?: Record<string, unknown> | null;
    taking_back?: unknown;
  };

/** A station a change of region kept as a stricter kind, confirmed for the kind this region counts
 * it as (`region`, as its note names it), the stricter one dropped. Where the region changed again
 * meanwhile, nothing is confirmed (region_changed). */
export const confirmStation = (id: string, region: RegionKind) =>
  v1("POST", "/api/v1/stations/{id}/confirm", { params: { id }, body: { follow_region: region } });
