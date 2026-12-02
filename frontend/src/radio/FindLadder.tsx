// A find's identification ladder on the right (docs/RADIO.md#how-far-a-find-is-identified): its
// status, what to try when it is unknown, and its four rungs, each as the server says it or why it
// waits; and the other finds lately. Every word about a signal is the server's: the page only
// draws them, the same for every kind of radio (no colour, highlight or reward on any).

import { type Ladder, type Lately } from "./marks";

/** The status chip, what to try under it, and the four numbered rungs; a rung that waits is
 * greyed, in its own words. */
export function LadderRows({ lad }: { lad: Ladder }) {
  return (
    <>
      <p className="rd-idst-p">
        <span className="rd-idst">{lad.status.words}</span>
      </p>
      {lad.status.try && <p className="rd-hint rd-idtry">{lad.status.try}</p>}
      <ol className="rd-ladder" aria-label="How far it is identified">
        {lad.rungs.map((r) => (
          <li key={r.n} className={r.waits ? "waits" : undefined} data-n={r.n}>
            <b>{r.name}</b>
            <span>{r.says ?? r.waits?.words}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

/** "Other finds lately": a click shows that find here; nothing moves, nothing plays. */
export function OtherFinds({
  items,
  onShow,
}: {
  items: readonly Lately[];
  onShow: (id: number, mhz: number) => void;
}) {
  if (!items.length) return null;
  return (
    <section className="rd-block rd-others">
      <h3 className="rd-h3">Other finds lately</h3>
      <ul>
        {items.map((x) => (
          <li key={x.id}>
            <button type="button" className="rd-link" onClick={() => onShow(x.id, x.mhz)}>
              <span className="num rd-mono">{x.f}</span>
              {x.words && <> {x.words}</>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
