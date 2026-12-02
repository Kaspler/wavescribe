// Radio's first-visit notes (help/notes.ts says them, lib/firstVisit.ts decides when, the
// designer's FirstVisit shows one): which of Radio's own views shows which. The radio around you
// and Tuning by hand open only when asked for (the header's ?, About this screen, Help), at the
// top of the panel beside the scale (under the heading in the narrow list); Caught's and Events'
// stand at the top of Caught by themselves. Look around's and the plan's are under their own headings
// (LookAround.tsx, PlanSheet.tsx), and Choosing an antenna is in My setup (setup/MySetup.tsx).
import { FirstVisit } from "../help/FirstVisit";
import { NOTE } from "../lib/firstVisit";
import { useTopics } from "../lib/store";

/** Radio's note for `about` (aboutNote.ts noteOf): Caught's or Events' as it is, by itself; The
 * radio around you and Tuning by hand (where there is a scale, `tuning`) only when asked for, so
 * the scale's panel stays labels and states. Asked for, a note stays until it is closed. */
export function RadioNote({
  about,
  tuning = true,
}: {
  about: string | null;
  busy?: boolean;
  tuning?: boolean;
}) {
  useTopics("notes");
  if (about !== "radio") return about ? <FirstVisit key={about} screen={about} /> : null;
  return (
    <>
      {NOTE.open === "radio" && <FirstVisit screen="radio" />}
      {tuning && NOTE.open === "tuning" && <FirstVisit screen="tuning" />}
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
