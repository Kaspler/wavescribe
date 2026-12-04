// A band explained (guide.ts): what's on the air and what's kept, a line each; what it takes
// (the receiver, the antennas that suit it) folded shut, opened only when asked.
// One piece for every place a band is chosen: beside the scale with no receiver, in Selected,
// and under a band's row on a phone.
import { useState } from "react";
import { Icon } from "../components/Icon";
import { Button, Fold, Tag } from "../components/ui";
import { waitsForTerms } from "../lib/waitsForTerms";
import { bandLabel, bandName, EXPERIMENTAL, mwSw, type Band } from "../manage/bands";
import { pictureMarkup } from "./antennas/Picture";
import { type Policies, type Retention, withdrawListen } from "./data";
import { guideAntennas, guideOf } from "./guide";
import { PICTURES, receiverPicture } from "./NoReceiver";
import { IDLE_DIAL } from "./none";
import { kindFact } from "../lib/kinds";
import { useCatalogue } from "./setup/api";
import { bandRange, stoppedWords } from "./words";

/** The antenna kinds as the server's catalogue gives them (fetched once, shared with My setup and
 * the Radio screen); none until it is in, and the guide lists no antennas meanwhile. */
const useKinds = () => useCatalogue(undefined)?.antenna_kinds ?? NO_KINDS;
const NO_KINDS: never[] = [];

/** The band explained. Where listening to its kind is confirmed and the screen can ask for the
 * radio view again (`onChanged`), the line saying so offers to take it back, as easily as it was
 * given, and says then what that stopped. */
