// The helper loads what the page loads: radio/antennas imports a JSON file as Vite does (without an
// import attribute) and its pictures through import.meta.glob, which gives no files here. A
// component drawing antennas loads and draws, each picture's frame empty.
import { test } from "node:test";
import assert from "node:assert/strict";
import { elements, hasClass, inside, page, render } from "./render.mjs";

test("an antenna's picture: its frame is drawn, empty, as the glob gives no files", async () => {
  const { AntennaPicture } = await page("radio/antennas/Picture.tsx");
  const card = render(AntennaPicture, { picture: "rod", cm: 40, labelled: true });
  const frames = elements(card, "span");
  assert.equal(frames.length, 1);
  assert.ok(hasClass(frames[0], "ap-card"), "at the card's fixed size");
  assert.equal(inside(card, "span", "ap")[0], "", "no file, so nothing inside");
});

test("a screen that draws antennas loads and draws, its pictures among it", async () => {
  const { YourAntennas } = await page("radio/setup/Yours.tsx");
  const setup = {
    antennas: [{ id: "a1", kind: "rod", name: null, size_cm: 40, receivers: [], reach: [] }],
    kinds: [{ key: "rod", picture: "rod", name: "Telescopic rod", group: null }],
    bands: [],
    receivers: [],
  };
  const html = render(YourAntennas, { setup, onChange: async () => {}, openAtFirst: false });
  const [line] = inside(html, "ul", "su-ant-list");
  assert.ok(line, "the antenna's line");
  assert.ok(
    elements(line, "span").some((s) => hasClass(s, "ap") && hasClass(s, "ap-small")),
    "its picture's frame, at the tile's size",
  );
});
