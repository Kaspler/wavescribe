// Read's first screen, "What do you want to hear?": what the page opens on, on the Wavescribe
// machine, while there is no station at all (a new home has none). Two doors, the most common
// first: Internet (stations from around the world, a link of one's own inside it) and Radio (the
// radio around you, which says what a receiver needs while there is none). The words are in
// strings.ts. Plain values, so they can be tested without a page.
import type { IconName } from "../components/Icon";

export interface Choice {
  id: "internet" | "radio";
  icon: IconName;
  href: string;
}

export const CHOICES: readonly Choice[] = [
  { id: "internet", icon: "globe", href: "#/internet" },
  { id: "radio", icon: "antenna", href: "#/radio" },
];

/** Whether Read shows the first screen: once the page has loaded its stations, while there are
 * none, and only on the Wavescribe machine, the one place a station can be added. Another device
 * says that no station is running. */
export function firstScreen(s: {
  loaded: boolean;
  manage: boolean;
  stations: readonly unknown[];
}): boolean {
  return s.loaded && s.manage && s.stations.length === 0;
}

/** How many USB receivers are plugged in and not in use, looked for once while none is set up:
 * with one set up it asks nothing (the listing never runs beside a working receiver). 0 when it
 * can't tell (the route fails, or this device can't reach it), so the screen says what it said.
 * `radio` reads the radio view (GET /api/v1/radio, which gives `usb_seen` while none is set up). */
export async function pluggedIn(
  setUp: readonly string[],
  radio: () => Promise<{ usb_seen?: unknown }>,
): Promise<number> {
  if (setUp.length) return 0;
  try {
    const n = (await radio()).usb_seen;
    return typeof n === "number" && n > 0 ? Math.floor(n) : 0;
  } catch {
    return 0;
  }
}
