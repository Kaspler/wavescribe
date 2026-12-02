// Moving a receiver by hand on the Radio screen: dragging its handle on the ruler, dragging its
// lane, the keys and the wheel, always kept where the receiver can tune its whole window, never in
// a gap of what its tuner reaches.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  atCentres,
  centreRanges,
  clampCentre,
  keyStep,
  keyTravel,
  laneDrag,
  nowCentre,
  reachOf,
  rulerDrag,
  spanAt,
  toKhz,
  travelTo,
  wheelTravel,
  widthOf,
} from "../src/radio/travel.ts";

const TUNES = [[24, 1766]];
/** A made-up tuner with a gap: it reaches 24–1100 MHz and 1250–1766 MHz. */
const GAPPED = [
  [24, 1100],
  [1250, 1766],
];
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} is not ${b}`);

test("frequencies go to the kHz, never finer", () => {
  assert.equal(toKhz(92.12345), 92.123);
  assert.equal(toKhz(446.0065), 446.007);
  near(widthOf([90.8, 93.2]), 2.4);
});

test("a centre is kept where the whole window fits inside what the receiver tunes", () => {
  assert.equal(clampCentre(92, 2.4, TUNES), 92);
  assert.equal(clampCentre(10, 2.4, TUNES), 25.2);
  assert.equal(clampCentre(5000, 2.4, TUNES), 1764.8);
  assert.equal(clampCentre(24.5, 2.4, [[24, 1766]]), 25.2);
});

test("dragging the handle on the log ruler moves the centre by the pointer's ratio", () => {
  // from 92 MHz the pointer goes from 92 to 184: the centre doubles
  assert.equal(rulerDrag(92, 92, 184, 2.4, TUNES), 184);
  // grabbed off-centre: the same ratio still
  assert.equal(rulerDrag(100, 95, 190, 2.4, TUNES), 200);
  // past the ends: held at them
  assert.equal(rulerDrag(92, 92, 10, 2.4, TUNES), 25.2);
  assert.equal(rulerDrag(1500, 1500, 3000, 2.4, TUNES), 1764.8);
});

test("dragging a lane moves the picture with the pointer: pulled down, the centre rises", () => {
  // a lane 240 px tall showing 2.4 MHz: 100 px is 1 MHz
  assert.equal(laneDrag(92, 100, 2.4, 240, TUNES), 93);
  assert.equal(laneDrag(92, -50, 2.4, 240, TUNES), 91.5);
  assert.equal(laneDrag(92, 0, 2.4, 240, TUNES), 92);
  assert.equal(laneDrag(25.5, -240, 2.4, 240, TUNES), 25.2);
});

test("the arrow keys move half a window, up for higher (Page Up and Page Down go band by band: bandTravel)", () => {
  assert.equal(keyStep("ArrowUp", 2.4), 1.2);
  assert.equal(keyStep("ArrowDown", 2.4), -1.2);
  assert.equal(keyStep("PageUp", 2.4), null);
  assert.equal(keyStep("PageDown", 2.4), null);
  assert.equal(keyStep("ArrowLeft", 2.4), null);
  assert.equal(keyStep("Enter", 2.4), null);
  assert.equal(keyTravel(92, "ArrowUp", 2.4, TUNES), 93.2);
  assert.equal(keyTravel(92, "ArrowDown", 2.4, TUNES), 90.8);
  assert.equal(keyTravel(92, "Home", 2.4, TUNES), null);
});

test("keys stop at the tuner's ends", () => {
  assert.equal(keyTravel(25.5, "ArrowDown", 2.4, TUNES), 25.2);
  assert.equal(keyTravel(25.2, "ArrowDown", 2.4, TUNES), 25.2);
  assert.equal(keyTravel(1764.8, "ArrowUp", 2.4, TUNES), 1764.8);
});

test("one wheel notch is half a window, wheel up for higher; no movement, no move", () => {
  assert.equal(wheelTravel(92, -100, 2.4, TUNES), 93.2);
  assert.equal(wheelTravel(92, 3, 2.4, TUNES), 90.8);
  assert.equal(wheelTravel(92, 0, 2.4, TUNES), 92);
  assert.equal(wheelTravel(1764, -100, 2.4, TUNES), 1764.8);
});

test("a centre gives the window around it, the same width", () => {
  assert.deepEqual(spanAt(93, [90.8, 93.2]), [91.8, 94.2]);
  assert.deepEqual(spanAt(446.1, [444.9, 447.3]), [444.9, 447.3]);
});

test("where a window's centre may be: inside each range, far enough from its ends for the window", () => {
  assert.deepEqual(centreRanges(2.4, GAPPED), [
    [25.2, 1098.8],
    [1251.2, 1764.8],
  ]);
  // ranges come in any order, and one narrower than the window gives none
  assert.deepEqual(
    centreRanges(2.4, [
      [1250, 1766],
      [500, 501],
      [24, 1100],
    ]),
    [
      [25.2, 1098.8],
      [1251.2, 1764.8],
    ],
  );
  assert.deepEqual(centreRanges(2.4, []), []);
});

test("with a gap in what the tuner reaches, a centre is never kept in it", () => {
  assert.equal(clampCentre(1150, 2.4, GAPPED), 1098.8);
  assert.equal(clampCentre(1200, 2.4, GAPPED), 1251.2);
  assert.equal(clampCentre(1300, 2.4, GAPPED), 1300);
});

test("travel into a gap stops at its edge, on the side it came from", () => {
  assert.equal(travelTo(1000, 1150, 2.4, GAPPED), 1098.8);
  assert.equal(travelTo(1400, 1150, 2.4, GAPPED), 1251.2);
  // a window that would only reach into the gap stops too
  assert.equal(travelTo(1000, 1099.5, 2.4, GAPPED), 1098.8);
  // past the gap, where the whole window fits, it lands
  assert.equal(travelTo(1000, 1300, 2.4, GAPPED), 1300);
  // past either end, it stops at that end
  assert.equal(travelTo(1300, 2000, 2.4, GAPPED), 1764.8);
  assert.equal(travelTo(100, 10, 2.4, GAPPED), 25.2);
});

test("dragging the handle or the lane into a gap holds the window at the gap's edge", () => {
  // the ruler: from 1000 MHz the pointer goes 15 % up, to 1150
  assert.equal(rulerDrag(1000, 1000, 1150, 2.4, GAPPED), 1098.8);
  // further, past the gap
  assert.equal(rulerDrag(1000, 1000, 1300, 2.4, GAPPED), 1300);
  // a lane 240 px tall showing 2.4 MHz, pulled down 200 px from 1097: 2 MHz higher is in the gap
  assert.equal(laneDrag(1097, 200, 2.4, 240, GAPPED), 1098.8);
  assert.equal(laneDrag(1252, -200, 2.4, 240, GAPPED), 1251.2);
});

test("a key step stops at a gap's edge; the next one in the same direction crosses it", () => {
  assert.equal(keyTravel(1098, "ArrowUp", 2.4, GAPPED), 1098.8);
  assert.equal(keyTravel(1098.8, "ArrowUp", 2.4, GAPPED), 1251.2);
  assert.equal(keyTravel(1251.2, "ArrowDown", 2.4, GAPPED), 1098.8);
  // and back up from the edge on the other side, it moves on as usual
  assert.equal(keyTravel(1251.2, "ArrowUp", 2.4, GAPPED), 1252.4);
  // at the tuner's very ends there is nothing beyond
  assert.equal(keyTravel(1764.8, "ArrowUp", 2.4, GAPPED), 1764.8);
  assert.equal(keyTravel(25.2, "ArrowDown", 2.4, GAPPED), 25.2);
  // the wheel moves as the arrows do
  assert.equal(wheelTravel(1098.8, -100, 2.4, GAPPED), 1251.2);
});

test("a receiver's reach is read as a list of ranges, or one range from a bare pair", () => {
  assert.deepEqual(reachOf([[24, 1766]]), [[24, 1766]]);
  assert.deepEqual(
    reachOf([
      [1250, 1766],
      [24, 1100],
    ]),
    [
      [24, 1100],
      [1250, 1766],
    ],
  );
  assert.deepEqual(reachOf([24, 1766]), [[24, 1766]]);
  // anything else is the tuner's own reach
  for (const v of [undefined, null, [], [[5, 1]], "24-1766", [[24]]])
    assert.deepEqual(reachOf(v), [[24, 1766]], JSON.stringify(v));
});

test("a receiver is judged where it is now, never by its saved place", () => {
  // the radio view's span_mhz is where it is now (a loan to Hear it or a look included); its saved
  // place (center_mhz, saved_span_mhz) is apart
  const lent = {
    id: "a",
    center_mhz: 145.0,
    span_mhz: [96.8, 99.2],
    saved_span_mhz: [143.8, 146.2],
  };
  assert.equal(nowCentre(lent), 98);
  assert.equal(nowCentre({ span_mhz: [143.80625, 146.20625] }), 145.00625);
  // nothing moves it on the page: as the view says, the same object
  const [same] = atCentres([lent], { a: 98 });
  assert.equal(same, lent);
  // dragged or walked elsewhere first: its window goes with it, its saved place stays
  const [moved] = atCentres([lent], { a: 92 });
  assert.deepEqual(
    [moved.span_mhz, moved.saved_span_mhz, moved.center_mhz],
    [[90.8, 93.2], [143.8, 146.2], 145.0],
  );
  assert.equal(atCentres([lent], {})[0], lent);
});

test("the screen draws and judges every receiver where it is now: its chip, its menu, the panel", () => {
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  assert.match(
    screen,
    /centres\[rx\.id\] = moves\[rx\.id\]\?\.c \?\? walks\[rx\.id\]\?\.center_mhz \?\? lc \?\? nowCentre\(rx\);/,
  );
  assert.match(screen, /const here = atCentres\(v\.receivers, centres\);/);
  assert.match(screen, /receivers: here,\s+jobs,\s+bands: shown,/);
  assert.match(
    screen,
    /\{here\.map\(\(rx\) => \{\n\s+const job = jobs\[rx\.id\],\s+home = bandOfWindow\(shown, rx\.span_mhz\[0\], rx\.span_mhz\[1\]\)/,
  );
  assert.match(screen, /bands=\{bands\}\s+receivers=\{here\}\s+heard=\{v\.heard\}/);
  assert.doesNotMatch(screen, /\?\? rx\.center_mhz;/);
});
