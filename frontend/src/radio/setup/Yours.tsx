// Your antennas, in My setup: they can be said before any receiver is here (each drawn, with what
// is likely with it and the receiver it feeds), the kinds showing at once while there are none. A receiver
// that isn't plugged in is Gone.tsx's.
import { useState } from "react";
import { andWords } from "../../lib/words";
import { Button } from "../../components/ui";
import { AntennaPicture } from "../antennas/Picture";
import { lengthUnsaid, scaleOf, type Setup } from "./model";
import { AntennaPicker, type Preview, savedWords } from "./Picker";
import { rxName } from "./receivers";
import { Strip } from "./Strip";

const lowerFirst = (t: string) => t.replace(/^\w/, (c) => c.toLowerCase());

export function YourAntennas({
  setup,
  onChange,
  onPreview,
  step,
  openAtFirst,
}: {
  setup: Setup;
  onChange: () => Promise<void>;
  onPreview?: (p: Preview | null) => void;
  step?: number;
  openAtFirst: boolean;
}) {
  const [open, setOpen] = useState(openAtFirst && !setup.antennas.length);
  // an antenna whose length isn't said, opened at its length from its line
  const [at, setAt] = useState<string | null>(null);
  return (
    <section className="su-ants" aria-labelledby="su-ants-h">
      <h3 className="su-h" id="su-ants-h">
        {step ? `${step}. ` : ""}Your antennas
      </h3>
      <p className="m-hint su-ants-why">
        The antenna decides what a receiver can hear. Say which ones you have, even before a
        receiver is here: each one shows what it should hear, and a receiver set up later takes one
        of them.
      </p>
      {setup.antennas.length > 0 && (
        <ul className="su-ant-list">
          {setup.antennas.map((a) => {
            const k = setup.kinds.find((x) => x.key === a.kind);
            const on = a.receivers || [];
            return (
              <li key={a.id}>
                <AntennaPicture picture={k?.picture || a.kind} small cm={a.size_cm} />
                <span className="su-ant-text">
                  <strong>{savedWords(a, setup.kinds)}</strong>
                  <span className="m-hint">
                    {on.length
                      ? `On Receiver ${andWords(on.map(rxName))}`
                      : "Not on a receiver yet"}
                  </span>
                  <Strip
                    rows={a.reach}
                    bands={setup.bands}
                    scale={scaleOf(setup.receivers.flatMap((r) => r.tunes_mhz))}
                    label={`What is likely with ${lowerFirst(savedWords(a, setup.kinds))}`}
                  />
                  {/* its length not said: the server's line, said here only, opens its length */}
                  {lengthUnsaid(a) && a.texts?.tuned && (
                    <button
                      type="button"
                      className="rd-link su-ant-len"
                      aria-expanded={at === a.id}
                      title="Opens its length"
                      onClick={() => {
                        setOpen(false);
                        setAt(a.id);
                      }}
                    >
                      {a.texts.tuned}
                    </button>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {at && setup.antennas.some((a) => a.id === at) ? (
        <AntennaPicker
          setup={setup}
          at={at}
          onPreview={onPreview}
          onCancel={() => {
            onPreview?.(null);
            setAt(null);
          }}
          onDone={async () => {
            onPreview?.(null);
            await onChange();
            setAt(null);
          }}
        />
      ) : open ? (
        <AntennaPicker
          setup={setup}
          onPreview={onPreview}
          onCancel={() => {
            onPreview?.(null);
            setOpen(false);
          }}
          onDone={async () => {
            onPreview?.(null);
            await onChange();
            setOpen(false);
          }}
        />
      ) : (
        <Button icon="plus" onClick={() => setOpen(true)}>
          {setup.antennas.length ? "Add another antenna" : "Say which antenna you have"}
        </Button>
      )}
    </section>
  );
}
