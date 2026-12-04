// Bands and receivers as the Radio screen reads them: the band at a frequency or under a
// receiver's window, a frequency on its band's raster, and a channel counted as heard only where
// the server hears it.
import assert from "node:assert/strict";
import { test } from "node:test";
import { bandAt, bandOfWindow, hears, onRaster, usable } from "../src/manage/dial.ts";

const band = (id, start_mhz, stop_mhz, mode, privacy) => ({
  id,
  start_mhz,
  stop_mhz,
  mode,
  privacy,
  tunable: true,
});
// A European band plan's shape, as /api/manage/radio sends it.
const BANDS = [
  band("fm", 87.5, 108, "wfm", "broadcast"),
  { ...band("mw", 0.531, 1.611, "am", "broadcast"), tunable: false },
  band("airband", 118, 137, "am", "utility"),
  band("marine", 156, 162.025, "nfm", "utility"),
  band("2m", 144, 146, "nfm", "amateur"),
  band("70cm", 430, 440, "nfm", "amateur"),
  band("pmr446", 446, 446.2, "nfm", "private"),
  band("srd433", 433.05, 434.79, "nfm", "private"),
  band("cb", 26.965, 27.405, "am", "private"),
  band("dab", 174, 240, null, "digital"),
  band("dvbt", 470, 694, null, "digital"),
  band("cellular", 694, 960, null, "digital"),
  band("adsb", 1089, 1091, null, "digital"),
];
// Bands with their rasters, as the band plan sends them.
const FM = { ...BANDS[0], step_khz: 100, channel_khz: null, channels_mhz: [] };
const TWO_M = { ...BANDS[4], step_khz: 12.5, channel_khz: 12.5, channels_mhz: [] };
const PMR = {
  ...BANDS[6],
  step_khz: null,
  channel_khz: 12.5,
  channels_mhz: Array.from({ length: 16 }, (_, i) => +(446.00625 + i * 0.0125).toFixed(5)),
};
const AIR = { ...BANDS[2], step_khz: 25 / 3, channel_khz: 8.33, channels_mhz: [] };

test("the dial draws every band the server says a receiver here reaches (tunable, tunable_by), medium wave and shortwave too, and none other", async () => {
  const { onDial } = await import("../src/manage/dial.ts");
  const bands = [
    {
      ...band("mw", 0.5265, 1.6065, "am", "broadcast"),
      tunable: true,
      tunable_by: ["c"],
      reach_note: null,
    },
    {
      ...band("sw-49m", 5.9, 6.2, "am", "broadcast"),
      tunable: true,
      tunable_by: ["c"],
      reach_note: null,
    },
    {
      ...band("fm", 87.5, 108, "wfm", "broadcast"),
      tunable: true,
      tunable_by: ["a", "c"],
      reach_note: null,
    },
    {
      ...band("lw", 0.1485, 0.2835, "am", "broadcast"),
      tunable: false,
      tunable_by: [],
    },
    {
      ...band("sw-11m", 25.67, 26.1, "am", "broadcast"),
      tunable: false,
      tunable_by: [],
    },
  ];
  assert.deepEqual(
    onDial(bands).map((b) => b.id),
    ["mw", "sw-49m", "fm"],
  );
});

test("a frequency is put on its band's raster, and never past the band", () => {
  assert.equal(onRaster(FM, 98.86), 98.9);
  assert.equal(onRaster(FM, 98.84), 98.8);
  assert.equal(onRaster(FM, 120), 108, "inside the band");
  assert.equal(onRaster(TWO_M, 145.006), 145.0);
  assert.equal(onRaster(PMR, 446.097), 446.09375, "the nearest channel of the list");
  assert.equal(onRaster(AIR, 127.501), 127.5);
  assert.equal(onRaster(null, 1200.12345), 1200.123, "outside every band: to the kHz");
});

// A receiver centred on 90.5 MHz at 2.4 MS/s, as span_mhz gives it.
const AT_90_5 = [89.3, 91.7];

test("broadcast FM is heard from 120 kHz inside the edges, a narrow channel from 60 kHz", () => {
  assert.deepEqual(
    usable(AT_90_5, "wfm").map((f) => +f.toFixed(6)),
    [89.42, 91.58],
    "the server's 'outside 89.42 to 91.58 MHz'",
  );
  assert.deepEqual(
    usable(AT_90_5, "nfm").map((f) => +f.toFixed(6)),
    [89.36, 91.64],
  );
  assert.deepEqual(
    usable(AT_90_5, "am").map((f) => +f.toFixed(6)),
    [89.36, 91.64],
  );
  assert.deepEqual(
    usable(AT_90_5, null).map((f) => +f.toFixed(6)),
    [89.36, 91.64],
    "an unknown mode: the narrower margin",
  );
});

test("a channel on the limit is heard, a kHz further out isn't", () => {
  assert.equal(hears(AT_90_5, 91.58, "wfm"), true);
  assert.equal(hears(AT_90_5, 91.581, "wfm"), false);
  assert.equal(hears(AT_90_5, 89.42, "wfm"), true);
  assert.equal(hears(AT_90_5, 89.419, "wfm"), false);
  assert.equal(hears(AT_90_5, 91.64, "nfm"), true);
  assert.equal(hears(AT_90_5, 91.641, "nfm"), false);
});

test("a narrow channel on the spike at the centre isn't heard; broadcast FM is", () => {
  assert.equal(hears(AT_90_5, 90.5, "wfm"), true);
  assert.equal(hears(AT_90_5, 90.5, "nfm"), false);
  assert.equal(hears(AT_90_5, 90.5125, "nfm"), true, "a 12.5 kHz channel's width away");
  assert.equal(hears(AT_90_5, 90.51, "nfm", 25), false, "a 25 kHz channel needs 25 kHz");
  assert.equal(hears(AT_90_5, 90.509, "am"), true, "an 8.33 kHz channel");
});

test("at 0.96 MS/s a narrow channel keeps the same 60 kHz from each edge", () => {
  assert.deepEqual(
    usable([145.02, 145.98], "nfm").map((f) => +f.toFixed(6)),
    [145.08, 145.92],
  );
});

test("a window is said to be on the band at its centre, else the one it shows most of", () => {
  assert.equal(bandAt(BANDS, 434).id, "srd433", "the narrowest band");
  assert.equal(bandOfWindow(BANDS, 96.8, 99.2).id, "fm");
  assert.equal(bandOfWindow(BANDS, 106.9, 109.3).id, "fm", "half out of the band");
  assert.equal(bandOfWindow(BANDS, 1200, 1202.4), null, "outside the plan");
});
