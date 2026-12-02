// Settings (#/settings/<page>): a list of pages on the left (wrapping rows of tabs on phones).
// Offered only on the Wavescribe machine itself, except Settings → Display, which every device has.
import { useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "../components/Icon";
import { Advanced, Button, cx } from "../components/ui";
import { S, paused, setPaused } from "../lib/live";
import { V } from "../lib/view";
import { T } from "../reading/strings";
import { loadModelLangs } from "./api";
import { useTopics } from "../lib/store";
import { AlertRules } from "./AlertRules";
import { FeedApi } from "./FeedApi";
import { Models } from "./Models";
import { Outputs } from "./Outputs";
import { RadioKept } from "./Radio";
import { ForgetHeard } from "./ForgetHeard";
import { DisplayPage } from "../shell/DisplayPage";
import { HomeLanguage } from "./home";
import { Status, Storage } from "./Status";
import { RemoveWavescribe } from "./Remove";
import { About } from "./About";
import { FirstVisit } from "../help/FirstVisit";
import "./manage.css";

type Page = [id: string, label: string, icon: IconName, body: () => React.ReactNode];

/** Settings' pages, the most used first; it opens on its first. */
const SETTINGS: { label: string; pages: Page[] } = {
  label: "Settings",
  pages: [
    ["alerts", "Alerts", "bell", () => <AlertRules />],
    ["languages", "Languages", "languages", () => <Models before={<HomeLanguage />} />],
    ["display", "Display", "eye", () => <DisplayPage />],
    [
      "storage",
      "Storage and privacy",
      "storage",
      () => (
        <>
          <Storage />
          <RadioKept />
          <ForgetHeard />
          <RemoveWavescribe />
        </>
      ),
    ],
    [
      "connections",
      "Connections",
      "send",
      () => (
        <>
          <Outputs />
          <Advanced id="connections" label="For other programs">
            <FeedApi />
          </Advanced>
        </>
      ),
    ],
    ["health", "Health", "pulse", () => <Status />],
    ["about", "About", "info", () => <About />],
  ],
};

/** Another device has Settings → Display only: how the page looks there is its own. */
const ELSEWHERE: { label: string; pages: Page[] } = {
  label: "Settings",
  pages: SETTINGS.pages.filter(([id]) => id === "display"),
};

/** Settings, its one area (`area`, as the router names it). */
export default function Manage({ page }: { area: "settings"; page: string }) {
  useTopics("langs", "narrow", "state");
  useEffect(() => {
    if (S.manage) loadModelLangs();
  }, []);
  const a = S.manage ? SETTINGS : ELSEWHERE;
  const current = a.pages.find(([id]) => id === page) || a.pages[0];
  const single = a.pages.length === 1;
  const body = useRef<HTMLElement>(null);
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    body.current?.scrollTo(0, 0);
    // A new page starts at its top for the keyboard and screen readers too, not on the link left behind.
    body.current?.focus({ preventScroll: true });
    // A short window at a large text size scrolls the list: keep the current page in view.
    nav.current
      ?.querySelector("[aria-current]")
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
    document.title = single ? `${a.label} · Wavescribe` : `${current[1]} · ${a.label} · Wavescribe`;
    return () => {
      document.title = "Wavescribe";
    };
  }, [current, a, single]);
  return (
    <div className={cx("manage", single && "is-single")}>
      {!single && (
        <nav ref={nav} className="m-nav" aria-labelledby="m-nav-h">
          <h2 id="m-nav-h" className="m-nav-h">
            {a.label}
          </h2>
          <ul>
            {a.pages.map(([id, label, icon]) => (
              <li key={id}>
                <a
                  href={`#/settings/${id}`}
                  aria-current={id === current[0] ? "page" : undefined}
                  className={cx(id === current[0] && "is-current")}
                >
                  <Icon name={icon} />
                  {label}
                </a>
              </li>
            ))}
          </ul>
          {V.narrow && <PauseRow />}
          <p className="m-nav-note">{T.byMachine}</p>
          <a className="m-nav-foot" href="/licenses.txt" target="_blank" rel="noopener">
            Licences of the page's parts
          </a>
        </nav>
      )}
      <main ref={body} className="m-body" id="main" tabIndex={-1} aria-labelledby="m-title">
        <div className="m-page">
          <h2 className="m-title" id="m-title">
            {current[1]}
          </h2>
          <FirstVisit screen={current[0]} />
          {current[3]()}
          {S.manage && (
            <p className="m-page-foot">
              {T.byMachine}{" "}
              <a href="/licenses.txt" target="_blank" rel="noopener">
                Licences of the page's parts
              </a>
            </p>
          )}
        </div>
      </main>
    </div>
  );
}

/** Phones: Pause listening, labelled, under Settings rather than among the header's icons. */
function PauseRow() {
  useTopics("status");
  const [busy, setBusy] = useState(false);
  // While paused, the strip under the header has Resume.
  if (paused()) return null;
  const press = async () => {
    setBusy(true);
    await setPaused(true);
    setBusy(false);
  };
  return (
    <div className="m-pause">
      <Button size="sm" variant="secondary" icon="pause" busy={busy} onClick={press}>
        {T.pause}
      </Button>
      <span>Stops every station and receiver until you resume.</span>
    </div>
  );
}
