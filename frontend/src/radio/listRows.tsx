// The simple list's rows (List.tsx): a row of its own for each thing, its words on it (nothing on
// hover), a link onwards or one thing to do with it; and a section, headed, holding them.
import { Icon } from "../components/Icon";
import { ActButton } from "../components/ui";

export interface Row {
  key: string;
  title: string;
  lamp?: "on" | "wait" | "off";
  line?: string;
  sub?: string;
  href?: string;
  /** A way onwards under a row that isn't a link itself. */
  link?: { href: string; text: string };
  /** What can be done to it there, with its name for a screen reader (a stop, unless said). */
  act?: { text: string; label: string; run: () => Promise<unknown>; stop?: boolean };
  /** A row that opens (a receiver's, to its close-up on a phone): whether it is open, the way to
   * open or shut it, and what shows under it while it is open. */
  open?: { on: boolean; toggle: () => void; body: React.ReactNode };
}

export function Rows({ rows, empty }: { rows: Row[]; empty: string }) {
  if (!rows.length) return <p className="rd-sv-empty">{empty}</p>;
  return (
    <ul className="rd-sv-rows">
      {rows.map((r) => {
        const words = (
          <>
            <span className="rd-sv-t">{r.title}</span>
            {r.line && (
              <span className="rd-sv-l">
                {r.lamp && <i className={`rd-dot ${r.lamp}`} aria-hidden="true" />}
                {r.line}
              </span>
            )}
            {r.sub && <span className="rd-sv-s">{r.sub}</span>}
          </>
        );
        const acts = (r.link || r.act) && !r.href && (
          <span className="rd-sv-acts">
            {r.link && (
              <a className="rd-link rd-sv-a" href={r.link.href}>
                {r.link.text}
              </a>
            )}
            {r.act && (
              <ActButton
                size="sm"
                variant="secondary"
                icon={r.act.stop === false ? undefined : "stop"}
                aria-label={r.act.label}
                run={r.act.run}
              >
                {r.act.text}
              </ActButton>
            )}
          </span>
        );
        if (r.open)
          return (
            <li key={r.key}>
              <button
                type="button"
                className="rd-sv-row rd-sv-open"
                aria-expanded={r.open.on}
                onClick={r.open.toggle}
              >
                {words}
                <Icon name={r.open.on ? "up" : "down"} size={16} aria-hidden="true" />
              </button>
              {acts}
              {r.open.on && r.open.body}
            </li>
          );
        return (
          <li key={r.key}>
            {r.href ? (
              <a className="rd-sv-row" href={r.href}>
                {words}
              </a>
            ) : (
              <div className="rd-sv-row">
                {words}
                {acts}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export const Section = ({
  title,
  count,
  children,
  id,
}: {
  title: string;
  count?: number;
  children: React.ReactNode;
  id?: string;
}) => (
  <section className="rd-sv-sec" aria-label={title} id={id}>
    <h2>
      {title}
      {count != null && <span className="num rd-cnt">{count}</span>}
    </h2>
    {children}
  </section>
);
