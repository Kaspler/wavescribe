// The Mac app carries its own radio tools, so where they can't be found the page says to reinstall
// Wavescribe, never to type a command: no screen that offers a receiver or a scan prints "brew"
// when the server says `mac_app`. Outside the app, the same screens still name the command that
// installs the tools.
import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

let vite, cache, render, h, Rx, None, Add;
before(async () => {
  const { createServer } = await import("vite");
  cache = mkdtempSync(join(tmpdir(), "wavescribe-vite-"));
  vite = await createServer({
    root: new URL("..", import.meta.url).pathname,
    configFile: false,
    logLevel: "error",
    cacheDir: cache,
    appType: "custom",
    server: { middlewareMode: true, hmr: false, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  Rx = await vite.ssrLoadModule("/src/manage/Receivers.tsx");
  None = await vite.ssrLoadModule("/src/radio/NoReceiver.tsx");
  Add = await vite.ssrLoadModule("/src/radio/setup/Add.tsx");
  ({ renderToStaticMarkup: render } = await import("react-dom/server"));
  ({ createElement: h } = await import("react"));
});
after(async () => {
  await vite?.close();
  if (cache) rmSync(cache, { recursive: true, force: true });
});

const look = async () => {};
const done = async () => {};
/** Every screen that says the tools are missing, as React draws it, by name. */
const screens = (inApp) => ({
  "Radio's first screen": render(h(None.NoneState, { kind: "nothing", tools: false, inApp, look })),
  "Find (UseDongle)": render(
    h(Rx.UseDongle, {
      dongles: [],
      tools: false,
      inApp,
      what: "Find what's on the air",
      look,
      then: done,
    }),
  ),
  "My setup's first receiver": render(
    h(Rx.FirstReceiver, { dongles: [], tools: false, inApp, taken: [], look, onAdded: done }),
  ),
  "My setup's offer": render(
    h(Add.AddOffer, { dongles: [], tools: false, inApp, taken: ["a"], look, onAdded: done }),
  ),
  "My setup's quiet line": render(
    h(Add.AddLine, { tools: false, inApp, taken: ["a"], look, onAdded: done, offered: false }),
  ),
  "Not working?": render(h(Rx.NotWorking, { tools: false, inApp })),
  "Find's scan": render(h(Rx.ToolsMissing, { inApp })),
});
const text = (html) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/\s+/g, " ");

test("in the Mac app no screen prints a brew command: each says to reinstall Wavescribe", () => {
  for (const [name, html] of Object.entries(screens(true))) {
    assert.doesNotMatch(html, /brew/i, name);
    assert.match(text(html), /[Rr]einstall Wavescribe, and report it if it happens again\./, name);
  }
  assert.match(
    text(screens(true)["Find (UseDongle)"]),
    /Wavescribe can't see USB receivers yet: the app's own receiver tools couldn't be found\./,
  );
  assert.match(
    text(screens(true)["Find's scan"]),
    /Scanning needs the app's own receiver tools, which couldn't be found/,
  );
});

test("outside the app the same screens still name the command that installs the tools", () => {
  for (const [name, html] of Object.entries(screens(false))) {
    assert.match(html, /<code>brew install librtlsdr<\/code>/, name);
    assert.doesNotMatch(text(html), /[Rr]einstall Wavescribe/, name);
  }
});

const SRC = new URL("../src/", import.meta.url).pathname;
const files = (dir) =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : /\.tsx?$/.test(f) ? [p] : [];
  });

test("every place that draws one of them says whether it is the Mac app", () => {
  const tags =
    /<(UseDongle|FirstReceiver|NotWorking|ToolsMissing|NoneState|AddOffer|AddLine)\b[\s\S]*?\/>/g;
  let seen = 0;
  for (const f of files(SRC)) {
    for (const m of readFileSync(f, "utf8").matchAll(tags)) {
      seen++;
      assert.match(m[0], /\binApp=\{/, `${f.slice(SRC.length)}: ${m[0].slice(0, 80)}`);
    }
  }
  assert.ok(seen >= 11, `found ${seen}`);
  // from what the server says: the radio view's tools, or the receivers view's mac_app
  const src = (f) => readFileSync(join(SRC, f), "utf8");
  for (const f of ["radio/Screen.tsx", "radio/List.tsx"])
    assert.match(src(f), /inApp=\{!!v\.tools\?\.mac_app\}/, f);
  assert.match(src("radio/setup/MySetup.tsx"), /const inApp = !!rv\?\.mac_app;/);
  // and the command is written in one file only, each time beside its in-app words
  const brewing = files(SRC)
    .filter((f) => /brew install/.test(readFileSync(f, "utf8")))
    .map((f) => f.slice(SRC.length));
  assert.deepEqual(brewing, ["manage/Receivers.tsx"]);
});
