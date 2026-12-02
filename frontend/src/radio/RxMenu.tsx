// What a receiver can do (rxitems.ts says what is in it): one list of items and what each does
// (useRxActs), shown twice: on the page's menu (lib/menu.tsx), opened from the small button after
// the receiver's chip, or by a secondary click or Shift+F10 on the chip or on its lane's name; and
// in Selected when the receiver is chosen (RxActions). An item that can't be done now says why
// under it when pressed, and stays; so does one the server refuses, with its sentence. Set aside…
// asks first, where it was pressed, with what would stop; the screen does it (asideGo), its line
// beside the receivers saying it is under way and then what stopped.
import { useEffect, useRef, useState } from "react";
import { asideAsk } from "./aside";
import { Button, NeedLine, openFold } from "../components/ui";
import type { Need } from "../lib/needs";
import { S } from "../lib/live";
import { Menu, type MenuApi, MenuItem } from "../lib/menu";
import { waitsForTerms } from "../lib/waitsForTerms";
import { type Band, bandLabel } from "../manage/bands";
import { bandOfWindow } from "../manage/dial";
import { lookAlone, type RadioReceiver, stopLookAlone } from "./data";
import { chosenOf, type LookAround, type LookGroup, type ScanJob } from "./look";
import { scanShare } from "./sweep";
import { offered } from "../lib/kinds";
import { type RxAct, type RxItem, rxMenuItems } from "./rxitems";
import { showReceiver } from "./setup/at";
import { firstWatch, talksSometimes } from "./scan";
import { useWatchesHere } from "./WatchPanel";
import { fmtRange, type Job, rxName } from "./words";

/** What the receivers' actions need from the screen: the same for the menu and for Selected. */
export interface RxActsOpts {
  receivers: RadioReceiver[];
  jobs: Record<string, Job>;
  /** The bands on the dial. */
  bands: Band[];
  groups: LookGroup[] | undefined;
  lookAround: LookAround | null | undefined;
  /** A receiver's own scan now, or the last one (the radio view's `scan`). */
  scan?: ScanJob | null;
  paused: boolean;
  /** Shows band `band` with Watch this band offered with receiver `rx`. */
  onWatch: (rx: string, band: string) => void;
  onChanged: () => void;
  /** What setting receiver `id` aside would stop there, said before the person confirms. */
  asideStops: (id: string) => string[];
  /** Sets receiver `id` aside (`on`), or takes it back: the screen does it and says what happened. */
  onAside: (id: string, on: boolean) => void;
  /** Setting a receiver aside, or taking one back, is under way. */
  acting?: boolean;
}

/** Receiver `id`'s items (rxitems.ts) and what each does: true, the focus goes back to what opened
 * a menu. Set aside… only asks (`ask`); nothing is set aside until that is confirmed. Null where
 * the receiver isn't known. */
