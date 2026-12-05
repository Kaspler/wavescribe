// Along the way: the small firsts Wavescribe noted by itself, at home in Earlier (they were under My setup):
// what happened along the way, beside what was said. Its words are the server's.
import { useEffect, useState } from "react";
import { v1 } from "../../lib/http";
import { day, isoTime } from "../../lib/time";
import { type Achievement, achievementsFrom } from "./achievements";
import "./achievements.css";

/** The small firsts Wavescribe noted by itself, in the server's order and words: when for the
 * ones reached, what it takes for the others. Radio's receivers' row counts the firsts reached
 * ("5 of 11"); nothing more: no points, nothing ranked, no nudge. An answer it can't read (a
 * server without them answers 404) leaves the section out. */
export function Achievements() {
  const [list, setList] = useState<Achievement[] | null>(null);
  useEffect(() => {
    let live = true;
    v1("GET", "/api/v1/radio/achievements").then(
      (a) => {
        if (live) setList(achievementsFrom(a));
      },
      () => {
        if (live) setList(null);
      },
    );
    return () => {
      live = false;
    };
  }, []);
  if (!list) return null;
  return (
    <section className="su-ach" aria-labelledby="su-ach-h">
      <h3 className="su-ach-h" id="su-ach-h">
        Along the way
      </h3>
      <p className="m-hint">Small things that happened along the way.</p>
      <ul className="su-ach-list">
        {list.map((a) => (
          <li key={a.id} className={a.reached_at != null ? "su-ach-t is-reached" : "su-ach-t"}>
            <span className="su-ach-title">{a.title}</span>
            {a.reached_at != null ? (
              <span className="su-ach-when">
                <svg
                  className="su-medal"
                  viewBox="0 0 12 14"
                  width="11"
                  height="13"
                  aria-hidden="true"
                >
                  <path
                    d="M3.2 0.8h2.1l1 2.6 1-2.6h2.1L7.8 5.2H4.2z"
                    fill="currentColor"
                    opacity=".55"
                  />
                  <circle cx="6" cy="9" r="4" fill="currentColor" />
                </svg>
                <span className="sr-only">Reached </span>
                <time dateTime={isoTime(a.reached_at)}>{day(a.reached_at)}</time>
              </span>
            ) : (
              <span className="su-ach-takes">
                <span className="sr-only">Not yet: </span>
                {a.takes}
              </span>
            )}
          </li>
        ))}
      </ul>
      <p className="m-hint su-ach-foot">
        Once something happens it stays here, even after old text is deleted.
      </p>
    </section>
  );
}
