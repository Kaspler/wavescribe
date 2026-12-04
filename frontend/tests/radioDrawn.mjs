// Selected (radio/Panel.tsx) and At, in the narrow list (radio/List.tsx), drawn once for a test
// (render.mjs): a shortwave band, receiver A's window over it, the kinds' rules as the server's
// table gives them by default, and whatever was heard there. Made-up frequencies only.
import { elements, inside, page, render, text } from "./render.mjs";
import { K, confirmationsWith } from "./kindTable.mjs";

const { Panel } = await page("radio/Panel.tsx");
const { AtSection } = await page("radio/List.tsx");
const { EAR0 } = await page("radio/ear.ts");
const { policiesOf } = await page("radio/words.ts");

export const POLICIES = policiesOf(K.policies, confirmationsWith());
export const KEEPS = { recording: true, audio_days: 7, text_days: 365 };
export const SW = {
  id: "sw-49m",
  label: "Shortwave broadcast, 49 m",
  name: "49 m",
  start_mhz: 5.9,
  stop_mhz: 6.2,
  mode: "am",
  privacy: "broadcast",
  tunable: true,
  group: "broadcast",
};
const RX = [
  { id: "a", center_mhz: 6.05, span_mhz: [4.85, 7.25], tunes_mhz: [[0.5, 1766]], stations: [] },
];

/** The screen's ear, on a server that has one: nothing asked, else `ear` playing here. */
export const earWith = (ear = null) => ({
  m: { ...EAR0, missing: false, ear, sound: !!ear },
  paused: false,
  hear: async () => null,
  retune: async () => null,
  scan: async () => {},
  stay: async () => {},
  skip: async () => {},
  stop() {},
  watch: null,
});

/** What the ear says it plays at `mhz` on receiver A. */
export const playing = (mhz, more = {}) => ({
  mhz,
  mode: "am",
  squelch_db: null,
  receiver: "a",
  kept: null,
  privacy: "broadcast",
  band: "sw-49m",
  retention: null,
  signal_db: null,
  hears: null,
  over_floor_db: null,
  nearest_mark: null,
  squelch_open: null,
  rds: null,
  ...more,
});

/** A heard entry as the server lists it: every one carries `hear_note`, null but on a wide find. */
export const heardAt = (mhz, more = {}) => ({
  freq_hz: Math.round(mhz * 1e6),
  mhz,
  band: "sw-49m",
  mode: "am",
  privacy: "broadcast",
  wide: false,
  hear_note: null,
  last_heard: 1,
  ...more,
});

/** Selected with `sel` chosen; `more` in place of any other prop (the marks and their looks). */
export const selected = (sel, heard = [], ear = earWith(), more = {}) =>
  render(Panel, {
    bands: [SW],
    receivers: RX,
    heard,
    policies: POLICIES,
    retention: KEEPS,
    kept: [],
    keptMhz: {},
    jobs: {},
    marks: [],
    looks: {},
    onForget() {},
    sel,
    onSel() {},
    onChanged() {},
    toast() {},
    ear,
    onMove: async () => false,
    tabs: { tab: "this", setTab() {}, pick() {} },
    caught: { notes: [], spots: [], reloadNotes: async () => {} },
    ...more,
  });

/** At `mhz`, in the narrow list; `v` in place of the radio view's bands or policies. */
export const atList = (mhz, heard = [], ear = earWith(), v = {}) =>
  render(AtSection, {
    at: {
      mhz,
      kind: null,
      ear,
      moved: null,
      onMove: async () => false,
      onNearest() {},
      noted: () => null,
      notes: [],
      onNoted: async () => {},
      // what the panel's factsAt gives for a frequency in A's window
      factsOf: (f, mode, cls, band, name) => ({
        mhz: f,
        mode,
        cls,
        band: band?.label ?? null,
        name,
        cover: "a",
        free: null,
        movable: null,
        policies: POLICIES,
        retention: KEEPS,
      }),
      keepThrough() {},
    },
    v: { bands: [SW], receivers: RX, heard, policies: POLICIES, ...v },
    kept: [],
    mhzOf: {},
    live: () => false,
    jobs: {},
    ret: KEEPS,
  });

/** The words on each button drawn. */
export const buttons = (markup) => inside(markup, "button").map(text);

export { elements, inside, page, render, text };
