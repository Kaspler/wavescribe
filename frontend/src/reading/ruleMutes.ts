// The rules' mutes as an alert's card knows them, on the Wavescribe machine only (Settings answers
// nowhere else): whether the card offers "Mute this rule…" or says the rule is muted, with
// "Switch it back on". Asked when a card opens, taken from every answer that carries the rules
// (Settings → Alerts hands its own over), and asked again when a mute ends, since no event says.
import { S } from "../lib/live";
import { type MuteChoice, type Mutable, whenMuteEnds } from "../lib/mutes";
import { emit } from "../lib/store";
import { type Any, post, v1 } from "../lib/http";

export interface RuleMute extends Mutable {
  enabled?: boolean;
}

export const RM: { rules: Map<string, RuleMute>; loaded: boolean } = {
  rules: new Map(),
  loaded: false,
};

let stop = () => {};
let asking: Promise<void> | null = null;

/** Takes the rules from an answer that lists them (GET /api/v1/rules, or a change to one). */
export function takeRules(rules: unknown) {
  if (!Array.isArray(rules)) return;
  RM.rules = new Map(
    rules
      .filter((r: Any) => typeof r?.id === "string")
      .map((r: Any): [string, RuleMute] => [
        r.id,
        { id: r.id, muted: r.muted, muted_until: r.muted_until ?? null, enabled: r.enabled },
      ]),
  );
  RM.loaded = true;
  stop();
  stop = whenMuteEnds([...RM.rules.values()], () => void loadMutes());
  emit("mutes");
}

/** Asks for the rules again, once at a time; nothing on another device. */
export function loadMutes(): Promise<void> {
  if (!S.manage) return Promise.resolve();
  asking ??= v1("GET", "/api/v1/rules")
    .then((v) => takeRules(v.rules))
    .catch(() => {})
    .finally(() => {
      asking = null;
    });
  return asking;
}

/** Mutes a rule (`choice`), or switches it back on (null); the answer is the rules view. On the
 * page's own route, since /api/v1 refuses null for `for` though it says null switches it on. */
export async function muteRule(id: string, choice: MuteChoice | null): Promise<Any> {
  const view = await post(`/rules/${encodeURIComponent(id)}/mute`, { for: choice });
  takeRules(view?.rules);
  return view;
}
