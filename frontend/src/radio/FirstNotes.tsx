// Radio's first-visit notes (help/notes.ts says them, lib/firstVisit.ts decides when, the
// designer's FirstVisit shows one): which of Radio's own views shows which. The radio around you
// stands at the top of the panel beside the scale (under the heading in the narrow list) and gives
// way once something is selected; Tuning by hand stands there a visit after it; Caught's and
// Events' at the top of Caught. Look around's and the plan's are under their own headings
// (LookAround.tsx, PlanSheet.tsx), and Choosing an antenna is in My setup (setup/MySetup.tsx).
import { useRef } from "react";
import { FirstVisit } from "../help/FirstVisit";
import { NOTE } from "../lib/firstVisit";
import { useTopics } from "../lib/store";

/** Radio's note for `about` (aboutNote.ts noteOf): Caught's or Events' as it is; The radio around
 * you, and Tuning by hand a visit after it (never beside it), where there is a scale (`tuning`).
 * The radio around you gives way once something is selected (`busy`), counting as Not now. It
 * stands only once nothing has been selected here, or when asked for (the header's ?, Help), so a
 * view that comes to it with something already selected (after a frequency link) never puts it
 * off unseen; asked for with something selected, it stays until it is closed. */
export function RadioNote({ about, busy, tuning = true }: { about: string | null; busy: boolean; tuning?: boolean }) {
  useTopics("notes");
  const free = useRef(false);
  if (about === "radio" && !busy) free.current = true;
  if (about !== "radio") return about ? <FirstVisit key={about} screen={about} /> : null;
  return (
    <>
      {(free.current || NOTE.open === "radio") && <FirstVisit screen="radio" away={busy && free.current} />}
      {tuning && <FirstVisit screen="tuning" />}
    </>
  );
}

/** A note only when asked for (the header's ?, Help's Show its note), where its screen doesn't
 * show it by itself: Radio with no receiver yet, whose own card already says what one is and
 * where the note's buttons aren't there yet. */
export function AskedNote({ screen }: { screen: string }) {
  useTopics("notes");
  return NOTE.open === screen ? <FirstVisit screen={screen} /> : null;
}
