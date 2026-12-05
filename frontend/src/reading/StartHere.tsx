// A stopped station's two buttons in its column's head, on the page that can start it: Hear it
// (started and played, not written down) where its sound can be played, and Start.
import { Button } from "../components/ui";
import { startAndPlay } from "../lib/audio";
import { playsSound } from "../lib/inputs";
import { pressStart } from "../lib/live";
import type { Station } from "../lib/types";
import { ready, whenReady } from "./ready";
import { T } from "./strings";

export function StartHere({ st }: { st: Station }) {
  return (
    <>
      {playsSound(st) && (
        <Button
          size="sm"
          variant="ghost"
          icon="speaker"
          aria-disabled={!ready() || undefined}
          onClick={whenReady(() => startAndPlay(st.id))}
          title={ready() ? T.startAndListenHint : T.stillStarting}
        >
          {T.listen}
        </Button>
      )}
      <Button
        size="sm"
        variant="primary"
        icon="power"
        aria-disabled={!ready() || undefined}
        title={ready() ? undefined : T.stillStarting}
        onClick={whenReady(() => pressStart(st.id))}
      >
        {T.start}
      </Button>
    </>
  );
}
