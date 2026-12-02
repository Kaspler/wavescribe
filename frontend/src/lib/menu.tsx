// A menu of actions about one thing on the page: one list, opened from a visible button beside the
// thing and, where the page wants it, by a secondary click on the thing (right-click, a two-finger
// click, Ctrl-click) or Shift+F10 / the context-menu key while it has the focus. The same items
// either way.
//
//   const menu = useMenu("rd-rxmenu");                // one list, open for one key at a time
//   <button {...menu.opener("a", "What Receiver A can do")}>▾</button>
//   <button {...menu.context("a")}>Receiver A</button> // the thing itself, focusable
//   <Menu menu={menu} label="Receiver A">               // drawn while open, for menu.of
//     <MenuItem onSelect={() => { …; menu.close(true); }}>Stay where it is</MenuItem>
//   </Menu>
//
// `context` merges into the thing's own handlers only where it has no onContextMenu or onKeyDown
// of its own; otherwise call `isMenuKey(e)` and `menu.show(key, el, point)` from them.
//
// Open, the focus goes to its first item (its last when opened with ↑); ↑ ↓ Home End move between
// items; Escape closes it and gives the focus back to what opened it; Tab, a click or a focus
// anywhere else, scrolling the page or resizing the window close it. It sits by its opener, or at the pointer for a
// secondary click, kept inside the window. Items are buttons with role="menuitem": MenuItem makes
// one; anything else inside (a line saying why, a confirmation) is left alone by the keys.
import {
  type ButtonHTMLAttributes,
  type ReactNode,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

type Point = { x: number; y: number };

export interface MenuApi {
  id: string;
  /** What it is open for (the key given to opener or context), or null while closed. */
  of: string | null;
  at: Point | null;
  /** Opens it for `of`, by `from` (the focus goes back there), at `at` or under `from`. */
  show: (of: string, from: HTMLElement | null, at?: Point | null, focus?: "first" | "last") => void;
  /** Closes it; `back`: the focus returns to what opened it. */
  close: (back?: boolean) => void;
  /** Props for a visible button that opens it for `of`, named `label`. */
  opener: (of: string, label: string) => ButtonHTMLAttributes<HTMLButtonElement>;
  /** Props that open it for `of` by a secondary click or Shift+F10 / the context-menu key. */
  context: (of: string) => {
    onContextMenu: (e: React.MouseEvent<HTMLElement>) => void;
    onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => void;
  };
  /** Where its list is drawn (Menu sets it). */
  box: RefObject<HTMLDivElement | null>;
  focus: "first" | "last";
}

/** Whether a key opens a context menu: the context-menu key, or Shift+F10. */
export const isMenuKey = (e: { key: string; shiftKey: boolean }) =>
  e.key === "ContextMenu" || (e.shiftKey && e.key === "F10");

/** Under an element's left edge, a little apart. */
const under = (el: HTMLElement): Point => {
  const r = el.getBoundingClientRect();
  return { x: r.left, y: r.bottom + 4 };
};

export function useMenu(id: string): MenuApi {
  const [st, setSt] = useState<{
    of: string;
    at: Point;
    from: HTMLElement | null;
    focus: "first" | "last";
  } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const show: MenuApi["show"] = (of, from, at, focus = "first") =>
    setSt({ of, at: at ?? (from ? under(from) : { x: 0, y: 0 }), from, focus });
  const close: MenuApi["close"] = (back = false) => {
    setSt((s) => {
      if (back && s?.from) requestAnimationFrame(() => s.from?.isConnected && s.from.focus());
      return null;
    });
  };
  return {
    id,
    of: st?.of ?? null,
    at: st?.at ?? null,
    show,
    close,
    box,
    focus: st?.focus ?? "first",
    opener: (of, label) => ({
      type: "button",
      "aria-haspopup": "menu",
      "aria-expanded": st?.of === of,
      "aria-controls": st?.of === of ? id : undefined,
      "aria-label": label,
      title: label,
      onClick: (e) => (st?.of === of ? close(true) : show(of, e.currentTarget)),
      onKeyDown: (e) => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          show(of, e.currentTarget, null, e.key === "ArrowUp" ? "last" : "first");
        }
      },
    }),
    context: (of) => ({
      onContextMenu: (e) => {
        e.preventDefault();
        show(of, e.currentTarget, { x: e.clientX, y: e.clientY });
      },
      onKeyDown: (e) => {
        if (!isMenuKey(e) || e.target !== e.currentTarget) return;
        e.preventDefault();
        show(of, e.currentTarget);
      },
    }),
  };
}

