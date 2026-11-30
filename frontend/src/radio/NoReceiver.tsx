// Radio with no receiver to show (none.ts says when): what a receiver is, with a picture, what to
// get, what is true now, and the internet's stations meanwhile. A receiver plugged in while it is
// on screen is offered within a few seconds: the radio view the screen already asks for lists it
// (the server lists USB without opening anything), and Find's own one press (UseDongle) puts it to
// work. Nothing in it is an error unless the server says the radio tools couldn't ask USB, or
// can't reach a receiver macOS sees (usb.ts); either way it says nothing to the header's lamp.
import { Fold, LinkButton } from "../components/ui";
import { docUrl } from "../manage/api";
import { ToolSaid, UseDongle } from "../manage/Receivers";
import { pictureMarkup } from "./antennas/Picture";
import type { Dongle } from "./data";
import { type ReactNode, useState } from "react";
import { firstReceiver, INTERNET_HASH, MEANWHILE, NONE_LEAD, NONE_TITLE, type NoneKind, nextStep, noneNote, WHAT_TO_GET } from "./none";
import { NO_USB, type Usb, usbNote } from "./usb";
import { rxName } from "./words";

/** Where this browser keeps that the antenna hint was closed (a convenience: it may forget). */
const CLOSED = "wavescribe.radio.antennaHint";

/** A first receiver, however it was set up: what a newcomer does next with it, where Radio shows
 * it (the panel beside the map, the list's head), until its antenna is chosen or the hint closed. */
export function NextStep({ receivers }: { receivers: readonly { id: string; antenna?: string | null }[] }) {
  const [closed, setClosed] = useState(() => {
    try { return localStorage.getItem(CLOSED) === "1"; } catch { return false; }
  });
  const rx = firstReceiver(receivers);
  if (!rx || closed) return null;
  const n = nextStep(rxName(rx));
  const close = () => {
    setClosed(true);
    try { localStorage.setItem(CLOSED, "1"); } catch { /* closed for this visit only */ }
  };
  return (
    <p className="rd-next">
      {n.text} <a className="rd-link" href={n.href}>{n.link}</a>
      <button type="button" className="rd-next-x" aria-label="Close" title="Close" onClick={close}>×</button>
    </p>
  );
}

/** The receiver's two pictures in the antenna set's manner (antennas/receiver-*.svg): plugged
 * into a laptop with rabbit ears beside it, and held between finger and thumb. */
export type ReceiverScene = "laptop" | "hand";
/** Which goes where: the state's own picture answers "what do I do with it", the one in What to
 * get "how big is it". Swapping them is this line. */
export const PICTURES: { main: ReceiverScene; get: ReceiverScene } = { main: "laptop", get: "hand" };
const SCENES: Record<ReceiverScene, { label: string; big: string; small: string }> = {
  laptop: { label: "A small USB radio receiver plugged into a laptop, its cable running to rabbit ears on the desk", big: "2 74 236 92", small: "0.5 28 95 38" },
  hand: { label: "A small USB radio receiver held between finger and thumb, its antenna cable trailing off", big: "0 68 226 172", small: "0 27 92 69" },
};
/** The picture, framed to what is drawn (the files leave room around it for a card): the big
 * drawing for the state, the small one, with its thicker lines, where it is shown small. */
export function receiverPicture(which: ReceiverScene, small = false): { svg: string; label: string } | null {
  const svg = pictureMarkup(`receiver-${which}`, small), s = SCENES[which];
  return svg ? { svg: svg.replace(/viewBox="[^"]*"/, `viewBox="${small ? s.small : s.big}"`), label: s.label } : null;
}

function Picture({ which, small = false, className }: { which: ReceiverScene; small?: boolean; className: string }) {
  const pic = receiverPicture(which, small);
  return pic && (
    <figure className={`rd-none-pic ${className}`} role="img" aria-label={pic.label}>
      <span className="ap" aria-hidden="true" dangerouslySetInnerHTML={{ __html: pic.svg }} />
    </figure>
  );
}

export function NoneState({ kind, rx = [], waiting = [], dongles = [], tools = true, inApp = false, usb = NO_USB, look, head, list, asked }: {
  kind: NoneKind;
  /** The receivers set up, by letter (none while nothing is). */
  rx?: string[];
  /** The kept stations that wait for one, by name. */
  waiting?: string[];
  /** Receivers on USB that none set up uses yet. */
  dongles?: Dongle[];
  tools?: boolean;
  /** The Mac app started the server: it carries its own tools, so none is ever to install. */
  inApp?: boolean;
  /** What the server says of USB beside them: the listing's failure, what macOS sees. */
  usb?: Usb;
  /** Asks the radio view again. */
  look: () => Promise<unknown>;
  /** A band chosen on the scale (BandGuide.tsx): in place of the picture, the title and the lead;
   * the note under it stays, so a receiver plugged in meanwhile is still offered. */
  head?: ReactNode;
  /** Under the note: the bands, where there is no scale to choose them on (the narrow list). */
  list?: ReactNode;
  /** Above it all: Radio's own note, only when asked for (FirstNotes.tsx AskedNote), since this
   * card already says what a receiver is. */
  asked?: ReactNode;
}) {
  const note = noneNote(kind, rx, waiting, usbNote(usb));
  // one plugged in and not set up, or no way to see one: Find's own words and one press
  const offer = kind === "nothing" && (dongles.length > 0 || !tools);
  return (
    <div className="rd-none">
      {asked}
      {head ?? (
        <>
          <Picture which={PICTURES.main} className="rd-none-main" />
          <h1 className="rd-none-h">{NONE_TITLE}</h1>
          <p className="rd-none-lead">{NONE_LEAD}</p>
        </>
      )}
      <div className="rd-none-note" role="status">
        {offer ? (
          <UseDongle dongles={dongles} tools={tools} inApp={inApp} what="Show it here" look={look}
                     then={async () => { await look(); }} />
        ) : (
          <>
            <p><b>{note.head}</b>{note.rest && ` ${note.rest}`}</p>
            {note.detail && <ToolSaid detail={note.detail} />}
          </>
        )}
      </div>
      {list}
      <Fold id="radio.none.get" summary="What to get" className="rd-none-more">
        <div className="rd-none-get">
          <Picture which={PICTURES.get} small className="rd-none-side" />
          <p>
            {WHAT_TO_GET} The <a className="rd-link" href={docUrl("HARDWARE.md#what-to-buy")}>hardware guide</a> says which
            to buy.
          </p>
        </div>
      </Fold>
      <div className="rd-none-acts">
        {/* one main button: with a receiver plugged in it is Use one, above; then this is the slower way */}
        <LinkButton href="#/radio/setup" variant={offer && tools && dongles.length > 0 ? "secondary" : "primary"} icon="antenna">Set up my radio</LinkButton>
        <LinkButton href={INTERNET_HASH} variant="secondary" icon="globe">{MEANWHILE}</LinkButton>
      </div>
    </div>
  );
}
