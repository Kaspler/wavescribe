// "Add a receiver", after the last chip in the receivers bar: what the Mac sees now that
// Wavescribe isn't using yet, each with Use it (FirstReceiver, as My setup and the no-receiver
// screen offer them), Look again, and the way to add one by its serial number (setup/Add.tsx).
// Where nothing new is found, the same sentences as there say why, of what macOS sees beyond the
// receivers already in use. The radio view lists new dongles by itself only while none is set
// up; this asks for them (GET /radio?dongles=1) while it is open, every few seconds, so one
// plugged in shows by itself. Last, a radio of your own: one the person has, by cable or held to
// the microphone, added in the one Keep.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ActButton, Button } from "../components/ui";
import { usePoll } from "../lib/poll";
import { FirstReceiver } from "../manage/Receivers";
import { OWN_RADIO, OWN_RADIO_WHAT } from "../lib/inputs";
import { openKeep } from "../shell/keep";
import { radioView } from "./data";
import { AddLine } from "./setup/Add";
import { OwnChips } from "./OwnChips";
import { NO_USB, usbBeyond } from "./usb";
// the pieces' own looks, as on My setup
import "../manage/manage.css";
import "./setup/setup.css";

const EVERY_MS = 4000;

/** How far the popover slides back inside the window, where it would open past an edge, the
 * page's gutter kept: measured as it opens, by its own width, not the drawn one (it opens growing
 * from its corner). */
function useInside(open: boolean, box: React.RefObject<HTMLDivElement | null>): number {
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    if (!open || !box.current) return setShift(0);
    const at = box.current.getBoundingClientRect().left - shift,
      width = box.current.offsetWidth,
      gutter = 16,
      w = document.documentElement.clientWidth;
    setShift(
      at < gutter
        ? gutter - at
        : at + width > w - gutter
          ? Math.max(gutter - at, w - gutter - (at + width))
          : 0,
    );
  }, [open]);
  return shift;
}

/** A radio of your own, beside a USB receiver: one the person has, plugged in by cable or held to
 * the microphone, added in the one Keep (shell/OwnRadio.tsx). */
export function OwnRadioOffer({ close }: { close: () => void }) {
  return (
    <div className="rd-add-own">
      <Button
        size="sm"
        variant="secondary"
        icon="cable"
        onClick={() => {
          close();
          openKeep({ input: {} });
        }}
      >
        {OWN_RADIO}
      </Button>
      <p className="m-hint">{OWN_RADIO_WHAT}</p>
    </div>
  );
}

interface AddProps {
  /** The receivers set up, by id. */
  taken: string[];
  /** How many of them are plugged in (macOS counts them among what it sees). */
  plugged: number;
  /** A receiver was added: the screen asks for its view again. */
  onAdded: () => void;
}

/** The end of the receiver row: each radio of your own, a chip like a receiver's, then Add. */
export function AddReceiver({ taken, plugged, onAdded }: AddProps) {
  const [open, setOpen] = useState(false);
  // asked as it opens, then every few seconds while it stays open
  const { data: v, error, reload: look } = usePoll(() => radioView(true), EVERY_MS, { on: open });
  const btn = useRef<HTMLButtonElement>(null),
    box = useRef<HTMLDivElement>(null);
  // where the button sits too near an edge (the narrow list's head), the popover slides back
  // inside the window, the page's gutter kept
  const shift = useInside(open, box);
  const close = (back = true) => {
    setOpen(false);
    if (back) requestAnimationFrame(() => btn.current?.focus());
  };
  // a press outside closes it; Escape, wherever the focus is, closes it and gives the focus back
  // to the button (and goes no further: the page's own Escape would leave Radio)
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !btn.current?.contains(t)) close(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      close();
    };
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("keydown", esc, true);
    requestAnimationFrame(() => box.current?.querySelector<HTMLElement>("h2")?.focus());
    return () => {
      document.removeEventListener("pointerdown", away, true);
      document.removeEventListener("keydown", esc, true);
    };
  }, [open]);
  // what had the focus went away (a button replaced by its form): the focus stays inside, on the
  // first field there, else the heading
  const kept = (e: React.FocusEvent) => {
    if (e.relatedTarget) return;
    requestAnimationFrame(() => {
      if (document.activeElement !== document.body || !box.current) return;
      (
        box.current.querySelector<HTMLElement>("input, select, textarea") ??
        box.current.querySelector<HTMLElement>("h2")
      )?.focus();
    });
  };
  const added = async () => {
    onAdded();
    close();
  };
  const fresh = v?.dongles ?? [];
  const tools = v?.tools?.rtl_sdr ?? true,
    inApp = !!v?.tools?.mac_app;
  // each radio of your own, a chip like a receiver's, then Add
  return (
    <>
      <OwnChips />
      <span className="rd-add">
        <Button
          ref={btn}
          size="sm"
          variant="ghost"
          icon="plus"
          aria-expanded={open}
          aria-controls={open ? "rd-addpop" : undefined}
          onClick={() => (open ? close() : setOpen(true))}
        >
          Add a receiver
        </Button>
        {open && (
          <div
            ref={box}
            id="rd-addpop"
            className="pop rd-addpop"
            role="dialog"
            aria-labelledby="rd-addpop-h"
            onBlur={kept}
            style={shift ? { translate: `${shift}px 0` } : undefined}
          >
            <h2 id="rd-addpop-h" tabIndex={-1}>
              Add a receiver
            </h2>
            {!v ? (
              <p className="m-line" role="status">
                {error ? `Couldn't look for receivers: ${error}` : "Looking for receivers…"}
              </p>
            ) : (
              <>
                <FirstReceiver
                  dongles={fresh}
                  tools={tools}
                  inApp={inApp}
                  usb={usbBeyond(v.usb ?? NO_USB, plugged)}
                  taken={taken}
                  look={look}
                  onAdded={added}
                />
                {tools && fresh.length > 0 && (
                  <div className="m-actions">
                    <ActButton size="sm" variant="ghost" icon="refresh" run={look}>
                      Look again
                    </ActButton>
                  </div>
                )}
                <AddLine
                  tools={tools}
                  inApp={inApp}
                  taken={taken}
                  look={look}
                  onAdded={added}
                  offered
                />
                <OwnRadioOffer close={() => close(false)} />
              </>
            )}
          </div>
        )}
      </span>
    </>
  );
}
