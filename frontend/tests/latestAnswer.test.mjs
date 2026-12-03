// A view holds the server's data with usePoll (lib/poll.ts). Answers can come back late: one for
// inputs since changed, or asked before a save, never replaces what is newer; never two requests
// are on their way at once, and it asks again at its pace only while it is on.
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { mount, settle } from "./mount.mjs";

const { usePoll } = await import("../src/lib/poll.ts");

/** Requests whose answers the test sends, in any order. */
function server() {
  const asked = [];
  const ask = (what) => new Promise((resolve, reject) => asked.push({ what, resolve, reject }));
  return { asked, ask };
}

/** Shows what `usePoll` holds for the input `x`, and hands out its controls. */
function probe(srv, every = null, opts = {}) {
  const seen = {};
  const Probe = ({ x, on = true }) => {
    const got = usePoll(() => srv.ask(x), every, { key: x, on, ...opts });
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

test("reloads while an answer is on its way ask once more after it, and that answer is kept", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "a" });
  srv.asked[0].resolve("first");
  await settle();
  await settle(() => {
    void seen.reload();
    void seen.reload();
    void seen.reload();
  });
  assert.equal(srv.asked.length, 2, "never two at once");
  srv.asked[1].resolve("second");
  await settle();
  assert.equal(srv.asked.length, 3, "one more, however many reloads were asked");
  srv.asked[2].resolve("third");
  await settle();
  assert.equal(seen.data, "third");
  await page.unmount();
});

test("a reload settles once an answer asked after it is in, though one was on its way", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "a" });
  let settled = false;
  await settle(() => seen.reload().then(() => (settled = true)));
  srv.asked[0].resolve("before"); // the first load, sent before the change
  await settle();
  assert.equal(seen.data, "before");
  assert.equal(settled, false);
  assert.equal(srv.asked.length, 2, "asked again once that one was in");
  srv.asked[1].resolve("after");
  await settle();
  assert.equal(settled, true);
  assert.equal(seen.data, "after");
  await page.unmount();
});

test("with nothing on its way, a reload asks at once and settles with that answer", async () => {
  const srv = server();
  const { Probe, seen } = probe(srv);
  const page = await mount(Probe, { x: "a" });
  srv.asked[0].resolve("before");
  await settle();
  let settled = false;
  await settle(() => seen.reload().then(() => (settled = true)));
  assert.equal(srv.asked.length, 2);
  srv.asked[1].resolve("after");
  await settle();
  assert.equal(settled, true);
  assert.equal(srv.asked.length, 2);
  assert.equal(seen.data, "after");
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

test("it asks again at its pace, never past an answer still on its way, and not at all while off", async () => {
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    const srv = server();
    const { Probe, seen } = probe(srv, (held) => (held === "fast" ? 100 : 1000));
    const page = await mount(Probe, { x: "a" });
    assert.equal(srv.asked.length, 1, "asked at once");
    await settle(() => mock.timers.tick(1000));
    assert.equal(srv.asked.length, 1, "the first is still on its way");
    srv.asked[0].resolve("fast");
    await settle();
    await settle(() => mock.timers.tick(100));
    assert.equal(srv.asked.length, 2, "the pace the answer asks for");
    srv.asked[1].resolve("slow");
    await settle();
    await settle(() => mock.timers.tick(100));
    assert.equal(srv.asked.length, 2);
    await settle(() => mock.timers.tick(900));
    assert.equal(srv.asked.length, 3);
    srv.asked[2].resolve("slow");
    await page.render({ x: "a", on: false });
    await settle(() => mock.timers.tick(5000));
    assert.equal(srv.asked.length, 3, "off: nothing asked");
    assert.equal(seen.data, "slow", "what it held stays");
    await page.unmount();
  } finally {
    mock.timers.reset();
  }
});