export function GuideLines({
  band,
  policies,
  retention,
  onChanged,
}: {
  band: Band;
  policies: Policies;
  retention: Retention | null;
  onChanged?: () => unknown;
}) {
  const g = guideOf(band, policies, retention, useKinds());
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string; bad: boolean } | null>(null);
  const p = policies[band.privacy],
    confirmed = !!p?.needs_ack && !p.asks && !kindFact(policies, band.privacy);
  const takeBack = async () => {
    setBusy(true);
    setSaid(null);
    try {
      const r = await withdrawListen(band.privacy);
      setSaid({
        text: r.withdrawn
          ? stoppedWords(r.name, r.stopped)
          : "It wasn't confirmed: nothing changed.",
        bad: false,
      });
      await onChanged?.();
    } catch (e) {
      // one the stations file gives is that file's to take back: the server's sentence says so
      if (!waitsForTerms(e)) setSaid({ text: (e as Error).message, bad: true });
    } finally {
      setBusy(false);
    }
  };
  // a band the guide has no words for (radio/guide.ts covers every band of the plan)
  if (!g) return null;
  return (
    <dl className="rd-guide">
      <div>
        <dt>On the air</dt>
        <dd>
          {g.on}
          {g.busy && <> {g.busy}</>}
        </dd>
      </div>
      <div>
        <dt>What Wavescribe does</dt>
        <dd>
          {g.does}
          {g.asks && <> {g.asks}</>}
          {g.voice && <> {g.voice}</>}
          {g.finds && <> {g.finds}</>}
          {confirmed && onChanged && (
            <>
              {" "}
              <Button size="sm" variant="ghost" busy={busy} onClick={takeBack}>
                Take it back
              </Button>
            </>
          )}
          {said && (
            <span className={`rd-g-said${said.bad ? " bad" : ""}`} role="status">
              {said.text}
            </span>
          )}
        </dd>
      </div>
      <details className="rd-g-more">
        <summary>What it takes</summary>
        <div>
          {g.more && <p>{g.more}</p>}
          <p>
            {g.reach}
            {g.antennas.length > 0 && (
              <>
                {" "}
                Antennas that suit it:
                <ul className="rd-g-ants">
                  {g.antennas.map((a) => {
                    const svg = pictureMarkup(a.kind.picture, true, a.cm);
                    return (
                      <li key={a.kind.key}>
                        {svg && (
                          <span
                            className="ap rd-g-ap"
                            aria-hidden="true"
                            dangerouslySetInnerHTML={{ __html: svg }}
                          />
                        )}
                        <span>{a.words}</span>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </p>
          {g.tip && <p className="rd-g-tip">{g.tip}</p>}
        </div>
      </details>
    </dl>
  );
}

/** With no receiver: the band chosen on the scale, in place of what a receiver is, its name and
 * range at the head and a way to close it. */
export function BandCard({
  band,
  policies,
  retention,
  onClose,
}: {
  band: Band;
  policies: Policies;
  retention: Retention | null;
  onClose: () => void;
}) {
  const kinds = useKinds();
  const name = bandName(band);
  // the first antenna that suits it, drawn large at its length; the receiver where none is listed
  const first = guideAntennas(band, kinds)[0] ?? null;
  const svg = first ? pictureMarkup(first.kind.picture, false, first.cm, true) : null;
  const pic = svg && first ? { svg, label: first.words } : receiverPicture(PICTURES.main);
  return (
    <section className="rd-gcard" id="rd-guide" aria-labelledby="rd-guide-h">
      {pic && (
        <figure
          className={`rd-none-pic ${first ? "rd-gcard-ant" : "rd-none-main"}`}
          role="img"
          aria-label={pic.label}
        >
          <span className="ap" aria-hidden="true" dangerouslySetInnerHTML={{ __html: pic.svg }} />
        </figure>
      )}
      <div className="rd-gcard-head">
        <h1 className="rd-none-h" id="rd-guide-h" tabIndex={-1}>
          {name}
          {mwSw(band.id) && (
            <>
              {" "}
              <Tag>{EXPERIMENTAL}</Tag>
            </>
          )}
        </h1>
        <span className="num rd-mono">{bandRange(band)}</span>
        <button
          type="button"
          className="rd-gcard-x"
          aria-label={`Close ${bandLabel(band)}`}
          title="Close (Esc)"
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <GuideLines band={band} policies={policies} retention={retention} />
    </section>
  );
}

/** On a phone with no receiver, where there is no scale: the bands as rows, low to high, each
 * opening what it is beneath it; one at a time, Escape closing it back to its row. */
export function BandRows({
  bands,
  policies,
  retention,
}: {
  bands: Band[];
  policies: Policies;
  retention: Retention | null;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const shut = () => {
    const row = open && document.getElementById(`rd-gl-b-${open}`);
    setOpen(null);
    if (row) row.focus();
  };
  return (
    <section
      className="rd-sv-sec rd-gl"
      aria-labelledby="rd-gl-h"
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          e.stopPropagation();
          shut();
        }
      }}
    >
      <h2 id="rd-gl-h">{IDLE_DIAL}</h2>
      <ul className="rd-sv-rows">
        {[...bands]
          .sort((a, b) => a.start_mhz - b.start_mhz)
          .map((b) => {
            const on = open === b.id;
            return (
              <li key={b.id}>
                <button
                  type="button"
                  id={`rd-gl-b-${b.id}`}
                  className="rd-sv-row rd-gl-row"
                  aria-expanded={on}
                  aria-controls={`rd-gl-${b.id}`}
                  onClick={() => setOpen(on ? null : b.id)}
                >
                  <span className="rd-sv-t">{bandLabel(b)}</span>
                  <span className="rd-sv-s num">{bandRange(b)}</span>
                  <Icon name="right" size={16} className="rd-gl-chev" aria-hidden="true" />
                </button>
                {on && (
                  <div className="rd-gl-body" id={`rd-gl-${b.id}`}>
                    <GuideLines band={b} policies={policies} retention={retention} />
                  </div>
                )}
              </li>
            );
          })}
      </ul>
    </section>
  );
}

/** Under "At X MHz" on a phone with receivers: the same, for that frequency's band, folded. */
export function BandFold({
  band,
  policies,
  retention,
}: {
  band: Band;
  policies: Policies;
  retention: Retention | null;
}) {
  return (
    <Fold id="radio.at.guide" summary={`About ${bandLabel(band)}`} className="rd-gfold">
      <GuideLines band={band} policies={policies} retention={retention} />
    </Fold>
  );
}
