// The receivers one at a time (the first run's Receivers step): what each is for, in words; the
// antenna kinds people have first; when a receiver has the same kind as the first, or shares its
// antenna through a splitter; and the one line a receiver folds to once done. Pure: no imports at
// run time, so the node tests read it directly.

export type Role = "look" | "stations" | "both";

/** The three roles the server keeps (POST /receivers/<id>/role), as a person reads them. */
export const ROLES: Record<Role, { name: string; words: string }> = {
  stations: { name: "Writes your stations", words: "Stays on your stations, day and night." },
  look: {
    name: "Looks around",
    words: "Finds stations, watches bands, catches what talks now and then.",
  },
  both: {
    name: "Writes your stations and looks around",
    words: "Stays on your stations, and looks around when you ask.",
  },
};
export const ROLE_ORDER: Role[] = ["stations", "look", "both"];

const isRole = (r: unknown): r is Role => r === "look" || r === "stations" || r === "both";

/** The role a receiver has now: the one chosen, else the server's default (never pre-set here). */
export function roleOf(
  d: { role?: unknown; role_when_default?: unknown } | null | undefined,
): Role {
  return isRole(d?.role) ? d.role : isRole(d?.role_when_default) ? d.role_when_default : "both";
}

/** What to send when a role is chosen: choosing the role the default is keeps following the
 * default (null), which changes with the receiver's stations. */
export function roleToSend(
  chosen: Role,
  d: { role_when_default?: unknown } | null | undefined,
): Role | null {
  return chosen === d?.role_when_default ? null : chosen;
}

/** Above the three roles, once Change is pressed. */
export function roleLead(count: number): string {
  return count <= 1
    ? "It's the only receiver, so it does both. Change it any time in My setup."
    : "Until you choose, a receiver with stations of its own writes them and the others do both. Change it any time in My setup.";
}

/** The kinds most people have, shown first (the white sticks as one); the rest are one step deeper. */
export const COMMON = ["dipole", "rod", "rubber", "whip", "fm", "discone", "yagi", "glass"];

type Ant = {
  id: string;
  kind: string;
  size_cm: number | null;
  place: string | null;
  receivers: string[];
};

/** The antenna fields "The same kind as A" copies: its kind, its length and where it is. */
export const sameKind = (a: Ant | null | undefined, b: Ant | null | undefined): boolean =>
  !!a &&
  !!b &&
  a.id !== b.id &&
  a.kind === b.kind &&
  (a.size_cm ?? null) === (b.size_cm ?? null) &&
  (a.place ?? null) === (b.place ?? null);

/** Whether receiver `rx` takes its signal from the first receiver's own antenna (one antenna, both receivers). */
export const sharesWith = (a: Ant | null | undefined, rx: string, first: string): boolean =>
  !!a && a.receivers.includes(rx) && a.receivers.includes(first) && rx !== first;

/** An antenna that is this receiver's alone: changing it in place changes no other receiver. */
export const ownOnly = (a: Ant | null | undefined, rx: string): boolean =>
  !!a && a.receivers.length === 1 && a.receivers[0] === rx;

/** The button at a receiver's foot: on to the next, or done with the last; none with one receiver. */
export function footWords(i: number, ids: string[], name: (id: string) => string): string | null {
  if (ids.length < 2) return null;
  return i < ids.length - 1
    ? `Done: on to Receiver ${name(ids[i + 1])}`
    : `Done with Receiver ${name(ids[i])}`;
}

/** The one line a receiver folds to once done: its antenna, what it does, and what the check found. */
export function foldLine(
  antenna: string | null,
  role: Role,
  check: { state: string; problem: boolean } | null,
): string {
  const what = ROLES[role].name.replace(/^\w/, (c) => c.toLowerCase());
  const said =
    check?.state === "done"
      ? check.problem
        ? " · the check found a problem"
        : " · checked, nothing wrong"
      : "";
  return `${antenna || "No antenna said"} · ${what}${said}`;
}
