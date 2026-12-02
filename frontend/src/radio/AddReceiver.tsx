// "Add a receiver", after the last chip in the receivers bar: what the Mac sees now that
// Wavescribe isn't using yet, each with Use it (FirstReceiver, as My setup and the no-receiver
// screen offer them), Look again, and the way to add one by its serial number (setup/Add.tsx).
// Where nothing new is found, the same sentences as there say why, of what macOS sees beyond the
// receivers already in use. The radio view lists new dongles by itself only while none is set
// up; this asks for them (GET /radio?dongles=1) while it is open, every few seconds, so one
// plugged in shows by itself.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ActButton, Button } from "../components/ui";
import { FirstReceiver } from "../manage/Receivers";
import { radioView, type RadioView } from "./data";
import { AddLine } from "./setup/Add";
import { NO_USB, usbBeyond } from "./usb";
// the pieces' own looks, as on My setup
import "../manage/manage.css";
import "./setup/setup.css";

const EVERY_MS = 4000;

export function AddReceiver({
  taken,
  plugged,
  onAdded,
}: {
  /** The receivers set up, by id. */
  taken: string[];
  /** How many of them are plugged in (macOS counts them among what it sees). */
  plugged: number;
  /** A receiver was added: the screen asks for its view again. */
  onAdded: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [v, setV] = useState<RadioView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const btn = useRef<HTMLButtonElement>(null),
    box = useRef<HTMLDivElement>(null);
  // where the button sits too near an edge (the narrow list's head), the popover slides back
  // inside the window, the page's gutter kept
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    if (!open || !box.current) return setShift(0);
    // its own width, not the drawn one: it opens growing from its corner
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
  const look = async () => {
    try {
      setV(await radioView(true));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const close = (back = true) => {
    setOpen(false);
    if (back) requestAnimationFrame(() => btn.current?.focus());
  };
  // asked as it opens, then every few seconds while it stays open
  useEffect(() => {
    if (!open) return;
    look();
    const t = setInterval(() => {
      if (!document.hidden) look();
    }, EVERY_MS);
    return () => clearInterval(t);
  }, [open]);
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
  return (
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
            </>
          )}
        </div>
      )}
    </span>
  );
}
