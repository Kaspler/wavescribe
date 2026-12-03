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
 * (no cache before a model on the graphics processor loads). Above what Wavescribe may use of
 * this machine's memory (the server's `over_budget`; with a graphics card, the computer's share),
 * it starts with what is in use and that budget; it isn't an alert. Null when the server doesn't send `memory` (an older one) or knows none of it. */
export function memoryLine(memory: unknown): string | null {
  if (!memory || typeof memory !== "object") return null;
  const m = memory as Record<string, unknown>;
  const now = gb(m.footprint_gb),
    peak = gb(m.peak_footprint_gb),
    cache = gb(m.mlx_cache_gb),
    budget = gb(m.budget_gb);
  const over = now != null && budget != null && m.over_budget === true;
  const use = [
    over &&
      `${size(now)} in use, more than the ${size(budget)} Wavescribe may use of this machine's memory`,
    peak != null && `peak ${size(peak)} since start`,
  ].filter(Boolean);
  const parts = [use.join(", "), cache != null && `models' cache ${size(cache)}`].filter(Boolean);
  return parts.length ? `Memory: ${parts.join("; ")}.` : null;
}

/** The models' `machine`, as much as Settings → Languages says of it. With a graphics card,
 * `gpu_memory_gb` is the card's own memory, and `budget_gb` adds up what models may use of it
 * (`gpu_budget_gb`) and of the computer's (`cpu_budget_gb`; catalog/models.py, budget_for). */
export type MachineMemory = {
  memory_gb: number;
  budget_gb: number;
  gpu_memory_gb?: number | null;
  gpu_budget_gb?: number;
  cpu_budget_gb?: number;
  /** The macOS version, null on another system. */
  macos?: string | null;
  /** What the machine is called in a sentence: "Mac", or "computer" on another system. */
  called?: string;
};

const hasCard = (mc: MachineMemory) => mc.gpu_memory_gb != null;
const called = (mc: MachineMemory) => mc.called || "Mac"; // a server that doesn't say: a Mac

/** "Models can use about 10 GB of this Mac's memory." (or computer's, as the server calls the
 * machine), or with a graphics card each memory's share: "Models can use about 22 GB: 12 GB of
 * the graphics card's 12 GB and 10 GB of this computer's memory." */
export const budgetWords = (mc: MachineMemory): string =>
  hasCard(mc)
    ? `Models can use about ${mc.budget_gb} GB: ${mc.gpu_budget_gb} GB of the graphics card's ${mc.gpu_memory_gb} GB and ${mc.cpu_budget_gb} GB of this ${called(mc)}'s memory.`
    : `Models can use about ${mc.budget_gb} GB of this ${called(mc)}'s memory.`;

/** "16 GB unified memory" on a Mac, whose graphics processor computes in the computer's own
 * memory; "16 GB memory" on another system, where no graphics card of its own is known
 * (catalog/models.py, _portable_machine); with a card, "16 GB memory · 12 GB on the graphics
 * card". */
export const memoryWords = (mc: MachineMemory): string =>
  hasCard(mc)
    ? `${mc.memory_gb} GB memory · ${mc.gpu_memory_gb} GB on the graphics card`
    : mc.macos
      ? `${mc.memory_gb} GB unified memory`
      : `${mc.memory_gb} GB memory`;
