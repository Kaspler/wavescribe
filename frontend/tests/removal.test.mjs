// Remove Wavescribe lists the same places as the guide, with sizes only where counted.
import assert from "node:assert/strict";
import { test } from "node:test";
import { keptPlaces } from "../src/manage/removal.ts";

test("the Mac app: its own folder first, sized where the server counts, and its small files", () => {
  const k = keptPlaces({ macApp: true, heardBytes: 2e9, modelBytes: 8e9 });
  assert.deepEqual(
    k.map((p) => p.where[0]),
    [
      "~/Library/Application Support/Wavescribe/models",
      "~/Library/Application Support/Wavescribe/data",
      "~/Library/Application Support/Wavescribe/config",
      "/Applications/Wavescribe.app",
      "~/Library/Caches/Wavescribe",
    ],
  );
  assert.deepEqual(
    k.map((p) => p.bytes),
    [8e9, 2e9, undefined, undefined, undefined],
    "a size only for what is counted",
  );
});

test("from source: the folder's parts, and Hugging Face's cache named as shared", () => {
  const k = keptPlaces({ macApp: false });
  assert.equal(k[0].shared, true);
  assert.ok(k.some((p) => p.where[0] === "~/Library/LaunchAgents"));
  assert.ok(k.every((p) => p.bytes === undefined));
});
