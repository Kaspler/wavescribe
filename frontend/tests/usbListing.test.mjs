// Where no USB receiver is offered, the page says what the server knows of USB: the radio tools'
// listing failed (and why, the tool's own line under Details), macOS itself sees a receiver the
// tools can't reach, or macOS sees none (what to check, without blaming anyone who has none yet).
// A listing that worked, where macOS can't tell, keeps the words it always had. Radio's first
// screen, Find and My setup's offer say the same. Made-up programs and lines only.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { noneNote } from "../src/radio/none.ts";
import { NO_USB, UNSEEN, usbNote, usbOf } from "../src/radio/usb.ts";

// usb.ts imports its neighbours without an extension, as the page's build does
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

const DYLD = "dyld[4242]: Library not loaded: @rpath/librtlsdr.0.dylib";
const MISSING = {
  error: "a part of the radio tools is missing; reinstall Wavescribe",
  detail: DYLD,
};
const usb = (o) => usbOf({ usb_held: [], ...o });

test("the server's words beside the receivers it lists are read, and nothing else is made up", () => {
  assert.deepEqual(
    usbOf({
      listing: MISSING,
      usb_seen: 2,
      usb_held: [
        { program: "sdrpp", pid: 4321, other_wavescribe: false },
        { program: "rtl_power", other_wavescribe: true },
      ],
    }),
    { listing: MISSING, seen: 2, held: ["sdrpp", "another Wavescribe"] },
  );
  assert.deepEqual(usbOf({ usb_seen: null, usb_held: [] }), NO_USB);
  assert.deepEqual(usbOf({}), NO_USB, "an older server: nothing known");
  assert.equal(usbOf({ listing: { error: "" } }).listing, null, "no reason, no failure");
  assert.deepEqual(usbOf({ listing: { error: "the listing tool failed" } }).listing, {
    error: "the listing tool failed",
    detail: "",
  });
  assert.equal(usbOf({ usb_seen: "2" }).seen, null);
});

test("the radio view carries them with the receivers it lists", async () => {
  const { radioView } = await import("../src/radio/data.ts");
  globalThis.fetch = async () =>
    Response.json({
      bands: [],
      heard: [],
      policies: {},
      receivers: [],
      dongles: [],
      listing: MISSING,
      usb_seen: 1,
      usb_held: [],
    });
  assert.deepEqual((await radioView()).usb, { listing: MISSING, seen: 1, held: [] });
  globalThis.fetch = async () =>
    Response.json({ bands: [], heard: [], policies: {}, receivers: [] });
  assert.equal((await radioView()).usb, undefined, "a view that lists none says nothing of USB");
});

test("each case, word for word", () => {
  // The listing worked and macOS can't tell (not a Mac, or its registry unread): nothing more.
  assert.equal(usbNote(usb({ usb_seen: null })), null);
  // macOS sees none: still "plug one in", and what to check for whoever has one plugged in.
  assert.deepEqual(usbNote(usb({ usb_seen: 0 })), { kind: "unseen", text: UNSEEN });
  assert.equal(
    UNSEEN,
    "If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or the hub.",
  );
  // macOS sees one; the tools failed, another program holds it, or the tools just don't find it.
  assert.deepEqual(usbNote(usb({ usb_seen: 1, listing: MISSING })), {
    kind: "unreachable",
    text: "The Mac sees a receiver, but Wavescribe can't reach it: a part of the radio tools is missing; reinstall Wavescribe.",
    detail: DYLD,
  });
  for (const error of [
    "the receiver listing took longer than 3 seconds",
    "macOS didn't let it reach USB",
    "the listing tool failed",
  ]) {
    assert.equal(
      usbNote(usb({ usb_seen: 2, listing: { error, detail: "" } })).text,
      `The Mac sees a receiver, but Wavescribe can't reach it: ${error}.`,
    );
  }
  assert.deepEqual(usbNote(usb({ usb_seen: 1, usb_held: [{ program: "sdrpp", pid: 4321 }] })), {
    kind: "unreachable",
    text: "The Mac sees a receiver, but Wavescribe can't reach it: another program holds it (sdrpp).",
    detail: "",
  });
  assert.equal(
    usbNote(usb({ usb_seen: 1, usb_held: [{ program: "rtl_sdr", other_wavescribe: true }] })).text,
    "The Mac sees a receiver, but Wavescribe can't reach it: another program holds it (another Wavescribe).",
  );
  assert.equal(
    usbNote(usb({ usb_seen: 1 })).text,
    "The Mac sees a receiver, but Wavescribe can't reach it: the radio tools don't find it.",
  );
  // The listing failed, and macOS sees none or can't tell: the failure, with the tool's line.
  for (const seen of [null, 0]) {
    assert.deepEqual(usbNote(usb({ usb_seen: seen, listing: MISSING })), {
      kind: "failed",
      text: "Wavescribe couldn't ask USB for receivers: a part of the radio tools is missing; reinstall Wavescribe.",
      detail: DYLD,
    });
  }
});

