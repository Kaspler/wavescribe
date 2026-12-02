// What Wavescribe keeps on this machine and where, for "Remove Wavescribe" under Storage and
// privacy: the Mac app's own folders, or an install from source's folder. Pure, so the tests read
// it as it is; the guide (GETTING_STARTED.md, Removing Wavescribe) has the same places, step by step.

export interface Kept {
  what: string;
  where: string[];
  /** Bytes, only where the server counts them. */
  bytes?: number;
  /** Where the paths are, when they aren't from the home folder ("in the Wavescribe folder"). */
  inside?: string;
  /** Shared with other programs: only what Wavescribe put there goes. */
  shared?: boolean;
}

const SUPPORT = "~/Library/Application Support/Wavescribe";
const ID = "io.github.kaspler.wavescribe";

/** The places, largest first where counted: what was heard and the models, then settings, the
 * app and its small files. */
export function keptPlaces(o: {
  macApp: boolean;
  heardBytes?: number;
  modelBytes?: number;
}): Kept[] {
  if (o.macApp) {
    return [
      { what: "The models it downloaded", where: [`${SUPPORT}/models`], bytes: o.modelBytes },
      {
        what: "What was heard, the alerts and the logs",
        where: [`${SUPPORT}/data`],
        bytes: o.heardBytes,
      },
      { what: "Your stations and settings", where: [`${SUPPORT}/config`] },
      {
        what: "The app",
        where: ["/Applications/Wavescribe.app"],
        inside: "or in ~/Applications, wherever you put it",
      },
      {
        what: "Its caches, the window's data and preferences",
        where: [
          `~/Library/Caches/Wavescribe`,
          `~/Library/Caches/${ID}`,
          `~/Library/WebKit/${ID}`,
          `~/Library/HTTPStorages/${ID}`,
          `~/Library/Preferences/${ID}.plist`,
          `~/Library/Saved Application State/${ID}.savedState`,
        ],
      },
    ];
  }
  return [
    {
      what: "The models it downloaded",
      where: ["~/.cache/huggingface/hub", "models"],
      bytes: o.modelBytes,
      shared: true,
      inside: "the second in the Wavescribe folder",
    },
    {
      what: "What was heard, the alerts and the logs",
      where: ["data"],
      inside: "in the Wavescribe folder",
      bytes: o.heardBytes,
    },
    { what: "Your stations and settings", where: ["config"], inside: "in the Wavescribe folder" },
    { what: "Its Python libraries", where: [".venv"], inside: "in the Wavescribe folder" },
    { what: "The background service, if you installed it", where: ["~/Library/LaunchAgents"] },
  ];
}
