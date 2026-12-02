// What the Radio screen shows after a change it asked for: `reload()` settles only once an answer
// asked for after the call is in, so a request already on its way when the change was made can't
// leave the old state on screen until the next poll. The hook runs mounted (mount.mjs), with a
// made-up server whose answers the test lets go one at a time.
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { mount, settle } from "./mount.mjs";

const { usePoll } = await import("../src/radio/hooks.ts");

/** A server answering each request with the state as it was when the request arrived, once the
 * test lets that answer go. */
function server(state) {
  const waiting = [];
  let asked = 0;
  return {
    set: (s) => {
      state = s;
    },
    ask: () => {
      asked++;
      const said = state;
      return new Promise((resolve) => waiting.push(() => resolve(said)));
    },
    answer: () => waiting.shift()(),
    get asked() {
      return asked;
    },
    get waiting() {
      return waiting.length;
    },
  };
}

/** The hook reading `usePoll(srv.ask, ms)` for test `t`: what it shows now, and its reload. It
 * is taken away once the test ends, failed or not, since its timer would keep the run going. */
async function drawn(t, srv, ms = 60_000) {
  const seen = { data: undefined, reload: null };
  const Probe = () => {
    const p = usePoll(srv.ask, ms);
    seen.data = p.data;
    seen.reload = p.reload;
    return null;
  };
  t.after((await mount(Probe)).unmount);
  return seen;
}

test("a reload after a change shows it, though a request left before the change", async (t) => {
  const srv = server("before");
  const p = await drawn(t, srv);
  assert.equal(srv.waiting, 1); // the first load, on its way
  srv.set("after");
  let settled = false;
  await settle(() => p.reload().then(() => (settled = true)));
  await settle(srv.answer); // the answer to the request sent before the change
  assert.equal(p.data, "before");
  assert.equal(settled, false);
  assert.equal(srv.waiting, 1); // asked again once that one was in
  await settle(srv.answer);
  assert.equal(settled, true);
  assert.equal(p.data, "after");
});

test("reloads asked while a request is on its way send one more, never two at once", async (t) => {
  const srv = server("before");
  const p = await drawn(t, srv);
  srv.set("after");
  await settle(() => {
    p.reload();
    p.reload();
    p.reload();
  });
  assert.equal(srv.waiting, 1);
  await settle(srv.answer);
  assert.equal(srv.waiting, 1);
  await settle(srv.answer);
  assert.equal(srv.waiting, 0);
  assert.equal(srv.asked, 2);
  assert.equal(p.data, "after");
});

test("with nothing on its way, a reload asks at once and settles with that answer", async (t) => {
  const srv = server("before");
  const p = await drawn(t, srv);
  await settle(srv.answer);
  srv.set("after");
  let settled = false;
  await settle(() => p.reload().then(() => (settled = true)));
  assert.equal(srv.asked, 2);
  await settle(srv.answer);
  assert.equal(settled, true);
  assert.equal(srv.asked, 2);
  assert.equal(p.data, "after");
});

test("the poll's own timer asks nothing more while an answer is on its way", async (t) => {
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    const srv = server("same");
    const p = await drawn(t, srv, 1000);
    await settle(() => mock.timers.tick(5000));
    assert.equal(srv.asked, 1);
    await settle(srv.answer);
    await settle(() => mock.timers.tick(1000));
    assert.equal(srv.asked, 2);
    await settle(srv.answer);
    assert.equal(p.data, "same");
  } finally {
    mock.timers.reset();
  }
});
