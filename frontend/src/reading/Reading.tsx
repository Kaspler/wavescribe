// The reading area: transcript columns, or search results, or Ask; on phones the station list;
// with no station at all, the first screen. A summary opens beside the columns, at their left
// (on phones it is a page of its own).
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { readable } from "../lib/caught";
import { S, running } from "../lib/live";
import { P, visible } from "../lib/prefs";
import { MAX_COLS, type Route } from "../lib/router";
import { useTopics } from "../lib/store";
import { V, setShown } from "../lib/view";
import { Column } from "./Column";
import { Ask } from "./Ask";
import { firstScreen } from "./firstChoices";
import { FirstRun } from "./FirstRun";
import { FirstScreen } from "./FirstScreen";
import { Search } from "./Search";
import { FocusedAlert } from "./Alerts";
import { PhoneList, StationStrip } from "./PhoneList";
import { noteRunning, readLive } from "./pause";
import { NoneRunning } from "./Rack";
import { T } from "./strings";
import { SummaryPanel } from "./Summary";
import { Sm } from "./summaries";
import { cx } from "../components/ui";
import { FirstVisit } from "../help/FirstVisit";

/** How many columns fit: each needs about 22 em of transcript text plus its margin, so larger
 * text means fewer, still readable, columns. Beside a summary 18 em will do, so that opening one
 * usually leaves the columns being read where they were. */
function useFit(ref: React.RefObject<HTMLElement | null>, beside: boolean) {
  const [fit, setFit] = useState(2);
  useTopics("prefs");
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const read =
        parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--read")) || 17;
      setFit(
        Math.max(
          1,
          Math.min(MAX_COLS, Math.floor(el.clientWidth / (read * (beside ? 18 : 22) + 64))),
        ),
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref, P.size, beside]);
  return fit;
}

export function Reading({ route }: { route: Route }) {
  useTopics("state", "status", "prefs", "narrow", "summary", "focus");
  // Beside the columns, a summary's own link is All live with the summary open.
  const alone = route.kind === "summary" && V.narrow;
  const allLive = route.kind === "live" || (route.kind === "summary" && !V.narrow);
  // Its own link opens it even before anything was asked: then it offers the choice.
  const beside =
    !V.narrow &&
    (route.kind === "summary" || (!!Sm.job && Sm.open)) &&
    (allLive || route.kind === "cols");
  const area = useRef<HTMLDivElement>(null);
  const fit = useFit(area, beside);
  // All live shows what fits at a readable width, and says so when that isn't every station;
  // "Show all" lays every one out side by side, to scroll across.
  const [all, setAll] = useState(false);
  // While paused, the stations that start again on resume stay here, to read back.
  noteRunning();
  const live = S.stations.filter((s) => visible(s.id) && readLive(s.id)).map((s) => s.id);
  const more = allLive && !V.narrow && live.length > fit;

  let ids: string[] = [];
  // A station this page has (not "constructor"), or Caught on the air.
  if (route.kind === "cols")
    ids = route.ids.filter((id) => readable(id, (x) => Object.hasOwn(S.byId, x), S.loaded));
  else if (allLive && !V.narrow) ids = all ? live : live.slice(0, fit);
  if (V.narrow) ids = ids.slice(0, 1);

  useEffect(() =>
    setShown((route.kind === "find" && route.q) || route.kind === "ask" || alone ? [] : ids),
  );

  // No station at all on the Wavescribe machine: the ways to a first one, in place of the empty
  // list and of the models banner, which has nothing to ask for yet.
  const first = firstScreen(S);
  // The screen's first-visit note: not over the first screen, which is its own guide.
  const note =
    route.kind === "find"
      ? route.q
        ? "find"
        : null
      : route.kind === "live" ||
          route.kind === "cols" ||
          route.kind === "ask" ||
          route.kind === "summary"
        ? route.kind
        : null;
  let content: React.ReactNode;
  if (route.kind === "find" && route.q) content = <Search q={route.q} />;
  else if (route.kind === "ask") content = <Ask />;
  else if (alone) content = <SummaryPanel phone />;
  else if (first && !ids.length) content = <FirstScreen />;
  else if (V.narrow && !ids.length) content = <PhoneList />;
  else if (!ids.length)
    content = S.loaded ? (
      <p className="reading-empty">
        {S.stations.some((s) => visible(s.id) && readLive(s.id)) ? (
          T.chooseStation
        ) : (
          <NoneRunning off={S.stations.filter((s) => visible(s.id) && !running(s.id)).length} />
        )}
      </p>
    ) : null;
  else
    content = (
      <>
        {V.narrow && <StationStrip current={ids[0]} />}
        {V.narrow && <FocusedAlert station={ids[0]} />}
        {more && (
          <p className="cols-note">
            {all ? T.showingAll(live.length) : T.showingOf(fit, live.length)} ·{" "}
            <button type="button" onClick={() => setAll(!all)}>
              {all ? T.fitScreen : T.showAll}
            </button>
          </p>
        )}
        <div
          className={cx("cols", more && all && "is-all")}
          style={{ "--n": ids.length } as React.CSSProperties}
        >
          {ids.map((id) => (
            <Column key={id} id={id} onlyOne={ids.length === 1 && V.narrow} />
          ))}
        </div>
      </>
    );
  return (
    <main className={cx("reading", beside && "has-sum")} id="main" tabIndex={-1}>
      {beside && <SummaryPanel asked={route.kind === "summary"} />}
      <div ref={area} className="reading-area">
        {route.kind !== "find" && route.kind !== "ask" && !alone && !first && <FirstRun />}
        {note && !(first && !ids.length) && <FirstVisit screen={note} className="fv-strip" />}
        {content}
      </div>
    </main>
  );
}
