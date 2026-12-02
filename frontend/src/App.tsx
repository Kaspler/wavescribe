import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { wanted } from "./lib/auth";
import { S, loadState, paused, running, setNotice, setPaused, switchOnAndStart } from "./lib/live";
import { visible } from "./lib/prefs";
import { MAX_COLS, go, movedHash, parse, setCols, useHash } from "./lib/router";
import { Earlier } from "./shell/Earlier";
import { PlaceBar, type Place } from "./shell/places";
import { ReadBar } from "./shell/ReadBar";
import { useTopics } from "./lib/store";
import { hm } from "./lib/time";
import { V, railShown, toggleRail } from "./lib/view";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Icon } from "./components/Icon";
import { Button, Kbd, Toasts } from "./components/ui";
import { AlertAnnouncer, AlertsRail, openAlert } from "./reading/Alerts";
import { NowPlaying } from "./components/NowPlaying";
import { installShellHooks } from "./lib/stopSound";
import { Header, readHref } from "./reading/Header";
import { Rack } from "./reading/Rack";
import { Reading } from "./reading/Reading";
import { T } from "./reading/strings";
import { TokenGate } from "./reading/TokenGate";
import { retrying } from "./lib/retry";
import { TS, loadTerms, screen } from "./terms/state";
import { TermsAsk, TermsBanner } from "./terms/TermsAsk";
import { JS, loadJourney } from "./journey/state";
import { comesFirst } from "./journey/words";

const Manage = lazy(retrying(() => import("./manage/Manage")));
const Radio = lazy(retrying(() => import("./radio/Screen")));
const MySetup = lazy(retrying(() => import("./radio/setup/MySetup")));
const InternetPage = lazy(
  retrying(() => import("./shell/InternetPage").then((m) => ({ default: m.InternetPage }))),
);
const Help = lazy(retrying(() => import("./help/Help")));
const TermsPage = lazy(retrying(() => import("./terms/TermsPage")));
const Journey = lazy(retrying(() => import("./journey/Journey")));

