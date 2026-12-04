// One of the page's components drawn to its markup, so that a test reads what it shows rather than
// its source: React's static markup of a single render, with the props given and whatever state the
// page's modules hold at that moment (lib/live's S, say).
//
// What it can't see: effects never run, so nothing a component loads for itself arrives (usePoll's
// data, say); nothing is clicked or typed; no browser lays anything out; and a Vite glob
// (import.meta.glob) gives nothing there, an empty object, so a picture drawn from its files is
// missing while the rest is drawn (import.meta.env isn't there at all). Those are for the browser
// flows (frontend/flows/).
//
// Assert narrowly on what is drawn: an element, an attribute, a class, the server's own words.
// Never a stored or long stretch of markup.
//
// Import it before the page's own modules: it gives them the few browser objects they touch as they
// load, where Node has none. The address is the page's start (a test sets location.hash for
// another), every media query is false, storage starts empty, and no event ever comes.
import { register } from "node:module";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const events = { addEventListener() {}, removeEventListener() {} };
const storage = () => {
  const kept = new Map();
  return {
    getItem: (k) => kept.get(k) ?? null,
    setItem: (k, v) => void kept.set(k, String(v)),
    removeItem: (k) => void kept.delete(k),
  };
};
globalThis.window ??= globalThis;
globalThis.addEventListener ??= events.addEventListener;
globalThis.removeEventListener ??= events.removeEventListener;
globalThis.location ??= { hash: "", pathname: "/", search: "", origin: "http://localhost" };
globalThis.matchMedia ??= (media) => ({ matches: false, media, ...events });
if (typeof globalThis.localStorage === "undefined") globalThis.localStorage = storage();
if (typeof globalThis.sessionStorage === "undefined") globalThis.sessionStorage = storage();

let compiling = false;

/** The page's module at `path` under src/: a component and what it imports, compiled as Vite
 * compiles them (render-load.mjs). */
export async function page(path) {
  if (!compiling) {
    register("./render-load.mjs", import.meta.url);
    compiling = true;
  }
  return import(new URL(`../src/${path}`, import.meta.url).href);
}

/** `Component` drawn once with `props` (and `children`), as markup. */
export const render = (Component, props = {}, ...children) =>
  renderToStaticMarkup(createElement(Component, props, ...children));

const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', "#x27": "'", nbsp: "\u00a0" };
const decode = (s) => s.replace(/&(amp|lt|gt|quot|#x27|nbsp);/g, (_, e) => ENTITIES[e]);

const attributes = (written = "") =>
  Object.fromEntries(
    [...written.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)].map(([, k, v = ""]) => [k, decode(v)]),
  );

/** The elements named `tag` in `markup`, in order, each as its attributes (`class` among them);
 * an attribute written without a value, as React writes `checked`, is "". */
export const elements = (markup, tag) =>
  [...markup.matchAll(new RegExp(`<${tag}(\\s[^>]*)?>`, "g"))].map(([, written]) =>
    attributes(written),
  );

/** Whether `element` (one of `elements`) carries the class `name`. */
export const hasClass = (element, name) => (element?.class ?? "").split(" ").includes(name);

/** The markup inside each element named `tag` (and with the class `className`, when given), in
 * order. It ends at the next closing tag of that name, so one inside another of its name isn't. */
export function inside(markup, tag, className) {
  const found = [];
  for (const m of markup.matchAll(new RegExp(`<${tag}(\\s[^>]*)?>`, "g"))) {
    if (className && !hasClass(attributes(m[1]), className)) continue;
    const from = m.index + m[0].length;
    found.push(markup.slice(from, markup.indexOf(`</${tag}>`, from)));
  }
  return found;
}

/** What `markup` says, its tags left out. */
export const text = (markup) => decode(markup.replace(/<[^>]*>/g, ""));
