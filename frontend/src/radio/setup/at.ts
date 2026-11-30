// Opening My setup at one receiver, from elsewhere (Radio's lane for a receiver that isn't plugged
// in): the receiver is noted here, My setup takes it once on opening, shows it and puts the focus
// on it. No address of its own: #/radio/setup stays the one way in.
import { useEffect } from "react";

let wanted: string | null = null;

/** Opens My setup at receiver `id`. */
export function showReceiver(id: string) {
  wanted = id;
  location.hash = "#/radio/setup";
}

/** The receiver My setup was asked to show, once; null after. */
export function takeReceiver(): string | null {
  const w = wanted;
  wanted = null;
  return w;
}

/** Hands `show` the receiver My setup was asked to show, once My setup is on screen with its
 * receivers (`ready`). Taken in an effect, never while rendering: React can render My setup and
 * throw that render away (it does on the first visit in a session, while My setup's code arrives),
 * and a receiver taken in that render would be lost. */
export function useShownReceiver(ready: boolean, show: (id: string) => void) {
  useEffect(() => {
    if (!ready) return;
    const id = takeReceiver();
    if (id) show(id);
  }, [ready]);
}