export function useRxActs(id: string | null, o: RxActsOpts, ask: (id: string) => void) {
  const watches = useWatchesHere();
  const rx = o.receivers.find((r) => r.id === id) ?? null,
    job = rx ? o.jobs[rx.id] : null;
  if (!rx || !job) return null;
  // the band a watch is offered on, where the receiver is now (never its saved place): its own
  // where people talk on it now and then and its kind may be watched (now, or behind its tick,
  // which the watch asks for right there), else one its window holds whole (scan.ts firstWatch);
  // none: the menu says there is nothing to watch here, and why
  const home = bandOfWindow(o.bands, rx.span_mhz[0], rx.span_mhz[1]);
  const watchOn =
    home && talksSometimes(home) && offered(S.kindRules, home.privacy, "watch")
      ? home
      : firstWatch(o.bands, [rx.span_mhz], S.kindRules);
  const names = Object.fromEntries((o.groups ?? []).map((g) => [g.id, g.name]));
  const items = rxMenuItems(rx.id, job, {
    band: watchOn ? { id: watchOn.id, name: bandLabel(watchOn) } : null,
    here: home ? bandLabel(home) : null,
    watches,
    look: o.groups?.length
      ? { chosen: chosenOf(o.lookAround ?? null).map((g) => names[g] ?? g) }
      : null,
    otherScan:
      o.receivers.find((r) => r.id !== rx.id && o.jobs[r.id]?.words === "scanning")?.id ?? null,
    paused: o.paused,
    scan:
      o.scan && o.scan.device === rx.id
        ? { range: `${fmtRange(o.scan.start_mhz, o.scan.stop_mhz)} MHz`, share: scanShare(o.scan) }
        : null,
    aside: rx.state !== undefined,
    acting: o.acting,
  });
  const act: Record<RxAct, () => Promise<boolean> | boolean> = {
    now: () => true,
    stopScan: async () => {
      await stopLookAlone();
      o.onChanged();
      return true;
    },
    watch: () => {
      if (watchOn) o.onWatch(rx.id, watchOn.id);
      return false;
    },
    look: async () => {
      await lookAlone(rx.id, chosenOf(o.lookAround ?? null));
      o.onChanged();
      return true;
    },
    // My setup at this receiver, its details open: Test the antenna is there
    test: () => {
      openFold(`su-rx.${rx.id}`);
      showReceiver(rx.id);
      return false;
    },
    // My setup at this receiver, where Remove is in sight with what it does to its stations
    remove: () => {
      showReceiver(rx.id);
      return false;
    },
    // asks first, where it was pressed; nothing is set aside until confirmed
    aside: () => {
      ask(rx.id);
      return false;
    },
    back: () => {
      o.onAside(rx.id, false);
      return true;
    },
  };
  return { rx, items, act };
}

/** Pressing an item: why it can't be done now, said under it; else it is done, and a refusal is
 * said under it in the server's words. `done(back)` after it is done (the menu closes). */
function usePress(
  id: string | null,
  act: Record<RxAct, () => Promise<boolean> | boolean> | undefined,
  done: (key: RxAct, back: boolean) => void,
) {
  const [why, setWhy] = useState<{ key: string; need: Need } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    setWhy(null);
  }, [id]);
  const press = async (it: RxItem) => {
    if (it.need) return setWhy({ key: it.key, need: it.need });
    if (!act) return;
    setWhy(null);
    setBusy(it.key);
    try {
      done(it.key, await act[it.key]());
    } catch (e) {
      // waiting for the terms of use: their own panel asks (and takes the focus)
      if (waitsForTerms(e)) return done(it.key, false);
      setWhy({
        key: it.key,
        need: { id: `rx-${id}-${it.key}`, say: e instanceof Error ? e.message : String(e) },
      });
    } finally {
      setBusy(null);
    }
  };
  return { why, busy, press };
}

export function RxMenu({ menu, ...o }: RxActsOpts & { menu: MenuApi }) {
  // Set aside… asked: the question in the menu, its confirmation taking the keys
  const [ask, setAsk] = useState<string | null>(null);
  useEffect(() => {
    setAsk(null);
  }, [menu.of]);
  useEffect(() => {
    if (ask) menu.box.current?.querySelector<HTMLElement>("[data-confirm]")?.focus();
  }, [ask]);
  const acts = useRxActs(menu.of, o, setAsk);
  const { why, busy, press } = usePress(menu.of, acts?.act, (key, back) => {
    if (key !== "aside") menu.close(back);
  });
  if (!acts) return null;
  const { rx, items } = acts;
  return (
    <Menu menu={menu} label={`Receiver ${rxName(rx.id)}`} className="rd-rxmenu">
      {items.map((it) => (
        <div
          key={it.key}
          role="none"
          className={`rd-mi${it.current ? " now" : ""}${it.need ? " needs" : ""}`}
        >
          <MenuItem
            onSelect={() => press(it)}
            aria-current={it.current || undefined}
            aria-busy={busy === it.key || undefined}
            aria-describedby={`${menu.id}-${it.key}${why?.key === it.key ? ` ${why.need.id}-need` : ""}`}
          >
            <span className="t">
              {it.title}
              {it.current && <span className="rd-mi-now">Now</span>}
            </span>
            <span className="l" id={`${menu.id}-${it.key}`}>
              {it.line}
            </span>
          </MenuItem>
          {why?.key === it.key && <NeedLine need={why.need} told />}
        </div>
      ))}
      {ask === rx.id &&
        (() => {
          const q = asideAsk(rx.id, o.asideStops(rx.id));
          return (
            <div role="none" className="rd-mi-ask">
              <p id={`${menu.id}-ask`}>
                <b>{q.lead}</b> {q.text}
              </p>
              <MenuItem
                data-confirm
                className="rd-mi-yes"
                aria-describedby={`${menu.id}-ask`}
                onSelect={() => {
                  o.onAside(rx.id, true);
                  menu.close(true);
                }}
              >
                Set Receiver {rxName(rx.id)} aside
              </MenuItem>
              <MenuItem
                className="rd-mi-no"
                onSelect={() => {
                  setAsk(null);
                  requestAnimationFrame(() =>
                    menu.box.current
                      ?.querySelector<HTMLElement>(
                        "[aria-describedby^='" + `${menu.id}-aside` + "']",
                      )
                      ?.focus(),
                  );
                }}
              >
                Cancel
              </MenuItem>
            </div>
          );
        })()}
    </Menu>
  );
}

