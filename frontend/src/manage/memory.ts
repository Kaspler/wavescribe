// Health's line on Wavescribe's own memory, from the status's `memory`: what it uses now, the
// most it used since it started, and what the models keep cached to use again. A plain function,
// so it can be tested without a page.

/** Wavescribe's footprint, in MB of 1024 × 1024 bytes as the server counts memory: 43 MB, 734 MB,
 * 1.2 GB, joined by a no-break space so a line never ends between them. */
export const footprintText = (v: number | null | undefined) =>
  v == null
    ? "–"
    : v >= 1000
      ? `${(v / 1024).toFixed(1)}\u00a0GB`
      : v >= 10
        ? `${Math.round(v)}\u00a0MB`
        : `${v.toFixed(1)}\u00a0MB`;

const gb = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null);

/** 0.8 GB, 6.7 GB, 1 GB, 11.2 GB: one decimal, as the server rounds it (so 10.4 in use reads as
 * more than a 10 GB budget), none when it is .0, joined by a no-break space so a line never ends
 * between them. */
const size = (v: number) => `${v.toFixed(1).replace(/\.0$/, "")} GB`;

/** "Memory: peak 11 GB since start; models' cache 0.8 GB." What is in use now is Health's Memory
 * row, so the line adds only what the row doesn't say, each part only when the server knows it
 * (no cache before a model on the graphics processor loads). Above this Mac's budget for
 * Wavescribe (the server's `over_budget`), it starts with what is in use and that budget; it
 * isn't an alert. Null when the server doesn't send `memory` (an older one) or knows none of it. */
export function memoryLine(memory: unknown): string | null {
  if (!memory || typeof memory !== "object") return null;
  const m = memory as Record<string, unknown>;
  const now = gb(m.footprint_gb),
    peak = gb(m.peak_footprint_gb),
    cache = gb(m.mlx_cache_gb),
    budget = gb(m.budget_gb);
  const over = now != null && budget != null && m.over_budget === true;
  const use = [
    over && `${size(now)} in use, more than this Mac's ${size(budget)} budget for Wavescribe`,
    peak != null && `peak ${size(peak)} since start`,
  ].filter(Boolean);
  const parts = [use.join(", "), cache != null && `models' cache ${size(cache)}`].filter(Boolean);
  return parts.length ? `Memory: ${parts.join("; ")}.` : null;
}
