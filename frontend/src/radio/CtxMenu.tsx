// Radio's context menus: on a mark on the scale and the heading Selected gives it, on a band's
// name (on the scale and in Selected), on a row of a band's list (What's here, and the channels
// someone talked on), and on an entry in Caught. One list at a time, on the page's menu
// (lib/menu.tsx), opened by a secondary click (a right-click, a two-finger click, Ctrl-click) or
// Shift+F10 / the context-menu key. Each item is a button already in sight, pressed for you: the
// same words and the same handler (ctxItems.ts finds them), so nothing new is offered and what is
// greyed out or hidden there isn't here. Copy the frequency comes after them, and Forget it last,
// after a line. On something not shown yet, a secondary click shows it first, as a click would;
// where nothing in sight can be done, no menu opens. Selected text and fields keep the system's
// menu.
import { Fragment, useEffect, useRef, useState } from "react";
import { copyText } from "../lib/copy";
import { isMenuKey, Menu, MenuItem, useMenu } from "../lib/menu";
import { keepsSystemMenu } from "../lib/ownMenu";
import { BAND_ACTS, CAUGHT_ACTS, type CtxSpec, ctxFind, type Found, MARK_ACTS } from "./ctxItems";

type Point = { x: number; y: number };
type Item = { key: string; title: string; last: boolean; el?: Found["el"]; copy?: string };

// one menu for the screen: asked for by whatever was clicked, drawn by the one CtxHost
let asked: { spec: CtxSpec; from: HTMLElement | null; at: Point | null } | null = null;
const hosts = new Set<() => void>();
function ask(spec: CtxSpec, from: HTMLElement | null, at: Point | null) {
  asked = { spec, from, at };
  hosts.forEach((f) => f());
}

/** Props that open a menu on a thing: a secondary click on it, or Shift+F10 / the context-menu
 * key on it or on something inside it with the focus. `spec` says what the menu is about (null:
 * none there); `before` first shows it, as a click would. */
export function ctxOn(spec: (target: Element) => CtxSpec | null, before?: () => void) {
  const open = (e: React.SyntheticEvent<HTMLElement>, from: HTMLElement, at: Point | null) => {
    const s = spec(e.target as Element);
    if (!s) return;
    e.preventDefault();
    e.stopPropagation();
    before?.();
    ask(s, from, at);
  };
  return {
    onContextMenu: (e: React.MouseEvent<HTMLElement>) => {
      if (!keepsSystemMenu(e.target)) open(e, e.currentTarget, { x: e.clientX, y: e.clientY });
    },
    onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
      if (isMenuKey(e) && !keepsSystemMenu(e.target)) open(e, e.target as HTMLElement, null);
    },
  };
}

/** A mark on the scale, or a frequency: what Selected shows for it. */
export const markCtx = (key: string, label: string): CtxSpec => ({
  key: `f:${key}`,
  label,
  scopes: () => [document.querySelector(".rd-panel .rd-fv")],
  acts: MARK_ACTS,
  copy: true,
});
/** A band: what its view in Selected shows under its name. */
export const bandCtx = (id: string, label: string): CtxSpec => ({
  key: `b:${id}`,
  label,
  scopes: () => [document.querySelector(".rd-panel .rd-bacts")],
  acts: BAND_ACTS,
});
/** A row of a list: its own buttons. */
export const rowCtx = (
  key: string,
  label: string,
  row: Element | null,
  acts: readonly string[],
): CtxSpec => ({ key: `r:${key}`, label, scopes: () => [row], acts, copy: true });
/** An entry in Caught: the catch clicked on first (its Hear it), then the entry (its newest). */
export const caughtCtx = (
  key: string,
  label: string,
  spot: Element | null,
  one: Element | null,
): CtxSpec => ({
  key: `c:${key}`,
  label,
  scopes: () => [one, spot],
  acts: CAUGHT_ACTS,
  copy: true,
});

/** The menu, drawn once on the screen (wide or narrow). */
export function CtxHost() {
  const menu = useMenu("rd-ctx");
  const [open, setOpen] = useState<{ spec: CtxSpec; from: HTMLElement | null; n: number } | null>(
    null,
  );
  const [items, setItems] = useState<Item[] | null>(null);
  const show = useRef(menu.show);
  show.current = menu.show;
  useEffect(() => {
    const take = () => {
      const a = asked;
      asked = null;
      if (!a) return;
      setItems(null);
      setOpen((o) => ({ spec: a.spec, from: a.from, n: (o?.n ?? 0) + 1 }));
      show.current(a.spec.key, a.from, a.at);
    };
    hosts.add(take);
    return () => {
      hosts.delete(take);
    };
  }, []);
  // what is in sight once it is drawn: what a secondary click just showed takes a frame or two
  // (Selected coming forward, a part of it that asks the server first), so it is looked for two
  // frames on, and a few more while nothing is there; where nothing is there to repeat, no menu
  useEffect(() => {
    if (menu.of == null || !open) return setItems(null);
    let tries = 0,
      frame = 0;
    const look = () => {
      const { found, copy } = ctxFind(open.spec.scopes(), open.spec.acts, !!open.spec.copy);
      const own = (f: Found): Item => ({ key: f.act, title: f.title, last: f.last, el: f.el });
      const list: Item[] = [
        ...found.filter((f) => !f.last).map(own),
        ...(copy ? [{ key: "copy", title: "Copy the frequency", last: false, copy }] : []),
        ...found.filter((f) => f.last).map(own),
      ];
      if (list.length) return setItems(list);
      if (++tries < 6) frame = requestAnimationFrame(look);
      else menu.close(false);
    };
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(look);
    });
    return () => cancelAnimationFrame(frame);
  }, [menu.of, open?.n]);
  if (menu.of == null || !open || !items) return null;
  const press = (it: Item) => {
    if (it.copy) {
      menu.close(true);
      return copyText(it.copy);
    }
    menu.close(false);
    it.el!.click();
    // the focus where pressing that button leaves it: on it while it is still there (and takes
    // it: not while it works) and nothing else took the focus, else back on what opened the menu
    const el = it.el as unknown as HTMLElement,
      from = open.from;
    requestAnimationFrame(() => {
      const a = document.activeElement;
      if (a && a !== document.body && a.isConnected) return;
      if (el.isConnected) el.focus();
      if (document.activeElement !== el && from?.isConnected) from.focus();
    });
  };
  return (
    <Menu key={open.n} menu={menu} label={open.spec.label} className="rd-ctx">
      {items.map((it, i) => (
        <Fragment key={it.key}>
          {it.last && !items[i - 1]?.last && <div role="separator" className="rd-ctx-sep" />}
          <MenuItem onSelect={() => press(it)}>{it.title}</MenuItem>
        </Fragment>
      ))}
    </Menu>
  );
}
