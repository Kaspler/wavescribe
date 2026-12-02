// Stop every sound this window plays, from anywhere: for the Mac app's Radio → Stop Sound (⌘.),
// which calls window.wavescribe.stopSound(). It does what the Now playing bar's Stop does: the
// sound (live, a replay, Hear, an internet address), the ear when this window plays it, and an
// address heard before it is kept; then says briefly what stopped. Writing goes on.
import { toast } from "../components/ui";
import { isTrial } from "../components/playingBar";
import { type Call, EAR_SOURCE, EAR_STOPPED, earClient } from "../radio/ear";
import { emit } from "./store";
import { A, stopAudio } from "./audio";
import { stoppedWords } from "./stopWords";

const call: Call = async (method, path, body) => {
  const headers: Record<string, string> = { "X-Wavescribe": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(`/api/manage${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw Object.assign(new Error(data.error || `${r.status} ${r.statusText}`), {
      status: r.status,
      code: typeof data.code === "string" ? data.code : null,
      data,
    });
  return data;
};
const ear = earClient(call);

export function stopEverySound(): string {
  const playing = !!(A.playing || A.waiting);
  const label = A.playing ? A.label : A.waiting?.label || "";
  const theEar = A.playing === EAR_SOURCE || A.waiting?.id === EAR_SOURCE;
  const trial = isTrial(A.playing) ? A.playing : isTrial(A.waiting?.id) ? A.waiting!.id : null;
  stopAudio();
  if (theEar) {
    ear.stop().catch(() => {});
    emit(EAR_STOPPED);
  }
  if (trial) call("DELETE", `/hear/${encodeURIComponent(trial)}`).catch(() => {});
  const said = stoppedWords(playing, label);
  toast(said);
  return said;
}

/** What the Mac app's menus call in the page: window.wavescribe.stopSound(). */
export function installShellHooks() {
  const w = window as unknown as { wavescribe?: Record<string, unknown> };
  w.wavescribe = { ...(w.wavescribe || {}), stopSound: stopEverySound };
}
