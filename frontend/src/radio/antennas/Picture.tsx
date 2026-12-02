// An antenna's picture, drawn to scale beside a person or a hand: the files in this folder,
// inlined so the page colours each part (the antenna in the pointer's colour, the figure and its
// setting in muted ink). Rabbit ears and the telescopic rod are redrawn at the length chosen, by
// the rule the files were drawn by (anchors.json).
import anchors from "./anchors.json";

const FILES = import.meta.glob("./*.svg", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;
const file = (name: string): string | undefined => FILES[`./${name}.svg`];

interface Anchor {
  viewBox: number;
  cm: number;
  units_per_cm: number;
  foot: [number, number];
  directions: Record<string, [number, number]>;
  section_cm: number;
  section_widths_from_tip: number[];
  tip_radius: number;
}
const ANCHORS = anchors as unknown as Record<string, Record<string, Anchor>>;

/** The telescopic sections the files draw, taken out so the page draws its own length. */
const SECTIONS = /<(?:path|circle)\b[^>]*\bid="(?:rod|arm-left|arm-right)-(?:\d+|tip)"[^>]*\/>/g;
const f1 = (n: number) => +n.toFixed(2);

/** The sections of each telescopic arm at `cm`: thick ones at the foot appear as it grows. */
function sections(a: Anchor, cm: number): string {
  let out = "";
  const n = Math.ceil(cm / a.section_cm);
  for (const [dx, dy] of Object.values(a.directions)) {
    const [fx, fy] = a.foot;
    const at = (c: number) =>
      `${f1(fx + dx * c * a.units_per_cm)} ${f1(fy + dy * c * a.units_per_cm)}`;
    for (let i = n; i >= 1; i--) {
      const w = a.section_widths_from_tip[Math.min(i, a.section_widths_from_tip.length) - 1];
      out += `<path stroke-width="${w}" d="M${at(Math.max(0, cm - i * a.section_cm))} L${at(cm - (i - 1) * a.section_cm)}"/>`;
    }
    const tip = at(cm).split(" ");
    out += `<circle cx="${tip[0]}" cy="${tip[1]}" r="${a.tip_radius}" fill="currentColor" stroke="none"/>`;
  }
  return out;
}

/** The card's words on a telescopic picture: its length at the tip, and on the rod where FM,
 * 2 m and 433 MHz would want it. */
function words(key: string, a: Anchor, cm: number): string {
  const [fx, fy] = a.foot;
  const dirs = Object.values(a.directions);
  if (key === "dipole") {
    const dy = dirs[1][1];
    const y = f1(fy + dy * cm * a.units_per_cm - 8);
    return `<text class="ap-len" x="${f1(fx)}" y="${y}" text-anchor="middle">${cm} cm each</text>`;
  }
  const [dx, dy] = dirs[0];
  const at = (c: number) => [f1(fx + dx * c * a.units_per_cm), f1(fy + dy * c * a.units_per_cm)];
  const [tx, ty] = at(cm);
  let out = `<text class="ap-len" x="${f1(tx + 7)}" y="${f1(ty + 4)}">${cm} cm</text>`;
  for (const [label, c] of [
    ["FM", 75],
    ["2 m", 52],
    ["433", 17],
  ] as const) {
    const [x, y] = at(c);
    out += `<circle class="ap-mark" cx="${f1(x - 6)}" cy="${y}" r="1.2" fill="currentColor" stroke="none"/><text class="ap-mark" x="${f1(x - 10)}" y="${f1(y + 3)}" text-anchor="end">${label}</text>`;
  }
  return out;
}

/** The picture's markup: no title (the page names it beside the picture), no ids (a page shows
 * many), and the length drawn when the kind has one. */
export function pictureMarkup(
  key: string,
  small: boolean,
  cm?: number | null,
  labelled = false,
): string | null {
  const name = small ? `${key}-small` : key;
  let svg = file(name);
  if (!svg) return null;
  svg = svg.replace(/<title>[^<]*<\/title>/, "");
  const a = ANCHORS[key]?.[`${name}.svg`];
  if (a && cm != null) {
    const drawn = Math.min(Math.max(cm, 1), 200);
    svg = svg.replace(SECTIONS, "");
    const end = svg.lastIndexOf("</g>");
    svg =
      svg.slice(0, end) +
      sections(a, drawn) +
      "</g>" +
      (labelled && !small ? `<g class="words">${words(key, a, drawn)}</g>` : "") +
      svg.slice(end + 4);
  }
  return svg.replace(/\sid="[^"]*"/g, "");
}

/** The picture at its fixed size, 96 px on a tile and 240 px on a card, so nothing moves while
 * a length changes. A kind without a file shows an empty frame of the same size. */
export function AntennaPicture({
  picture,
  small = false,
  cm,
  labelled = false,
  className,
}: {
  picture: string;
  small?: boolean;
  cm?: number | null;
  labelled?: boolean;
  className?: string;
}) {
  const svg = pictureMarkup(picture, small, cm, labelled);
  return (
    <span
      className={`ap ${small ? "ap-small" : "ap-card"}${className ? ` ${className}` : ""}`}
      aria-hidden="true"
      dangerouslySetInnerHTML={svg ? { __html: svg } : undefined}
    />
  );
}