/** The list, while the menu is open: drawn at its place, kept in the window. */
export function Menu({
  menu,
  label,
  className,
  children,
}: {
  menu: MenuApi;
  label: string;
  className?: string;
  children: ReactNode;
}) {
  const [pos, setPos] = useState<Point | null>(null);
  const items = () => [
    ...(menu.box.current?.querySelectorAll<HTMLElement>("[role^='menuitem']") ?? []),
  ];
  const open = menu.of != null;
  useLayoutEffect(() => {
    if (!open || !menu.at) return setPos(null);
    const el = menu.box.current;
    const w = el?.offsetWidth ?? 0,
      h = el?.offsetHeight ?? 0,
      m = 8;
    setPos({
      x: Math.max(m, Math.min(menu.at.x, innerWidth - w - m)),
      y: Math.max(m, Math.min(menu.at.y, innerHeight - h - m)),
    });
    // shown before the focus goes in: nothing hidden takes the focus
    if (el) el.style.visibility = "visible";
    const xs = items();
    (menu.focus === "last" ? xs[xs.length - 1] : xs[0])?.focus({ preventScroll: true });
  }, [open, menu.of, menu.at?.x, menu.at?.y]);
  useEffect(() => {
    if (!open) return;
    // its own opener is left to toggle it: a press there closes it by its click
    const away = (e: Event) => {
      const t = e.target as Element | null;
      if (menu.box.current?.contains(t) || t?.closest?.(`[aria-controls="${CSS.escape(menu.id)}"]`))
        return;
      menu.close(false);
    };
    const gone = () => menu.close(false);
    // Escape closes it wherever the focus went (an item that left it on the page), and goes no
    // further: the page's own Escape would leave the screen
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      menu.close(true);
    };
    document.addEventListener("keydown", esc, true);
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("focusin", away);
    addEventListener("resize", gone);
    addEventListener("scroll", gone); // the page's own scroll: scrolls inside it don't reach here
    return () => {
      document.removeEventListener("keydown", esc, true);
      document.removeEventListener("pointerdown", away, true);
      document.removeEventListener("focusin", away);
      removeEventListener("resize", gone);
      removeEventListener("scroll", gone);
    };
  }, [open]);
  if (!open) return null;
  const keys = (e: React.KeyboardEvent) => {
    const xs = items(),
      i = xs.indexOf(document.activeElement as HTMLElement);
    const to = (k: number) => {
      e.preventDefault();
      xs[(k + xs.length) % xs.length]?.focus();
    };
    if (e.key === "ArrowDown") to(i + 1);
    else if (e.key === "ArrowUp") to(i < 0 ? xs.length - 1 : i - 1);
    else if (e.key === "Home") to(0);
    else if (e.key === "End") to(xs.length - 1);
    else if (e.key === "Tab") menu.close(false);
  };
  return (
    <div
      ref={menu.box}
      id={menu.id}
      role="menu"
      aria-label={label}
      className={className ? `menu-pop ${className}` : "menu-pop"}
      onKeyDown={keys}
      onContextMenu={(e) => e.preventDefault()}
      style={{
        position: "fixed",
        left: pos?.x ?? menu.at?.x ?? 0,
        top: pos?.y ?? menu.at?.y ?? 0,
        visibility: pos ? undefined : "hidden",
      }}
    >
      {children}
    </div>
  );
}

/** One item: a button the arrow keys reach, not the Tab key. */
export function MenuItem({
  onSelect,
  children,
  className,
  ...rest
}: { onSelect: () => void; children: ReactNode; className?: string } & Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  "onClick" | "role"
>) {
  return (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      className={className ? `menu-pop-item ${className}` : "menu-pop-item"}
      onClick={onSelect}
      {...rest}
    >
      {children}
    </button>
  );
}
