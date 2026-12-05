// What each reader chose, in this browser only.
import { emit } from "./store";

export type Size = "s" | "m" | "l" | "xl";
export type Theme = "" | "light" | "dark";
/** The page's palette (styles/tokens.css, data-look); light or dark is chosen apart from it. */
export type Look = "chart" | "warm" | "carbon";
export const LOOKS: { value: Look; name: string; fall: "sea" | "warm" }[] = [
  { value: "chart", name: "Chart", fall: "sea" },
  { value: "warm", name: "Warm", fall: "warm" },
  { value: "carbon", name: "Carbon", fall: "sea" },
];
/** The waterfall's colour map; "" is the look's own. */
export type Fall = "" | "sea" | "warm";
export interface Prefs {
  lang: string | null; // null until a station is translated and one of its languages is picked
  size: Size;
  src: boolean; // show the original under translations
  theme: Theme;
  hidden: string[]; // stations not shown on this device
  alerts: boolean; // the alerts rail is open (wide screens)
  look: Look;
  fall: Fall; // the waterfall's colour map (lib/fall.ts)
  stepKeys: boolean; // a key of the listening bar's tuner has been used: its hint is no longer shown
}

const KEY = "wavescribe.prefs";
export const P: Prefs = {
  lang: null,
  size: "m",
  src: false,
  theme: "",
  hidden: [],
  alerts: true,
  look: "chart",
  fall: "",
  stepKeys: false,
};
try {
  Object.assign(P, JSON.parse(localStorage.getItem(KEY) || "null") || {});
} catch {
  /* private mode or blocked storage: defaults */
}

export function setPrefs(change: Partial<Prefs>) {
  Object.assign(P, change);
  try {
    localStorage.setItem(KEY, JSON.stringify(P));
  } catch {
    /* ignore */
  }
  applyLook();
  emit("prefs");
}

export function applyLook() {
  const root = document.documentElement;
  root.dataset.size = P.size;
  if (P.theme) root.dataset.theme = P.theme;
  else delete root.dataset.theme;
  const look = lookOf(P.look);
  if (look.value === "chart") delete root.dataset.look;
  else root.dataset.look = look.value;
  if (P.fall === "sea" || P.fall === "warm") root.dataset.fall = P.fall;
  else delete root.dataset.fall;
  // The browser's or app's title bar takes the page's body colour, also when the reader picked a
  // theme or look other than the system's and the default (the metas' own colours are the default
  // look's, following the system's theme).
  const body = getComputedStyle(root).getPropertyValue("--body").trim();
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => {
    m.dataset.own ??= m.content;
    m.content = (P.theme || look.value !== "chart") && body ? body : m.dataset.own;
  });
}

export const lookOf = (value: string) => LOOKS.find((l) => l.value === value) ?? LOOKS[0];
/** The waterfall map in use: the reader's choice, else the look's own. */
export const fallOf = () => P.fall || lookOf(P.look).fall;

// With a look of its own and the system's theme, the title bar follows the system's switch.
try {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!P.theme) applyLook();
  });
} catch {
  /* no matchMedia: nothing to follow */
}

export const visible = (id: string) => !P.hidden.includes(id);
