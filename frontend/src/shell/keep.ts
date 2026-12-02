// The one Keep: a station kept from wherever it was found, in one dialog for the whole page.
//   openKeep({ trial: "trial.0a1b2c3d" })              an address heard with Hear it
//   openKeep({ address, name?, language?, hls?, checked? })   an address (checked: played already)
//   openKeep({ follow: { url, station, token?, name, language?, node } })   another Wavescribe's station
//   openKeep({ mark: { mhz, mode, privacy, device, cover?, asks, … } })     a frequency on the air
// The second argument's onKept(station) runs once it is kept. Callers import only this small
// module: the dialog loads and mounts itself at the body the first time it is opened.
import { emit } from "../lib/store";
import type { KeepOptions, KeepSource } from "./keepWords";

export type { KeepFollow, KeepMark, KeepOptions, KeepSource, KeptStation } from "./keepWords";

export interface KeepRequest {
  source: KeepSource;
  opts: KeepOptions;
  /** What had the focus when it opened: it gets it back when the dialog closes. */
  opener: HTMLElement | null;
  /** Each opening's own number, so a new one starts the form afresh. */
  n: number;
}

/** The request the dialog shows; null while it is closed. */
export const K: { req: KeepRequest | null } = { req: null };
let opened = 0;
let mounting: Promise<void> | null = null;

function mount(): Promise<void> {
  mounting ??= Promise.all([import("react"), import("react-dom/client"), import("./KeepDialog")])
    .then(([React, { createRoot }, { KeepHost }]) => {
      const el = document.createElement("div");
      el.id = "keep-host";
      document.body.append(el);
      createRoot(el).render(React.createElement(KeepHost));
    })
    .catch((e) => {
      mounting = null;
      throw e;
    });
  return mounting;
}

/** Opens the one Keep for `source`, replacing any Keep already open. */
export function openKeep(source: KeepSource, opts: KeepOptions = {}): void {
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  K.req = { source, opts, opener, n: ++opened };
  emit("keep");
  void mount().catch(() => {
    K.req = null;
    emit("keep");
  });
}

/** Closes it without keeping anything. The focus goes back where it was, while that is there. */
export function closeKeep(): void {
  const back = K.req?.opener;
  if (!K.req) return;
  K.req = null;
  emit("keep");
  if (back)
    requestAnimationFrame(() => {
      if (back.isConnected) back.focus();
    });
}
