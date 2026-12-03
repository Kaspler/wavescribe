// Stop every sound this window plays, from anywhere: for the Mac app's Radio → Stop Sound (⌘.),
// which calls window.wavescribe.stopSound(). It does what the Now playing bar's Stop does: the
// sound (live, a replay, Hear, an internet address), the ear when this window plays it, and an
// address heard before it is kept; then says briefly what stopped. Writing goes on.
import { toast } from "../components/ui";
import { isTrial } from "../components/playingBar";
import { EAR_SOURCE, EAR_STOPPED } from "../radio/ear";
import { v1 } from "./http";
import { emit } from "./store";
import { A, stopAudio } from "./audio";
import { stoppedWords } from "./stopWords";

/** The page's one ear, handed in from where the page is put together (App.tsx). */
export interface StoppableEar {
  stop(): Promise<void>;
}

export function stopEverySound(ear: StoppableEar): string {
  const playing = !!(A.playing || A.waiting);
  const label = A.playing ? A.label : A.waiting?.label || "";
  const theEar = A.playing === EAR_SOURCE || A.waiting?.id === EAR_SOURCE;
  const trial = isTrial(A.playing) ? A.playing : isTrial(A.waiting?.id) ? A.waiting!.id : null;
  stopAudio();
  if (theEar) {
    ear.stop().catch(() => {});
    emit(EAR_STOPPED);
  }
  if (trial) v1("DELETE", "/api/v1/hear/{id}", { params: { id: trial } }).catch(() => {});
  const said = stoppedWords(playing, label);
  toast(said);
  return said;
}

/** What the Mac app's menus call in the page: window.wavescribe.stopSound(). */
export function installShellHooks(ear: StoppableEar) {
  const w = window as unknown as { wavescribe?: Record<string, unknown> };
  w.wavescribe = { ...(w.wavescribe || {}), stopSound: () => stopEverySound(ear) };
}