/** The same items in Selected, for the receiver chosen: what it does now first (`skipNow` where
 * the place says it already), then each action as a button with its line; Set aside… asks there,
 * with what would stop. */
export function RxActions({
  id,
  skipNow = false,
  ...o
}: RxActsOpts & { id: string; skipNow?: boolean }) {
  const [ask, setAsk] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setAsk(null);
  }, [id]);
  useEffect(() => {
    if (ask) box.current?.querySelector<HTMLElement>("[data-confirm]")?.focus();
  }, [ask]);
  const acts = useRxActs(id, o, setAsk);
  const { why, busy, press } = usePress(id, acts?.act, () => {});
  if (!acts) return null;
  const { rx } = acts,
    items = skipNow ? acts.items.filter((it) => !it.current) : acts.items;
  const q = ask === rx.id ? asideAsk(rx.id, o.asideStops(rx.id)) : null;
  return (
    <div
      ref={box}
      className="rd-rxacts"
      role="group"
      aria-label={`What Receiver ${rxName(rx.id)} can do`}
    >
      <ul>
        {items.map((it) => {
          const lid = `rd-rxa-${rx.id}-${it.key}`;
          return (
            <li
              key={it.key}
              className={`rd-mi${it.current ? " now" : ""}${it.need ? " needs" : ""}`}
            >
              {it.current ? (
                <p className="rd-rxa-now" title={it.line}>
                  <span className="t">
                    {it.title}
                    <span className="rd-mi-now">Now</span>
                  </span>
                  <span className="sr-only" id={lid}>
                    {it.line}
                  </span>
                </p>
              ) : (
                // what it does is its hover title here (the menu shows it as a line), said to a screen reader
                <button
                  type="button"
                  className="rd-rxa"
                  data-act={`rx-${it.key}`}
                  onClick={() => void press(it)}
                  aria-busy={busy === it.key || undefined}
                  title={it.line}
                  aria-describedby={`${lid}${why?.key === it.key ? ` ${why.need.id}-need` : ""}`}
                >
                  <span className="t">{it.title}</span>
                  <span className="sr-only" id={lid}>
                    {it.line}
                  </span>
                </button>
              )}
              {why?.key === it.key && <NeedLine need={why.need} told />}
              {it.key === "aside" && q && (
                <div className="rd-mi-ask">
                  <p id={`rd-rxa-${rx.id}-ask`}>
                    <b>{q.lead}</b> {q.text}
                  </p>
                  <div className="rd-actions">
                    <Button
                      size="sm"
                      variant="primary"
                      data-confirm
                      aria-describedby={`rd-rxa-${rx.id}-ask`}
                      onClick={() => {
                        setAsk(null);
                        o.onAside(rx.id, true);
                      }}
                    >
                      Set Receiver {rxName(rx.id)} aside
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setAsk(null)}>
                      Cancel
                    </Button>
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
