// What the Radio screen shows after a change it asked for: `reload()` settles only once an answer
// asked for after the call is in, so a request already on its way when the change was made can't
// leave the old state on screen until the next poll. Drawn by React's own client renderer into a
// stand-in element, with a made-up server whose answers the test lets go one at a time.
import assert from "node:assert/strict";
import { mock, test } from "node:test";

// the little of a page React reads while drawing a part that draws nothing
const doc = {
  nodeType: 9,
  hidden: false,
  activeElement: null,
  addEventListener() {},
  removeEventListener() {},
};
globalThis.document = doc;
globalThis.window ??= globalThis;
globalThis.HTMLIFrameElement ??= class {};
doc.defaultView = globalThis;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const element = () => ({
  nodeType: 1,
  nodeName: "DIV",
  tagName: "DIV",
  namespaceURI: "http://www.w3.org/1999/xhtml",
  ownerDocument: doc,
  addEventListener() {},
  removeEventListener() {},
});

const { act, createElement: h } = await import("react");
const { createRoot } = await import("react-dom/client");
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

/** Lets every answer let go, and what it draws, finish. */
const settle = () =>
  act(async () => {
    for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  });
const answer = async (srv) => {
  await act(async () => srv.answer());
  await settle();
};

/** A part reading `usePoll(srv.ask, ms)`: what it shows now, and its reload. */
async function drawn(srv, ms = 60_000) {
  const seen = { data: undefined, reload: null, close: null };
  function Probe() {
    const p = usePoll(srv.ask, ms);
    seen.data = p.data;
    seen.reload = p.reload;
    return null;
  }
  const root = createRoot(element());
  await act(async () => root.render(h(Probe)));
  seen.close = () => act(async () => root.unmount());
  return seen;
}

test("a reload after a change shows it, though a request left before the change", async () => {
  const srv = server("before");
  const p = await drawn(srv);
  assert.equal(srv.waiting, 1); // the first load, on its way
  srv.set("after");
  let settled = false;
  await act(async () => {
    p.reload().then(() => (settled = true));
  });
  await answer(srv); // the answer to the request sent before the change
  assert.equal(p.data, "before");
  assert.equal(settled, false);
  assert.equal(srv.waiting, 1); // asked again once that one was in
  await answer(srv);
  assert.equal(settled, true);
  assert.equal(p.data, "after");
  await p.close();
});

test("reloads asked while a request is on its way send one more, never two at once", async () => {
  const srv = server("before");
  const p = await drawn(srv);
  srv.set("after");
  await act(async () => {
    p.reload();
    p.reload();
    p.reload();
  });
  assert.equal(srv.waiting, 1);
  await answer(srv);
  assert.equal(srv.waiting, 1);
  await answer(srv);
  assert.equal(srv.waiting, 0);
  assert.equal(srv.asked, 2);
  assert.equal(p.data, "after");
  await p.close();
});

test("with nothing on its way, a reload asks at once and settles with that answer", async () => {
  const srv = server("before");
  const p = await drawn(srv);
  await answer(srv);
  srv.set("after");
  let settled = false;
  await act(async () => {
    p.reload().then(() => (settled = true));
  });
  assert.equal(srv.asked, 2);
  await answer(srv);
  assert.equal(settled, true);
  assert.equal(srv.asked, 2);
  assert.equal(p.data, "after");
  await p.close();
});

test("the poll's own timer asks nothing more while an answer is on its way", async () => {
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    const srv = server("same");
    const p = await drawn(srv, 1000);
    await act(async () => mock.timers.tick(5000));
    assert.equal(srv.asked, 1);
    await answer(srv);
    await act(async () => mock.timers.tick(1000));
    assert.equal(srv.asked, 2);
    await answer(srv);
    assert.equal(p.data, "same");
    await p.close();
  } finally {
    mock.timers.reset();
  }
});
