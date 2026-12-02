// Where the guides' links and images lead in the page: a shipped guide opens in Help, a doc that
// isn't shipped reads as plain text, the internet opens in a new tab and says it needs the
// internet. Pure: no imports, so the tests read it as it is.

/** A guide as the server's index gives it (GET /api/guides). */
export type GuideSection = { anchor: string; title: string; level: number };
export type GuideInfo = {
  id: string;
  file: string;
  title: string;
  audience?: string;
  sections: GuideSection[];
};

/** The guides' own API: the index, a guide, and the images a guide shows. */
export const GUIDES_API = "/api/guides";

/** Help: the guides (#/help), a guide (#/help/<guide>), a guide at a section
 * (#/help/<guide>/<section>, the section by its GitHub anchor). */
export function helpHash(guide?: string, section?: string): string {
  if (!guide) return "#/help";
  return `#/help/${encodeURIComponent(guide)}${section ? `/${encodeURIComponent(section)}` : ""}`;
}

/** A shipped guide's id from its file name, as the server names it: GETTING_STARTED.md is
 * getting-started. */
export const guideId = (file: string) =>
  file.replace(/\.md$/i, "").toLowerCase().replace(/_/g, "-");

/** The address in the page of a shipped guide named by file, with its section if given
 * ("HARDWARE.md#what-to-buy"): the page's own links to the guides. */
export function docHash(name: string): string {
  const at = name.indexOf("#");
  const file = at < 0 ? name : name.slice(0, at);
  return helpHash(guideId(file), at < 0 ? undefined : name.slice(at + 1) || undefined);
}

/** Whether a guide is for someone starting out ("starting"), not for developers ("developers");
 * one the index doesn't mark is. */
export const forStarting = (g: GuideInfo) => g.audience !== "developers";

/** A guide's short name for the list: its title up to a colon ("Hardware: what to buy…"). */
export const shortTitle = (g: GuideInfo) => (g.title || g.id).split(":")[0].trim();

export type Target =
  | { kind: "page"; hash: string } // in Help, in this tab
  | { kind: "web"; url: string } // on the internet: a new tab, marked as needing it
  | { kind: "machine"; url: string } // this machine's own address (localhost): a new tab
  | { kind: "none" }; // a doc that isn't shipped, or an address the page can't open: plain text

const LOCAL_HOSTS = /^(?:localhost|127(?:\.\d{1,3}){3}|\[::1\]|[^/:]+\.local)(?::\d+)?$/i;

/** Where a link written in guide `here` leads. */
export function linkTarget(href: string, here: string, guides: GuideInfo[]): Target {
  href = href.trim();
  if (href.startsWith("#"))
    return href.length > 1
      ? { kind: "page", hash: helpHash(here, decode(href.slice(1))) }
      : { kind: "page", hash: helpHash(here) };
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href)?.[1].toLowerCase();
  if (scheme === "http" || scheme === "https") {
    const host = /^https?:\/\/([^/?#]*)/i.exec(href)?.[1] ?? "";
    return LOCAL_HOSTS.test(host) ? { kind: "machine", url: href } : { kind: "web", url: href };
  }
  if (scheme === "mailto") return { kind: "web", url: href };
  if (scheme || href.startsWith("//") || href.startsWith("/")) return { kind: "none" };
  const at = href.search(/[?#]/);
  const path = at < 0 ? href : href.slice(0, at);
  const anchor = href.includes("#") ? decode(href.slice(href.indexOf("#") + 1)) : "";
  const file = inDocs(path);
  const g = file ? guides.find((x) => x.file === file) : undefined;
  if (!g) return { kind: "none" };
  return { kind: "page", hash: helpHash(g.id, anchor || undefined) };
}

/** Where an image a guide shows comes from: the guide's own files on this machine, never the
 * internet (null: show its words instead). */
export function imageSrc(src: string, here: string): string | null {
  src = src.trim();
  if (!src || /^[a-z][a-z0-9+.-]*:/i.test(src) || src.startsWith("//")) return null;
  if (src.startsWith("/")) return null;
  const path = src.split(/[?#]/)[0];
  const parts: string[] = [];
  for (const p of path.split("/")) {
    if (p === "" || p === ".") continue;
    if (p === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(p);
  }
  return parts.length
    ? `${GUIDES_API}/${encodeURIComponent(here)}/${parts.map(encodeURIComponent).join("/")}`
    : null;
}

/** A relative path from a guide (all of them sit in docs/) as a file name in docs/, or null when
 * it leads out of docs/ or into a folder in it. */
function inDocs(path: string): string | null {
  const parts = ["docs"];
  for (const p of path.split("/")) {
    if (p === "" || p === ".") continue;
    if (p === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(p);
  }
  return parts.length === 2 && parts[0] === "docs" ? decode(parts[1]) : null;
}

function decode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** The headings' anchors, made the server's: each level-2 or -3 heading takes the anchor of the
 * next section in the index with the same title, so the contents and the text always agree; any
 * other heading keeps its own. Returns the heading texts' anchors in order. */
export function alignAnchors(
  heads: { level: number; text: string; id: string }[],
  sections: GuideSection[],
): string[] {
  const norm = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();
  let k = 0;
  return heads.map((h) => {
    if (h.level !== 2 && h.level !== 3) return h.id;
    for (let j = k; j < sections.length; j++) {
      if (norm(sections[j].title) === norm(h.text)) {
        k = j + 1;
        return sections[j].anchor;
      }
    }
    return h.id;
  });
}
