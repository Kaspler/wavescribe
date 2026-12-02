// Help's first view: what each screen is for, in a newcomer's words, each line opening the part
// of the guides that tells it: the section the router names for that screen (DESCRIBED,
// SETTINGS_DESCRIBED), the one map the screens' own guide links read too. A line whose section
// isn't in the guides this copy has opens that guide at its top; one whose guide is missing is
// left out. Pure, so the tests read it directly.
import type { GuideInfo } from "./links";

/** The router's maps, passed in (this module has no runtime imports, for the tests). */
export interface Maps {
  screens: Record<string, string>;
  settings: Record<string, string>;
}

/** `doc`: the screen's key in the router's DESCRIBED, or "settings:<page>" in SETTINGS_DESCRIBED.
 * `note`: its first-visit note (help/notes.ts) and the address that shows it; `here`: the
 * screen is on every device, not only the Wavescribe machine. */
export interface Screen {
  id: string;
  name: string;
  words: string;
  icon: string;
  doc: string;
  note: [string, string];
  here?: true;
}

export const SCREENS: Screen[] = [
  {
    id: "read",
    name: "Read",
    words: "What your stations say now, written down and translated as they speak.",
    icon: "columns",
    doc: "live",
    note: ["live", "#/"],
    here: true,
  },
  {
    id: "earlier",
    name: "Earlier",
    words: "Go back to any moment: what was said, the summaries and the alerts.",
    icon: "history",
    doc: "earlier",
    note: ["earlier", "#/earlier"],
    here: true,
  },
  {
    id: "ask",
    name: "Ask and Summary",
    words: "Questions about what was said, answered from it, or a few points from it.",
    icon: "ask",
    doc: "ask",
    note: ["ask", "#/ask"],
    here: true,
  },
  {
    id: "alerts",
    name: "Alerts",
    words: "A notification when words you choose are said. A help, never the only warning.",
    icon: "bell",
    doc: "alert",
    note: ["alerts", "#/settings/alerts"],
  },
  {
    id: "radio",
    name: "Radio",
    words: "What your USB receivers hear: stations near you and what else is on the air.",
    icon: "antenna",
    doc: "radio",
    note: ["radio", "#/radio"],
  },
  {
    id: "internet",
    name: "Internet",
    words: "Stations from around the world: hear one now, add the ones you want written down.",
    icon: "globe",
    doc: "internet",
    note: ["internet", "#/internet"],
  },
  {
    id: "languages",
    name: "Settings → Languages",
    words: "The languages you read, and the models that write down and translate.",
    icon: "languages",
    doc: "settings:languages",
    note: ["languages", "#/settings/languages"],
  },
  {
    id: "storage",
    name: "Settings → Storage and privacy",
    words: "How long text and sound are kept, and what each kind of radio may keep.",
    icon: "storage",
    doc: "settings:storage",
    note: ["storage", "#/settings/storage"],
  },
];

/** "GETTING_STARTED.md#earlier" → its guide's id and section. */
export const split = (doc: string) => {
  const at = doc.indexOf("#");
  const file = at < 0 ? doc : doc.slice(0, at);
  return {
    guide: file.replace(/\.md$/i, "").toLowerCase().replace(/_/g, "-"),
    section: at < 0 ? "" : doc.slice(at + 1),
  };
};

/** The screens whose guide this copy has, each with its guide and where it opens: its section,
 * or the guide's top where the section isn't there. */
export function screenLinks(
  guides: GuideInfo[],
  maps: Maps,
): (Screen & { guide: string; at?: string })[] {
  return SCREENS.flatMap((s) => {
    const doc = s.doc.startsWith("settings:") ? maps.settings[s.doc.slice(9)] : maps.screens[s.doc];
    if (!doc) return [];
    const { guide, section } = split(doc);
    const g = guides.find((x) => x.id === guide);
    if (!g) return [];
    return [
      {
        ...s,
        guide,
        at: section && g.sections.some((x) => x.anchor === section) ? section : undefined,
      },
    ];
  });
}
