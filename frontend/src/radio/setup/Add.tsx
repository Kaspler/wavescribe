// Adding a receiver on My setup, in its own pieces: the USB receivers plugged
// in and not used yet, each one press from being a receiver (FirstReceiver), the receiver added by
// its serial (DeviceForm), and what to do when one doesn't show (NotWorking). One plugged in comes
// first on the page; otherwise a quiet line after the receivers.
import { useEffect, useRef, useState } from "react";
import { ActButton, Button } from "../../components/ui";
import type { Any } from "../../manage/api";
import { DeviceForm, FirstReceiver, NotWorking, nextId } from "../../manage/Receivers";

/** One plugged in and not used yet, offered first: "A USB receiver is plugged in. Use one". */
export function AddOffer({
  dongles,
  tools,
  inApp = false,
  taken,
  look,
  onAdded,
}: {
  dongles: Any[];
  tools: boolean;
  inApp?: boolean;
  taken: string[];
  look: () => Promise<unknown>;
  onAdded: () => Promise<void>;
}) {
  return (
    <section className="su-add-top" aria-labelledby="su-add-h">
      <h3 className="su-h" id="su-add-h">
        Add a receiver
      </h3>
      <FirstReceiver
        dongles={dongles}
        tools={tools}
        inApp={inApp}
        taken={taken}
        look={look}
        onAdded={onAdded}
      />
    </section>
  );
}

/** The quiet way to add one: look again, by its serial number, and what to do when it doesn't
 * show. `offered`: the list above already says what is plugged in and why one may not show. */
export function AddLine({
  tools,
  inApp = false,
  taken,
  look,
  onAdded,
  offered,
  ask = 0,
}: {
  tools: boolean;
  inApp?: boolean;
  taken: string[];
  look: () => Promise<unknown>;
  onAdded: () => Promise<void>;
  offered: boolean;
  ask?: number;
}) {
  const [form, setForm] = useState(false);
  // Asked from elsewhere (#/radio/setup/add): the form opens, in view.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ask) return;
    setForm(true);
    requestAnimationFrame(() => {
      box.current?.scrollIntoView({ block: "center" });
      box.current?.querySelector<HTMLElement>("input")?.focus({ preventScroll: true });
    });
  }, [ask]);
  // Closed, the form gives the focus back to the button that opened it.
  const opener = useRef<HTMLButtonElement>(null);
  const close = () => {
    setForm(false);
    requestAnimationFrame(() => opener.current?.focus());
  };
  return (
    <div ref={box} className="su-add">
      {!offered && (
        <div className="su-add-line">
          <p className="m-hint">Plug in another USB receiver and it shows up here by itself.</p>
          <ActButton
            size="sm"
            variant="ghost"
            icon="refresh"
            run={async () => {
              await look();
            }}
          >
            Look again
          </ActButton>
        </div>
      )}
      {form ? (
        <DeviceForm
          pre={{ id: nextId(taken) }}
          onDone={async () => {
            setForm(false);
            await onAdded();
          }}
          onCancel={close}
        />
      ) : (
        <Button ref={opener} size="sm" variant="ghost" icon="plus" onClick={() => setForm(true)}>
          Add a receiver by its serial number
        </Button>
      )}
      {!offered && <NotWorking tools={tools} inApp={inApp} />}
    </div>
  );
}

/** Placed just before what starts adding a receiver above the receivers (the offer of one plugged
 * in, or the first receiver): each time `ask` grows (#/radio/setup/add), that comes into view with
 * the focus on its first button. It holds nothing, so the page keeps its shape. */
export function AddAnchor({ ask }: { ask: number }) {
  const mark = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!ask) return;
    requestAnimationFrame(() => {
      const next = mark.current?.nextElementSibling as HTMLElement | null;
      next?.scrollIntoView({ block: "start" });
      next?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    });
  }, [ask]);
  return <span ref={mark} hidden />;
}
