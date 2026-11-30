// One pending ask for a station's card (shell/cardAsk.ts): taken once, by its own station, and
// lapsing if nobody takes it in time. Plain, so it can be tested without a page.
export function makeAsks(lapsesMs: number) {
  let asked: { id: string; edit: boolean; at: number } | null = null;
  return {
    ask(id: string, edit: boolean, now = Date.now()) {
      asked = { id, edit, at: now };
    },
    /** The ask for this station, taken once: whether its editor opens; null when none is. */
    take(id: string, now = Date.now()): { edit: boolean } | null {
      if (!asked || asked.id !== id) return null;
      const { edit, at } = asked;
      asked = null;
      return now - at > lapsesMs ? null : { edit };
    },
  };
}
