// A station's ⋯, the same from the station list and from a column's head: it opens the one
// station card (shell/StationCard.tsx), beside the list or under the column's button. A
// secondary click on the station itself, or Shift+F10 / the context-menu key, opens the same card
// (useCardAsk): its menu is the card, item for item.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { isMenuKey } from "../lib/menu";
import { keepsSystemMenu } from "../lib/ownMenu";
import { useTopics } from "../lib/store";
import type { Station } from "../lib/types";
import { Button, cx, useDismiss } from "../components/ui";
import { StationCard } from "../shell/StationCard";
import { takeAsk } from "../shell/cardAsk";

/** The card asked for from the station itself; `from` takes the focus back when it closes. */
export type CardAsk = { n: number; from: HTMLElement | null };

/** Props for the station itself (a row, a column's head) that open its card, as its ⋯ does: a
 * secondary click, Ctrl-click, Shift+F10 or the context-menu key. Selected text, fields and the
 * open card keep the system's menu. `within`: keys pressed on anything inside count too (a
 * column's head, whose buttons have the focus), not only on the thing itself. */
export function useCardAsk(within = false) {
  const [ask, setAsk] = useState<CardAsk | null>(null);
  const skip = (t: EventTarget | null) =>
    keepsSystemMenu(t) || !!(t as Element | null)?.closest?.(".card-pop");
  const open = (t: EventTarget | null) =>
    setAsk((a) => ({
      n: (a?.n ?? 0) + 1,
      from: (t as Element | null)?.closest?.<HTMLElement>("button, a, [tabindex]") ?? null,
    }));
  return {
    ask,
    context: {
      onContextMenu: (e: React.MouseEvent<HTMLElement>) => {
        if (skip(e.target)) return;
        e.preventDefault();
        open(e.target);
      },
      onKeyDown: (e: React.KeyboardEvent<HTMLElement>) => {
        if (!isMenuKey(e) || (!within && e.target !== e.currentTarget) || skip(e.target)) return;
        e.preventDefault();
        open(e.target);
      },
    },
  };
}

/** `ask`: a card asked for from the station itself (useCardAsk). */
export function StationMenu({
  st,
  onlyOne,
  side,
  ask,
}: {
  st: Station;
  onlyOne?: boolean;
  side?: boolean;
  ask?: CardAsk | null;
}) {
  useTopics("cardask");
  const [open, setOpen] = useState(false);
  const [edit, setEdit] = useState(false);
  const back = useRef<HTMLElement | null>(null); // where the focus goes when it closes, if not the ⋯
  useEffect(() => {
    if (!ask) return;
    back.current = ask.from;
    setEdit(false);
    setOpen(true);
  }, [ask?.n]);
  // A card asked for from elsewhere (shell/cardAsk.ts) opens under the column's ⋯.
  useEffect(() => {
    const a = side ? null : takeAsk(st.id);
    if (!a) return;
    back.current = null;
    setEdit(a.edit);
    setOpen(true);
  });
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const shut = () => {
    setOpen(false);
    setEdit(false);
  };
  // Escape gives the focus back to what opened it: the station itself, or the ⋯
  const home = {
    get current() {
      return back.current?.isConnected ? back.current : btn.current;
    },
  };
  useDismiss(open, shut, [home, menu, btn]);

  // From the station list the card opens beside it, outside the list's scrolling box.
  // It is placed again as it grows (its Details arrive, the editor opens).
  useLayoutEffect(() => {
    if (!open) return setPos(null);
    const place = () => {
      if (!side || !btn.current || !menu.current) return;
      const r = btn.current.getBoundingClientRect();
      const h = menu.current.offsetHeight;
      setPos({ left: r.right + 6, top: Math.max(8, Math.min(innerHeight - h - 8, r.top - 4)) });
    };
    place();
    // Hear it first, or the first thing that can be pressed.
    menu.current
      ?.querySelector<HTMLElement>(".card-acts button:not(:disabled), button:not(:disabled)")
      ?.focus();
    if (!side || !menu.current || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(place);
    ro.observe(menu.current);
    return () => ro.disconnect();
  }, [open, side]);

  const close = () => {
    shut();
    (back.current?.isConnected ? back.current : btn.current)?.focus();
    back.current = null;
  };
  const labelId = `card-${st.id}${side ? "-side" : ""}`;
  return (
    <span className="menu-anchor">
      <Button
        ref={btn}
        size="sm"
        variant={side ? "band" : "ghost"}
        icon="more"
        className={cx(side && "ch-btn ch-more")}
        aria-label={`More for ${st.name}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => {
          back.current = null;
          setOpen(!open);
        }}
      />
      {open && (
        <div
          ref={menu}
          className={cx("pop", "card-pop", side && "menu-side")}
          role="dialog"
          aria-labelledby={labelId}
          style={side ? { left: pos?.left ?? -9999, top: pos?.top ?? 0 } : undefined}
        >
          <StationCard
            st={st}
            onlyOne={onlyOne}
            onClose={close}
            labelId={labelId}
            editFirst={edit}
          />
        </div>
      )}
    </span>
  );
}
