// A Settings view loads what it shows with useLoad (manage/api.ts). Answers can come back out of
// order: only the one for the latest request is kept, so a slower answer for old inputs, or one
// asked before a save, never replaces what is newer.
import assert from "node:assert/strict";
import { test } from "node:test";
import { mount, settle } from "./mount.mjs";

const { useLoad } = await import("../src/manage/api.ts");

/** Requests whose answers the test sends, in any order. */
function server() {
  const asked = [];
  const ask = (what) => new Promise((resolve, reject) => asked.push({ what, resolve, reject }));
  return { asked, ask };
}

/** Shows what `useLoad` holds for the input `x`, and hands out its controls. */
function probe(srv) {
  const seen = {};
  const Probe = ({ x }) => {
    const got = useLoad(() => srv.ask(x), [x]);
    Object.assign(seen, got);
    return null;
  };
  return { Probe, seen };
}

test("a slower answer for the old input never replaces the answer for the new one", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "old" });
  await page.render({ x: "new" });
  assert.deepEqual(
    srv.asked.map((a) => a.what),
    ["old", "new"],
  );
  srv.asked[1].resolve("for new");
  await settle();
  srv.asked[0].resolve("for old");
  await settle();
  assert.equal(seen.data, "for new");
  await page.unmount();
});

test("a failure for the old input doesn't stand over the answer for the new one", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "old" });
  await page.render({ x: "new" });
  srv.asked[1].resolve("for new");
  await settle();
  srv.asked[0].reject(new Error("The connection dropped."));
  await settle();
  assert.equal(seen.data, "for new");
  assert.equal(seen.error, null);
  await page.unmount();
});

test("of two reloads, the later one's answer is kept, whichever comes back first", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "a" });
  srv.asked[0].resolve("first");
  await settle();
  await settle(() => {
    void seen.reload();
    void seen.reload();
  });
  srv.asked[2].resolve("third");
  await settle();
  srv.asked[1].resolve("second");
  await settle();
  assert.equal(seen.data, "third");
  await page.unmount();
});

test("what a save set stays when an answer asked before it comes back", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "a" });
  srv.asked[0].resolve("loaded");
  await settle();
  await settle(() => void seen.reload());
  await settle(() => seen.setData("saved"));
  srv.asked[1].resolve("asked before the save");
  await settle();
  assert.equal(seen.data, "saved");
  await page.unmount();
});