export function App() {
  // What the Mac app's menus call in the page (window.wavescribe.stopSound).
  useEffect(installShellHooks, []);
  useTopics("prefs", "narrow", "state", "auth", "terms", "journey");
  useEffect(() => {
    loadTerms();
    loadJourney();
  }, []);
  const hash = useHash();
  const route = parse(hash);
  useEffect(() => {
    const moved = movedHash(hash);
    if (moved) location.replace(moved); // an old link: the address follows to the new page
  }, [hash]);
  // A link to an alert, once the page knows its stations.
  const alertId = route.kind === "alert" ? route.id : null;
  useEffect(() => {
    if (alertId != null && S.loaded) openAlert(alertId);
  }, [alertId, S.loaded]);
  // Internet and Settings answer only on the Wavescribe machine; elsewhere they read as the start.
  // Settings → Display is every device's.
  const elsewhere = route.kind === "settings" || route.kind === "internet";
  const area = route.kind === "settings" && (S.manage || route.page === "display") ? route : null;
  const internet = route.kind === "internet" && S.manage ? route : null;
  // Back from Settings: what was changed there (a rule, a language) is in what the page loads.
  const was = useRef(area?.kind);
  useEffect(() => {
    if (was.current === "settings" && !area) loadState().catch(() => {});
    was.current = area?.kind;
  }, [area?.kind]);
  const [keys, setKeys] = useState(false);
  // The Radio page and My setup, which opens from it: Radio is where the header says you are.
  const radio = route.kind === "radio" || route.kind === "setup";
  // #/radio/look (Look around), #/radio/caught (its panel on Caught) and #/radio/events (its map
  // on Events, Caught's map) are Radio's own.
  // Help, the guides, reads on every device; it is none of the places.
  const help = route.kind === "help" ? route : null;
  const terms = route.kind === "terms";
  const read = !area && !internet && !radio && !help && !terms;
  const here: Place | "settings" | null = read
    ? "read"
    : radio
      ? "radio"
      : internet
        ? "internet"
        : area?.kind === "settings"
          ? "settings"
          : null;
  useShortcuts(!read, setKeys);
  // With no station yet there is no alert to show: the first-run question has the width, as the
  // header keeps the bell unseen (Header.tsx).
  const rail = read && S.stations.length > 0 && railShown();
  const docked = rail && V.wide;
  // Read · Earlier: the stations named, else those this device shows.
  const earlierIds =
    route.kind === "earlier"
      ? route.ids.length
        ? route.ids
        : S.stations
            .filter((s) => visible(s.id))
            .map((s) => s.id)
            .slice(0, 8)
      : [];
  const places = S.manage && V.narrow && !wanted();
  // While nothing is accepted, the terms come first and stand alone; Skip for now opens the app,
  // where whatever waits for them asks in its own place (TermsAsk).
  const first = wanted() ? null : screen();
  if (first) {
    return (
      <div className="app">
        <ErrorBoundary what="terms of use">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <TermsPage mode={first} />
          </Suspense>
        </ErrorBoundary>
        <Toasts />
      </div>
    );
  }
  // Then the first run's journey, while it isn't finished and nothing is in use yet (a home with a
  // station or a model opens as it always did); #/start opens it again. It stands alone too. What
  // waits for the terms asks in it as everywhere (TermsAsk); the terms read from it open over it,
  // the journey kept as the person left it (its page, their ticks) to come back to once they're accepted.
  const fromJourney = terms && TS.back === "#/start";
  const journey =
    !wanted() && (route.kind === "start" || fromJourney || (!JS.left && comesFirst(JS.view)));
  if (journey) {
    return (
      <div className="app">
        <ErrorBoundary what="first run">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <div hidden={terms}>
              <Journey />
            </div>
          </Suspense>
        </ErrorBoundary>
        {terms && (
          <ErrorBoundary what="terms of use">
            <Suspense
              fallback={
                <main className="manage-loading" id="main" tabIndex={-1}>
                  Loading…
                </main>
              }
            >
              <TermsPage mode="read" />
            </Suspense>
          </ErrorBoundary>
        )}
        <TermsAsk />
        <Toasts />
      </div>
    );
  }
  return (
    <div
      className={`app${read ? "" : " is-manage"}${docked ? " has-rail" : ""}${places ? " has-places" : ""}`}
    >
      <a className="skip" href="#main" onClick={skipToMain}>
        {read ? "Skip to the text" : "Skip to the page"}
      </a>
      {/* Each part fails on its own: a broken header, station list or alerts panel shows its own
          notice and leaves the rest of the page working. */}
      <ErrorBoundary what="header">
        <Header here={here} />
      </ErrorBoundary>
      {!wanted() && <Paused />}
      {!wanted() && <TermsBanner />}
      {wanted() ? <TokenGate /> : <Notice />}
      {wanted() ? null : terms ? (
        <ErrorBoundary what="terms of use">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <TermsPage mode="read" />
          </Suspense>
        </ErrorBoundary>
      ) : help ? (
        <ErrorBoundary what="Help">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <Help guide={help.guide} section={help.section} />
          </Suspense>
        </ErrorBoundary>
      ) : route.kind === "setup" ? (
        <ErrorBoundary what="My setup">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <MySetup />
          </Suspense>
        </ErrorBoundary>
      ) : route.kind === "radio" ? (
        <ErrorBoundary what="Radio page">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <Radio canControl={S.canControl} />
          </Suspense>
        </ErrorBoundary>
      ) : internet ? (
        <ErrorBoundary what="Internet page">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <main className="inet-page" id="main" tabIndex={-1}>
              <InternetPage
                sub={internet.link ? "link" : ""}
                onSub={(sub) => go(sub ? "#/internet/link" : "#/internet")}
              />
            </main>
          </Suspense>
        </ErrorBoundary>
      ) : area ? (
        <ErrorBoundary what="settings">
          <Suspense
            fallback={
              <main className="manage-loading" id="main" tabIndex={-1}>
                Loading…
              </main>
            }
          >
            <Manage area="settings" page={area.page} />
          </Suspense>
        </ErrorBoundary>
      ) : (
        <>
          {/* Read's own bar: Live or Earlier, search or ask, Summary, Aa. */}
          <ErrorBoundary what="Read's bar">
            <ReadBar
              when={route.kind === "earlier" ? "earlier" : "live"}
              onWhen={(w) =>
                go(
                  w === "earlier"
                    ? route.kind === "cols"
                      ? `#/earlier/${route.ids.join(",")}`
                      : "#/earlier"
                    : route.kind === "earlier" && route.ids.length
                      ? `#/s/${route.ids.join(",")}`
                      : "#/",
                )
              }
            />
          </ErrorBoundary>
          <div className={`work${V.narrow ? "" : " has-rack"}`}>
            {!V.narrow && (
              <ErrorBoundary what="station list">
                <Rack />
              </ErrorBoundary>
            )}
            <ErrorBoundary what="reading view">
              {route.kind === "earlier" ? (
                <main className="reading earlier-main" id="main" tabIndex={-1}>
                  <Earlier ids={earlierIds} />
                </main>
              ) : (
                <Reading route={elsewhere || route.kind === "alert" ? { kind: "live" } : route} />
              )}
            </ErrorBoundary>
            {rail && (
              <ErrorBoundary what="alerts panel">
                <AlertsRail overlay={!docked} />
              </ErrorBoundary>
            )}
          </div>
        </>
      )}
      {/* What plays, at the foot of every page while something does (it replaces the header's
          chip); the page above keeps flex: 1 and the bar its own height. */}
      <ErrorBoundary what="Now playing">
        <NowPlaying />
      </ErrorBoundary>
      {/* A phone's places, under what plays: on the Wavescribe machine only (another device reads). */}
      {places && (
        <PlaceBar
          here={here === "settings" ? null : here}
          readHref={here === "read" ? "#/" : readHref()}
        />
      )}
      {keys && <Shortcuts onClose={() => setKeys(false)} />}
      <AlertAnnouncer />
      {!wanted() && <TermsAsk />}
      <Toasts />
    </div>
  );
}

