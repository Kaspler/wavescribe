// Finding one option of a long list by typing (components/ui.tsx ListPick). Pure: the tests read it.

/** One option of a long list: its value, the name shown, other names it is found by (another
 * language's name, a code), and a quiet hint beside it. */
export type PickOption = { value: string; label: string; also?: string[]; hint?: string };

export const folded = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();

/** The options a typed text finds: from the start of any word of a name, case and accents aside.
 * A name typed whole comes first (a code), then names that start with it, then the rest, each in
 * the list's own order. */
export function findPicks(text: string, options: PickOption[]): PickOption[] {
  const q = folded(text);
  if (!q) return options;
  const rank = (o: PickOption): number => {
    const names = [o.label, ...(o.also ?? [])].map(folded);
    if (names.some((n) => n === q)) return 0;
    if (names[0].startsWith(q)) return 1;
    return names.some((n) => ` ${n}`.includes(` ${q}`)) ? 2 : 3;
  };
  return options
    .map((o, i) => [rank(o), i, o] as const)
    .filter(([r]) => r < 3)
    .sort((a, b) => a[0] - b[0] || a[1] - b[1])
    .map(([, , o]) => o);
}
