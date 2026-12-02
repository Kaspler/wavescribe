// The shell's frame: the three places (Read, Radio, Internet) in the header and, on a phone, in a
// bar at the foot; the lamp's menu (how listening goes, Pause listening, Health); Add a station,
// which asks whether it comes from the internet or from the radio.
import { useRef, useState } from "react";
import { S, paused, running, setPaused } from "../lib/live";
import { useTopics } from "../lib/store";
import { Icon, type IconName } from "../components/Icon";
import { Button, cx, useDismiss } from "../components/ui";
import { T } from "../reading/strings";
import "./shell.css";

/** Where the page is: one of the three places, or none of them (Settings). */
export type Place = "read" | "radio" | "internet";

const PLACES: [Place, string, IconName, string | undefined][] = [
  ["read", T.read, "columns", undefined],
  ["radio", T.radio, "antenna", T.radioHint],
  ["internet", T.internet, "globe", T.internetHint],
];

const hrefOf = (p: Place, readHref: string) => (p === "read" ? readHref : `#/${p}`);

/** The header's places. `readHref`: Read goes back to what was being read. */
export function PlaceLinks({ here, readHref }: { here: Place | null; readHref: string }) {
  return (
    <nav className="hdr-nav" aria-label={T.places}>
      {PLACES.map(([p, label, , hint]) => (
        <a
          key={p}
          href={hrefOf(p, readHref)}
          aria-current={p === here ? "page" : undefined}
          title={hint}
        >
          {label}
        </a>
      ))}
    </nav>
  );
}

/** A phone's places, at the foot of every page, under what plays. */
export function PlaceBar({ here, readHref }: { here: Place | null; readHref: string }) {
  return (
    <nav className="placebar" aria-label={T.places}>
      {PLACES.map(([p, label, icon]) => (
        <a key={p} href={hrefOf(p, readHref)} aria-current={p === here ? "page" : undefined}>
          <Icon name={icon} />
          <span>{label}</span>
        </a>
      ))}
    </nav>
  );
}

/** The lamp's menu on the Wavescribe machine: how listening goes (`label`, and `lines`, the
 * problem or the delay, when there is one), how many stations run, Pause listening or Resume, and
 * Health. */
export function LampMenu({ label, lines }: { label: string; lines: string[] | null }) {
  useTopics("status", "state");
  const [busy, setBusy] = useState(false);
  const on = paused();
  const n = S.stations.filter((s) => running(s.id)).length;
  const press = async () => {
    setBusy(true);
    await setPaused(!on);
    setBusy(false);
  };
  return (
    <>
      <p className="lamp-head">{label}</p>
      {lines?.map((l) => (
        <p key={l} className="lamp-line">
          {l}
        </p>
      ))}
      {!on && <p className="lamp-line">{T.lampRunning(n)}</p>}
      <div className="lamp-pause">
        <Button
          variant="secondary"
          icon={on ? "play" : "pause"}
          busy={busy}
          onClick={press}
          title={on ? T.resumeHint : T.pauseHint}
        >
          {on ? T.resumeListening : T.pause}
        </Button>
        {!on && <p className="lamp-line">{T.pauseWhat}</p>}
      </div>
      <a className="btn btn-ghost btn-sm" href="#/settings/health">
        <Icon name="pulse" />
        {T.health}
      </a>
    </>
  );
}

/** Add a station: from the internet or from the radio, each opening its place. `up`: the question
 * opens above the button (the rail's foot). */
export function AddStation({
  className,
  up,
  size,
}: {
  className?: string;
  up?: boolean;
  size?: "sm";
}) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useDismiss(open, () => setOpen(false), [btn, pop]);
  const door = (href: string, icon: IconName, title: string, what: string) => (
    <a className="add-door" href={href} onClick={() => setOpen(false)}>
      <Icon name={icon} />
      <span>
        <strong>{title}</strong>
        <span>{what}</span>
      </span>
    </a>
  );
  return (
    <span className="menu-anchor add-anchor">
      <button
        ref={btn}
        type="button"
        className={cx(className, size === "sm" && "btn btn-ghost btn-sm")}
        title={T.addHint}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        <Icon name="plus" />
        {T.addStation}
      </button>
      {open && (
        <div
          ref={pop}
          className={cx("pop", "add-pop", up && "is-up")}
          role="dialog"
          aria-label={T.addFrom}
        >
          <p className="add-q">{T.addFrom}</p>
          {door("#/internet", "globe", T.addInternet, T.addInternetWhat)}
          {door("#/radio", "antenna", T.addRadio, T.addRadioWhat)}
        </div>
      )}
    </span>
  );
}