/** The hash is the router's: following "#main" would leave the current view. */
function skipToMain(e: React.MouseEvent) {
  e.preventDefault();
  document.getElementById("main")?.focus();
}

/** While all listening is paused: said once, plainly, under the header on every page, with Resume
 * on this machine. What was said stays readable meanwhile. */
function Paused() {
  useTopics("status", "narrow");
  const [busy, setBusy] = useState(false);
  if (!paused()) return null;
  const since = S.status?.paused_since;
  const resume = async () => {
    setBusy(true);
    await setPaused(false);
    setBusy(false);
  };
  return (
    <div className="notice is-paused" role="status">
      <Icon name="pause" />
      <span>
        {V.narrow ? T.pausedPhone(since ? hm(since) : null) : T.paused(since ? hm(since) : null)}
      </span>
      {S.manage && (
        <Button
          size="sm"
          variant="secondary"
          icon="play"
          busy={busy}
          onClick={resume}
          title={T.resumeHint}
        >
          {T.resumeListening}
        </Button>
      )}
    </div>
  );
}

function Notice() {
  useTopics("notice", "conn");
  const lost = S.conn === "reconnecting" || S.conn === "blocked";
  const text = S.conn === "blocked" ? T.tooManyTabs : lost ? T.connectionLost : S.notice;
  const off = lost ? null : S.switchOn;
  if (!text) return null;
  return (
    <div className={`notice${lost ? " is-lost" : ""}`} role="status">
      <Icon name={S.conn === "reconnecting" ? "refresh" : "info"} />
      <span>{text}</span>
      {off && S.manage && (
        <Button size="sm" variant="secondary" icon="power" onClick={() => switchOnAndStart(off)}>
          {T.switchOn}
        </Button>
      )}
      {!lost && (
        <Button
          size="sm"
          variant="ghost"
          icon="close"
          aria-label="Dismiss"
          onClick={() => setNotice("")}
        />
      )}
    </div>
  );
}

/** 1–9 read a station · Shift+1–9 add or take away its column · 0 all live · / search · A alerts ·
 * Esc back · ? this list */
function useShortcuts(managing: boolean, setKeys: (v: boolean) => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // a key the listening bar took (Escape stops what plays first) isn't back as well
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, select, [contenteditable], [role=dialog], [role=menu]"))
        return;
      if (e.key === "?") {
        setKeys(true);
        return;
      }
      if (e.key === "Escape") {
        // once every listener has had it: a later one may take it first (Now playing stops)
        setTimeout(() => {
          if (e.defaultPrevented) return;
          if (railShown() && !V.wide) return toggleRail(false);
          const r = parse(location.hash);
          if (r.kind !== "live" && r.kind !== "cols") go("#/");
        });
        return;
      }
      if (managing) return;
      // e.code, not e.key: Shift+1 types "!" on most layouts, and some layouts need Shift for digits
      const digit = /^(?:Digit|Numpad)([0-9])$/.exec(e.code)?.[1];
      if (digit === "0") go("#/");
      else if (digit) {
        const on = S.stations.filter((s) => visible(s.id) && running(s.id));
        const st = on[Number(digit) - 1];
        if (!st) return;
        if (!e.shiftKey || V.narrow) setCols([st.id]);
        else
          setCols(
            V.shown.includes(st.id)
              ? V.shown.filter((x) => x !== st.id)
              : [...V.shown, st.id].slice(-MAX_COLS),
          );
      } else if (e.key === "a" || e.key === "A") toggleRail();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [managing, setKeys]);
}

