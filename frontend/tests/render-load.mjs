// The loader render.mjs registers: a component (.tsx) is compiled as Vite compiles it for the page
// (vite's transformWithOxc, rolldown's compiler), once for as long as its text and everything the
// compile depends on stay the same. The result is kept in node_modules/.cache, so the next test
// file, or the next run, takes it as it is and doesn't load Vite at all.
//
// Vite's build fills `import.meta.glob` with the files it names; here it finds none (an empty
// object), so a component drawing files from one loads and draws without them.
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const FRONTEND = new URL("../", import.meta.url);
const CACHE = fileURLToPath(new URL("node_modules/.cache/page-render/", FRONTEND));
const OPTIONS = { lang: "tsx", jsx: { runtime: "automatic" } };
const read = (url) => readFileSync(url, "utf8");
const version = (name) =>
  JSON.parse(read(new URL(`node_modules/${name}/package.json`, FRONTEND))).version;
// What a compile depends on besides the component's own text: the compiler's versions, the options,
// this loader, and the tsconfig the compiler reads.
const BESIDES = [
  version("vite"),
  version("rolldown"),
  JSON.stringify(OPTIONS),
  read(new URL(import.meta.url)),
  ...readdirSync(FRONTEND)
    .filter((f) => /^tsconfig.*\.json$/.test(f))
    .sort()
    .map((f) => `${f}\0${read(new URL(f, FRONTEND))}`),
].join("\0");
const NO_FILES = "import.meta.glob = () => ({});";
let vite;

export async function load(url, context, next) {
  if (!url.endsWith(".tsx")) return next(url, context);
  const path = fileURLToPath(url);
  const text = read(path);
  const key = createHash("sha256").update(`${BESIDES}\0${path}\0${text}`).digest("hex");
  const kept = `${CACHE}${key}.js`;
  let source;
  try {
    source = read(kept);
  } catch {
    vite ??= await import("vite");
    ({ code: source } = await vite.transformWithOxc(text, path, OPTIONS));
    mkdirSync(CACHE, { recursive: true });
    // Whole or not at all: test files run at once may compile the same component together.
    const part = `${kept}.${process.pid}`;
    writeFileSync(part, source);
    renameSync(part, kept);
  }
  // On the module's first line, before it, so the lines stay where they are.
  if (source.includes("import.meta.glob")) source = `${NO_FILES}${source}`;
  return { format: "module", source, shortCircuit: true };
}
