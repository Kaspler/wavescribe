// The step what you hear moves by: the band's own (its channels, or its raster) until the person
// picks another in the listening bar, then that one for that band and kind of signal for as long
// as the page is open. One place for it, so the bar's buttons, its keys and ← → on a frequency
// selected all move by the same step.
import { emit } from "../lib/store";
import { type Band } from "../manage/bands";
import { type Step } from "../manage/tuning";
import { arrowStep, firstStep, stepOptions } from "./tune";

const chosen = new Map<string, Step>();
const key = (band: Pick<Band, "id"> | null | undefined, mode: string) =>
  `${band?.id ?? "-"}|${mode}`;

/** The topic told when a step is picked (lib/store.ts). */
export const STEP_TOPIC = "step";

/** The step now for a band and kind of signal: the one picked, else the band's own. */
export function stepNow(
  band: (Parameters<typeof firstStep>[0] & Pick<Band, "id">) | null | undefined,
  mode: string,
): Step {
  return chosen.get(key(band, mode)) ?? firstStep(band, mode);
}

/** The person picks a step for this band and kind of signal. */
export function chooseStep(band: Pick<Band, "id"> | null | undefined, mode: string, s: Step) {
  chosen.set(key(band, mode), s);
  emit(STEP_TOPIC);
}

/** The steps offered there, the band's own first where it lists its channels. */
export const stepsThere = stepOptions;

/** Where `n` steps from `mhz` go by the step now (ten with Shift is n = ±10), or null at an end. */
export const stepped = (
  mhz: number,
  n: number,
  band: (Parameters<typeof firstStep>[0] & Pick<Band, "id">) | null | undefined,
  mode: string,
): number | null => arrowStep(mhz, n, stepNow(band, mode), band, mode);

/** For tests: forget what was picked. */
export const forgetSteps = () => chosen.clear();
