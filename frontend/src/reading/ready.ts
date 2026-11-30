// A station's Start and Listen before the server is ready: pressable, and saying why they can't
// act yet in words, never greyed out with no reason (lib/needs.ts has the same rule for forms).
import { S } from "../lib/live";
import { toast } from "../components/ui";
import { T } from "./strings";

export const ready = (): boolean => !!S.status?.ready;

/** `run` once the server is ready; before, the reason, said. */
export const whenReady = (run: () => unknown) => () => {
  if (ready()) run();
  else toast(T.stillStarting);
};