test("Radio's first screen keeps its head for whoever has none, and says the failure in its place", () => {
  const plain = {
    head: "No receiver is plugged in.",
    rest: "Plug one in and it shows up here within a few seconds, ready to use in one press.",
  };
  assert.deepEqual(noneNote("nothing", [], [], null), plain);
  assert.deepEqual(noneNote("nothing", [], [], usbNote(usb({ usb_seen: 0 }))), {
    head: "No receiver is plugged in.",
    rest: "Plug one in and it shows up here within a few seconds. If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or the hub.",
  });
  assert.deepEqual(noneNote("nothing", [], [], usbNote(usb({ listing: MISSING }))), {
    head: "Wavescribe couldn't ask USB for receivers: a part of the radio tools is missing; reinstall Wavescribe.",
    rest: "",
    detail: DYLD,
  });
  // Receivers set up and unplugged: their own words, whatever USB says.
  assert.equal(
    noneNote("unplugged", ["A"], [], usbNote(usb({ listing: MISSING }))).head,
    "Receiver A isn't plugged in.",
  );
});

// -- the screens as React draws them ----------------------------------------------------------

let vite, cache, render, h, None, Rx;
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
  None = await vite.ssrLoadModule("/src/radio/NoReceiver.tsx");
  Rx = await vite.ssrLoadModule("/src/manage/Receivers.tsx");
  ({ renderToStaticMarkup: render } = await import("react-dom/server"));
  ({ createElement: h } = await import("react"));
});
after(async () => {
  await vite?.close();
  if (cache) rmSync(cache, { recursive: true, force: true });
});

const text = (html) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/\s+/g, " ");
const look = async () => {};
const screens = (u) => ({
  first: render(
    h(None.NoneState, { kind: "nothing", dongles: [], tools: true, usb: usbOf(u), look }),
  ),
  find: render(
    h(Rx.UseDongle, {
      dongles: [],
      tools: true,
      usb: usbOf(u),
      what: "Show it here",
      look,
      then: async () => {},
    }),
  ),
  setup: render(
    h(Rx.FirstReceiver, {
      dongles: [],
      tools: true,
      usb: usbOf(u),
      taken: [],
      look,
      onAdded: async () => {},
    }),
  ),
});
/** What a screen says before its Details fold, and the fold, if any. */
const parts = (html) => {
  const at = html.indexOf('<details class="fold adv"><summary>');
  const fold = at < 0 ? "" : html.slice(at, html.indexOf("</details>", at));
  return {
    said: text(at < 0 ? html : html.slice(0, at)),
    fold: fold && text(fold),
    closed: !/<details[^>]*\sopen/.test(fold),
  };
};

test("a failed listing is said in place of no receiver, with the tool's line under a closed Details", () => {
  for (const [name, html] of Object.entries(screens({ listing: MISSING, usb_seen: null }))) {
    const { said, fold, closed } = parts(html);
    assert.match(
      said,
      /Wavescribe couldn't ask USB for receivers: a part of the radio tools is missing; reinstall Wavescribe\./,
      name,
    );
    assert.doesNotMatch(said, /No receiver is plugged in|Plug in a small USB radio receiver/, name);
    assert.ok(!said.includes(DYLD), `${name}: the raw line waits under Details`);
    assert.match(fold, /Details/, name);
    assert.ok(fold.includes(DYLD), name);
    assert.ok(closed, `${name}: Details starts closed`);
  }
});

test("macOS sees one the tools can't reach: said so, with the reason; both see it: the usual offer", () => {
  for (const [name, html] of Object.entries(
    screens({ usb_seen: 1, usb_held: [{ program: "sdrpp", pid: 4321 }] }),
  )) {
    assert.match(
      parts(html).said,
      /The Mac sees a receiver, but Wavescribe can't reach it: another program holds it \(sdrpp\)\./,
      name,
    );
    assert.doesNotMatch(
      html,
      /No receiver is plugged in|Plug in a small USB radio receiver|<summary>[^<]*Details/,
      name,
    );
  }
  const dongles = [{ serial: "WS00AB01", vendor: "Example", product: "Stick" }];
  const html = render(
    h(None.NoneState, { kind: "nothing", dongles, tools: true, usb: usbOf({ usb_seen: 1 }), look }),
  );
  assert.match(text(html), /A USB receiver is plugged in, not in use yet\./);
  assert.match(text(html), /Use it and show it here/);
  assert.doesNotMatch(html, /can't reach it|the Mac itself/);
});

test("macOS sees none: plug one in, then what to check; macOS can't tell and the listing worked: as before", () => {
  const unseen = screens({ usb_seen: 0 });
  assert.match(
    text(unseen.first),
    /No receiver is plugged in\. Plug one in and it shows up here within a few seconds\. If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or the hub\./,
  );
  for (const name of ["find", "setup"]) {
    assert.match(
      text(unseen[name]),
      /says which to buy\. If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or the hub\./,
      name,
    );
  }
  const before = screens({ usb_seen: null });
  assert.match(
    text(before.first),
    /No receiver is plugged in\. Plug one in and it shows up here within a few seconds, ready to use in one press\./,
  );
  for (const [name, html] of Object.entries(before))
    assert.doesNotMatch(html, /the Mac itself|couldn't ask USB|can't reach it/, name);
});

test("a plugged-in receiver is shown by the server's name for it, never a maker and product the page glues together, but from an older server", () => {
  const page = readFileSync(new URL("../src/manage/Receivers.tsx", import.meta.url), "utf8");
  assert.match(
    page,
    /\{d\.name \|\| \[d\.vendor \|\| d\.maker, d\.product \|\| d\.model\]\.filter\(Boolean\)\.join\(" "\)\}/,
  );
  for (const f of ["radio/AddReceiver.tsx", "radio/setup/MySetup.tsx", "journey/Journey.tsx"]) {
    assert.doesNotMatch(
      readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8"),
      /\.vendor\b|\.product\b/,
      `${f} names no receiver itself`,
    );
  }
});
