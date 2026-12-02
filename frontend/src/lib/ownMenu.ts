// Where a secondary click (or Shift+F10, the context-menu key) opens the page's own menu, and
// where it is left to the system: selected text and fields keep the system's menu (Copy, Look
// Up, Paste…). Plain, so it can be tested without a page.

type Sel = { isCollapsed: boolean; containsNode: (n: Node, partly: boolean) => boolean } | null;
type El = { closest: (s: string) => unknown };

const FIELD = "input, textarea, select, [contenteditable=''], [contenteditable='true']";

/** Whether the system's menu should open there: `target` is in a field, or in text selected. */
export function keepsSystemMenu(
  target: EventTarget | null,
  sel: Sel = typeof getSelection === "function" ? getSelection() : null,
): boolean {
  const el =
    target && typeof (target as unknown as El).closest === "function"
      ? (target as unknown as El)
      : null;
  if (!el) return false;
  if (el.closest(FIELD)) return true;
  return !!sel && !sel.isCollapsed && sel.containsNode(el as unknown as Node, true);
}
