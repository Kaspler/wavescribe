// Achievements: a few small firsts Wavescribe notes by itself (GET /radio/achievements). The page
// only shows them, in the server's order and words: reached ones with when, the others with what
// they take. No runtime imports, so the node tests can load it.

export interface Achievement {
  id: string;
  title: string;
  takes: string;
  reached_at: number | null; // epoch seconds
}

/** The server's answer as the page shows it; null for anything it can't read, so the section
 * stays away rather than showing half of it. */
export function achievementsFrom(answer: unknown): Achievement[] | null {
  const list = (answer as { achievements?: unknown } | null)?.achievements;
  if (!Array.isArray(list) || !list.length) return null;
  const out: Achievement[] = [];
  for (const a of list) {
    const { id, title, takes, reached_at } = (a || {}) as Record<string, unknown>;
    if (typeof id !== "string" || typeof title !== "string" || typeof takes !== "string")
      return null;
    const at = typeof reached_at === "number" && Number.isFinite(reached_at) ? reached_at : null;
    out.push({ id, title, takes, reached_at: at });
  }
  return out;
}
