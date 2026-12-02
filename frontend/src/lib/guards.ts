// What the server sent, read safely: a field may be missing, null or of another type (an older
// server, a damaged file), and the page then shows nothing for it instead of failing. Pure.

/** A finite number; null for anything else. */
export const num = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

/** Text with something in it, trimmed; null for anything else. */
export const text = (v: unknown): string | null =>
  typeof v === "string" && v.trim() ? v.trim() : null;

/** An object's fields; null for an array, null or anything else. */
export const obj = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

/** A list; empty for anything else. */
export const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
