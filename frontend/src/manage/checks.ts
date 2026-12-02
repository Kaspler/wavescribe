// Health's line on the checks of keyword matches ("Let the model confirm"), from the status's
// llm_rules.verify: counts since Wavescribe started. A plain function, so it can be tested
// without a page.

/** Why a check didn't happen, as rules/llm.py counts it (NOT_RUN). */
const WHY: Record<string, string> = {
  timeout: "timed out",
  failed: "failed",
  queue_full: "model busy",
  no_model: "no model loaded",
};

const n = (v: unknown) =>
  typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.round(v) : 0;

/** "Word matches the model was asked to confirm, since start: 4 confirmed, 1 rejected, 3 not
 * run (2 timed out, 1 no model loaded), 1 waiting for a retry." Null when every count is 0 and
 * no rule that is on asks for the check (`verifyOn`): nothing to say. */
export function checksLine(verify: unknown, verifyOn: boolean): string | null {
  const v = verify && typeof verify === "object" ? (verify as Record<string, unknown>) : {};
  const notRun = Object.entries(
    v.not_run && typeof v.not_run === "object" ? (v.not_run as Record<string, unknown>) : {},
  )
    .map(([why, c]) => [why, n(c)] as const)
    .filter(([, c]) => c > 0);
  const confirmed = n(v.confirmed),
    rejected = n(v.rejected),
    held = n(v.held);
  const missed = notRun.reduce((sum, [, c]) => sum + c, 0);
  if (!verifyOn && !confirmed && !rejected && !held && !missed) return null;
  const whys = notRun.map(([why, c]) => `${c} ${WHY[why] || why.replace(/_/g, " ")}`).join(", ");
  return `Word matches the model was asked to confirm, since start: ${confirmed} confirmed, ${rejected} rejected, ${missed} not run${whys ? ` (${whys})` : ""}, ${held} waiting for a retry.`;
}

/** What the rules say while no model can read for them (the rules view's llm.code, no_llm):
 * the rules described in words that are on read nothing, and the word matches of rules that
 * ask the model to confirm them are raised as not checked. Null when none of the rules that
 * are on needs the model, or one can read for them. */
export function withoutModelLine(
  rules: { kind?: string; verify?: boolean; enabled?: boolean }[],
  llm: { code?: string | null } | null | undefined,
): string | null {
  if (llm?.code !== "no_llm") return null;
  const on = rules.filter((r) => r.enabled !== false);
  const words = on.some((r) => r.kind === "llm");
  const confirmed = on.some((r) => (r.kind ?? "keyword") === "keyword" && r.verify);
  if (!words && !confirmed) return null;
  const what =
    words && confirmed
      ? "Rules described in your words don't run, and word matches the model should confirm are raised as not checked,"
      : words
        ? "Rules described in your words don't run"
        : "Word matches the model should confirm are raised as not checked";
  return `${what} without the translation model, which reads for them.`;
}
