// The page's modules import each other without an extension, as Vite resolves them: every test
// file is run with this (package.json, --import), so a module under test may import its siblings,
// .ts or, for a component rendered by render.mjs, .tsx. A stylesheet a component imports is an
// empty module here: the tests never lay anything out. A JSON file is imported as Vite imports it,
// without `with { type: "json" }`.
import { registerHooks } from "node:module";

const NO_STYLE = "data:text/javascript,";

const json = (found) =>
  found.url.endsWith(".json")
    ? { ...found, importAttributes: { ...found.importAttributes, type: "json" } }
    : found;

registerHooks({
  resolve(spec, ctx, next) {
    if (spec.endsWith(".css")) return { url: NO_STYLE, shortCircuit: true };
    try {
      return json(next(spec, ctx));
    } catch (e) {
      if (!spec.startsWith(".") || /\.[a-z]+$/.test(spec)) throw e;
      try {
        return next(`${spec}.ts`, ctx);
      } catch {
        return next(`${spec}.tsx`, ctx);
      }
    }
  },
});
