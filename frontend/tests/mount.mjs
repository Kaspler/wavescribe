// Mounts a component that draws nothing, so its hooks and effects run as on the page: React DOM
// on the few browser objects it touches for an empty tree, with no DOM library. A probe component
// calls the hook under test and hands out what it returns. For the tests only.
import { createElement } from "react";

const HTML = "http://www.w3.org/1999/xhtml";
const events = { addEventListener() {}, removeEventListener() {} };
const doc = {
  ...events,
  nodeType: 9,
  activeElement: null,
  body: null,
  documentElement: { namespaceURI: HTML, tagName: "HTML" },
};
globalThis.window ??= globalThis;
globalThis.document ??= doc;
globalThis.HTMLIFrameElement ??= class {};
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const { act } = await import("react");
const { createRoot } = await import("react-dom/client");

/** `Probe` mounted with `props`; `render` gives it new props, `unmount` takes it away. Each
 * waits for the effects and state updates it causes. */
export async function mount(Probe, props = {}) {
  const root = createRoot({
    ...events,
    nodeType: 1,
    nodeName: "DIV",
    tagName: "DIV",
    namespaceURI: HTML,
    ownerDocument: globalThis.document,
  });
  const render = (next) => act(async () => root.render(createElement(Probe, next)));
  await render(props);
  return { render, unmount: () => act(async () => root.unmount()) };
}

/** Runs `fn` (a hook's own setter, say), lets promises settle, and React apply what they set. */
export const settle = (fn = () => {}) =>
  act(async () => {
    fn();
  });