function Shortcuts({ onClose }: { onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null; // focus goes back there on close
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "?") {
        e.preventDefault();
        close.current();
        return;
      }
      if (e.key !== "Tab" || !box.current) return;
      // A modal keeps Tab inside itself.
      const f = [
        ...box.current.querySelectorAll<HTMLElement>(
          "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])",
        ),
      ];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? (i <= 0 ? f.length - 1 : i - 1) : (i + 1) % f.length;
      e.preventDefault();
      f[next].focus();
    };
    addEventListener("keydown", onKey);
    return () => {
      removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, []); // once per opening: a re-render mustn't hand focus back early
  const rows: [React.ReactNode, string][] = [
    [<Kbd>/</Kbd>, "Search or ask"],
    [
      <>
        <Kbd>1</Kbd>–<Kbd>9</Kbd>
      </>,
      "Read a live station, in the list's order",
    ],
    [
      <>
        <Kbd>⇧</Kbd>
        <Kbd>1</Kbd>–<Kbd>9</Kbd>
      </>,
      "Add it as a further column, or take its column away",
    ],
    [<Kbd>0</Kbd>, "All live stations"],
    [<Kbd>A</Kbd>, "Show or hide the alerts"],
    [<Kbd>Esc</Kbd>, "Close the alerts, search, Ask or Settings"],
    [<Kbd>?</Kbd>, "This list"],
  ];
  // Radio's map: a receiver's window with the focus (radio/Map.tsx), Go to (radio/GoToField.tsx),
  // what you hear (components/NowPlaying.tsx) and the zoom (radio/Map.tsx).
  const map: [React.ReactNode, string][] = [
    [
      <>
        <Kbd>↑</Kbd> <Kbd>↓</Kbd>
      </>,
      "Move the receiver whose window has the focus, half a window",
    ],
    [
      <>
        <Kbd>PgUp</Kbd> <Kbd>PgDn</Kbd>
      </>,
      "Move it band by band",
    ],
    [
      <>
        <Kbd>1</Kbd>–<Kbd>9</Kbd>
      </>,
      "Go to a frequency, starting with that digit",
    ],
    [
      <>
        <Kbd>↑</Kbd> <Kbd>↓</Kbd>
      </>,
      "Move what you hear, while something plays; Shift for ten steps",
    ],
    [
      <>
        <Kbd>Esc</Kbd> <Kbd>⌘</Kbd>
        <Kbd>.</Kbd>
      </>,
      "Stop what you hear",
    ],
    [
      <>
        <Kbd>+</Kbd> <Kbd>−</Kbd>
      </>,
      "Zoom the scale in or out",
    ],
    [<Kbd>0</Kbd>, "The whole scale"],
  ];
  // Radio takes these while a frequency is heard by hand, in Selected's Details (radio/HearDetails.tsx).
  const tuning: [React.ReactNode, string][] = [
    [<Kbd>→</Kbd>, "Step the frequency up"],
    [<Kbd>←</Kbd>, "Step it down"],
    [
      <>
        <Kbd>⇧</Kbd> with them
      </>,
      "Ten steps at once",
    ],
    [
      <>
        <Kbd>⌥</Kbd> with them
      </>,
      "The next signal that way",
    ],
  ];
  return (
    <div className="scrim" onPointerDown={onClose}>
      <div
        ref={box}
        className="pop keys"
        role="dialog"
        aria-modal="true"
        aria-labelledby="keys-h"
        onPointerDown={(e) => e.stopPropagation()}
      >
        <h2 id="keys-h">{T.shortcuts}</h2>
        <dl>
          {rows.map(([k, v], i) => (
            <div key={i}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <h3>Radio, on the map</h3>
        <dl>
          {map.map(([k, v], i) => (
            <div key={i}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <h3>Radio, hearing by hand</h3>
        <dl>
          {tuning.map(([k, v], i) => (
            <div key={i}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <Button variant="secondary" size="sm" onClick={onClose} autoFocus>
          Close
        </Button>
      </div>
    </div>
  );
}
