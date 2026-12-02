// The margin a transcript's times are in (--ts-w in reading.css): as wide as the widest time a
// line can show here, measured as the page draws it, so an earlier day's "30 Nov, 10:00" fits
// beside other stations as today's "09:30" does, never cut at the column's left edge. The forms
// come from the machine's language, so their width is measured rather than assumed.
import { stampForms } from "../lib/time";

/** The play mark before a time whose line has sound (Column.tsx): 10 px and a 4 px gap. */
export const MARK_PX = 14;
/** Never narrower than the margin was before it was measured. */
export const MARGIN_MIN_PX = 52;

/** The margin for times whose widest is drawn `widest` px wide, with the play mark. */
export const marginFor = (widest: number) => Math.max(MARGIN_MIN_PX, Math.ceil(widest) + MARK_PX);

/** Measures every form, as a transcript's time is drawn (.ts: --t-sm, .num), and sets the margin;
 * again each time the page's fonts finish loading, since the first measure may use a fallback. */
export function fitStampMargin(doc: Document = document) {
  const measure = () => {
    const ruler = doc.createElement("div");
    ruler.setAttribute("aria-hidden", "true");
    ruler.style.cssText =
      "position:absolute;top:0;left:0;display:grid;visibility:hidden;pointer-events:none;white-space:nowrap;font-size:var(--t-sm)";
    for (const form of stampForms()) {
      const span = doc.createElement("span");
      span.className = "num";
      span.textContent = form;
      ruler.append(span);
    }
    doc.body.append(ruler);
    const widest = ruler.getBoundingClientRect().width;
    ruler.remove();
    doc.documentElement.style.setProperty("--ts-w", `${marginFor(widest)}px`);
  };
  measure();
  doc.fonts?.addEventListener("loadingdone", measure);
}
