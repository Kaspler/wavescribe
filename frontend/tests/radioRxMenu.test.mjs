// What a receiver can do, from its chip or its lane on the Radio screen (radio/rxitems.ts, on the
// page's menu, lib/menu.tsx): what it does now first, shown as current; only actions the page
// already has; one that can't be done now stays pressable and says why; no Roam, no Free.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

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
const { rxMenuItems } = await import("../src/radio/rxitems.ts");

const job = (o = {}) => ({
  words: "free",
  writing: [],
  showing: [],
  movable: true,
  free: true,
  hearing: null,
  trouble: null,
  ...o,
});
const ctx = (o = {}) => ({
  band: { id: "air", name: "Aircraft" },
  watches: true,
  look: { chosen: ["Aircraft", "Ships"] },
  otherScan: null,
  paused: false,
  ...o,
});
const keys = (items) => items.map((i) => i.key);
const by = (items, k) => items.find((i) => i.key === k);

test("a free receiver: stay where it is (current), watch, look around alone, test its antenna", () => {
  const items = rxMenuItems("a", job(), ctx());
  assert.deepEqual(keys(items), ["now", "watch", "look", "test"]);
  assert.equal(items[0].title, "Stay where it is");
  assert.equal(items[0].current, true);
  assert.ok(
    items.every((i) => i.need === null),
    "everything can be done",
  );
  assert.match(by(items, "watch").title, /^Watch a band with A$/);
  assert.equal(by(items, "watch").line, "Opens Aircraft; press Watch this band there to start it.");
  assert.match(by(items, "look").title, /^Look around with A alone$/);
  assert.match(by(items, "look").line, /Aircraft and Ships by itself/);
  assert.equal(by(items, "test").title, "Test its antenna");
  assert.match(by(items, "test").line, /My setup/);
  for (const i of items) {
    assert.doesNotMatch(i.title, /roam|free/i, "no Roam, no Free");
    assert.doesNotMatch(i.line, /roam|encrypt/i);
  }
});

test("one that writes stations keeps writing them; looking around alone says why not", () => {
  const items = rxMenuItems(
    "b",
    job({ words: "writing Kestrel Nine", writing: ["Kestrel Nine"], free: false }),
    ctx(),
  );
  assert.match(items[0].line, /keeps writing Kestrel Nine where it is/);
  const look = by(items, "look");
  assert.ok(look.need, "pressable, and says why");
  assert.match(look.need.say, /Kestrel Nine.*your stations come first.*Look around for me/);
  assert.equal(by(items, "watch").need, null, "Watch this band asks about its stations itself");
});

test("what can't be done says why, and the item stays", () => {
  const off = rxMenuItems("a", job(), ctx({ band: null }));
  assert.equal(
    by(off, "watch").need.say,
    "Nothing to watch where A is now: its window is outside every band on the scale. Move A to a band where people talk now and then; its card on the scale offers Watch this band.",
  );
  // on a band where nobody talks now and then (broadcast FM): said, and never a band it isn't on
  const fm = by(rxMenuItems("a", job(), ctx({ band: null, here: "FM broadcast" })), "watch");
  assert.equal(
    fm.need.say,
    "Nothing to watch where A is now: no band in its window (FM broadcast) has people talking now and then. Move A to a band where people talk now and then; its card on the scale offers Watch this band.",
  );
  assert.equal(fm.line, "Opens a band; press Watch this band there to start it.");
  assert.match(
    by(rxMenuItems("a", job(), ctx({ otherScan: "c" })), "look").need.say,
    /Receiver C is scanning/,
  );
  assert.match(by(rxMenuItems("a", job(), ctx({ paused: true })), "look").need.say, /paused/);
  assert.match(
    by(rxMenuItems("a", job(), ctx({ look: { chosen: [] } })), "look").need.say,
    /Nothing is chosen/,
  );
  assert.match(
    by(rxMenuItems("a", job({ hearing: "you hear 446.1 on it", free: true }), ctx()), "look").need
      .say,
    /listening on A/,
  );
});

test("items the server or this Wavescribe doesn't offer are left out, not greyed", () => {
  assert.deepEqual(keys(rxMenuItems("a", job(), ctx({ watches: false, look: null }))), [
    "now",
    "test",
  ]);
});

test("a scan on it: scanning now, with the way to stop it; held by a look around: said, nothing to stop here", () => {
  const scan = rxMenuItems("a", job({ words: "scanning", movable: false, free: false }), ctx());
  assert.deepEqual(keys(scan).slice(0, 2), ["now", "stopScan"]);
  assert.equal(scan[0].title, "Scanning");
  assert.match(by(scan, "look").need.say, /scanning just now/);
  const look = rxMenuItems(
    "a",
    job({ words: "looking around", movable: false, free: false }),
    ctx(),
  );
  assert.equal(look[0].title, "Looking around");
  assert.ok(
    !keys(look).includes("stopScan"),
    "a look of all stops above the scale, where it started",
  );
  assert.match(by(look, "look").need.say, /looking around already/);
  assert.match(by(look, "watch").need.say, /once it's back/);
});

test("in trouble: the trouble is what it does now, and what can't be done says so", () => {
  const t = {
    kind: "busy",
    word: "in use elsewhere",
    sentence: "Another program has Receiver B.",
    next: "Wavescribe tries again by itself.",
    stations: false,
  };
  const items = rxMenuItems(
    "b",
    job({ words: "in use elsewhere", movable: false, free: false, trouble: t }),
    ctx(),
  );
  assert.equal(items[0].title, "In use elsewhere");
  assert.match(items[0].line, /Another program has Receiver B\. Wavescribe tries again/);
  assert.match(by(items, "look").need.say, /Another program has Receiver B/);
  assert.match(by(items, "watch").need.say, /once it's back/);
});

test("not plugged in: what it is now, and its one action, Remove…, which only opens My setup at it", () => {
  const t = {
    kind: "unplugged",
    word: "unplugged",
    sentence: "Receiver B isn't plugged in.",
    next: "Its picture comes back when it's plugged in again.",
    stations: false,
  };
  const items = rxMenuItems(
    "b",
    job({ words: "unplugged", movable: false, free: false, trouble: t }),
    ctx(),
  );
  assert.deepEqual(keys(items), ["now", "remove"], "no watch, look or test while it's gone");
  assert.equal(items[0].title, "Not plugged in");
  assert.match(items[0].line, /comes back when it's plugged in again/);
  assert.equal(items[1].title, "Remove…");
  assert.equal(items[1].need, null);
  assert.match(
    items[1].line,
    /^Opens My setup at Receiver B, where removing it says what happens to its stations before anything is done\.$/,
  );
  const menu = readFileSync(new URL("../src/radio/RxMenu.tsx", import.meta.url), "utf8");
  assert.match(
    menu,
    /remove: \(\) => \{\s+showReceiver\(rx\.id\);\s+return false;\s+\}/,
    "no removal, confirm or DELETE here",
  );
  assert.doesNotMatch(menu, /DELETE|del\(|\/receivers\//);
});

test("its lane, not plugged in: dimmed, named so, with Remove… opening My setup at it", () => {
  const lane = readFileSync(new URL("../src/radio/Lane.tsx", import.meta.url), "utf8");
  assert.match(lane, /const gone = t\?\.kind === "unplugged" \|\| !!aside;/);
  assert.match(lane, /\$\{gone \? " gone" : ""\}/);
  assert.match(
    lane,
    /<span className="rd-cap-w">Receiver \{rxName\(p\.id\)\} · not plugged in<\/span>/,
  );
  assert.match(
    lane,
    /\{gone && p\.onRemove && \(\s*<button\s+type="button"\s+className="btn btn-secondary btn-sm rd-gone-rm"\s+onClick=\{p\.onRemove\}/,
  );
  assert.doesNotMatch(lane, /DELETE|del\(|ConfirmButton/);
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  assert.match(screen, /onRemove=\{showReceiver\}/);
  assert.match(screen, /import \{ showReceiver \} from "\.\/setup\/at";/);
  const css = readFileSync(new URL("../src/radio/radio.css", import.meta.url), "utf8");
  assert.match(
    css,
    /\.rd-lane\.gone > \.rd-wf,\s+\.rd-lane\.gone > \.rd-lvl,\s+\.rd-lane\.gone > \.rd-tks \{\s+opacity: 0\.35;\s+\}/,
  );
});

test("the band offered to watch: its own where its kind may be watched (now, or behind its tick there), else the page's suggestion", () => {
  const menu = readFileSync(new URL("../src/radio/RxMenu.tsx", import.meta.url), "utf8");
  assert.match(
    menu,
    /home && talksSometimes\(home\) && offered\(S\.kindRules, home\.privacy, "watch"\)\s+\? home\s+: firstWatch\(o\.bands, \[rx\.span_mhz\], S\.kindRules\)/,
  );
});

test("the menu opens three ways with one list: its button, a secondary click, Shift+F10 or the menu key", () => {
  const menu = readFileSync(new URL("../src/lib/menu.tsx", import.meta.url), "utf8");
  assert.match(menu, /e\.key === "ContextMenu" \|\| \(e\.shiftKey && e\.key === "F10"\)/);
  assert.match(
    menu,
    /onContextMenu: \(e\) => \{\s*e\.preventDefault\(\);\s*show\(of, e\.currentTarget, \{ x: e\.clientX, y: e\.clientY \}\)/,
  );
  assert.match(menu, /role="menu"/);
  assert.match(menu, /role="menuitem"\s+tabIndex=\{-1\}/);
  assert.match(
    menu,
    /if \(e\.key !== "Escape"\) return;\s*e\.preventDefault\(\);\s*e\.stopPropagation\(\);\s*menu\.close\(true\);/,
  );
  assert.match(
    menu,
    /document\.addEventListener\("keydown", esc, true\)/,
    "wherever the focus is, and no further",
  );
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  assert.match(
    screen,
    /className="rd-rxmenu-btn"\s+\{\.\.\.rxMenu\.opener\(rx\.id, `What Receiver \$\{rxName\(rx\.id\)\} can do`\)\}/,
  );
  assert.match(
    screen,
    /onClick=\{\(\) => setSel\(\{ t: "rx", id: rx\.id \}\)\}\s+\{\.\.\.rxMenu\.context\(rx\.id\)\}/,
    "the chip keeps what it does",
  );
  assert.match(
    screen,
    /onMenu=\{\(id, from, at\) => rxMenu\.show\(id, from, at\)\}/,
    "and the lane",
  );
  const lane = readFileSync(new URL("../src/radio/Lane.tsx", import.meta.url), "utf8");
  assert.match(lane, /role="group"\s+onContextMenu=\{menuAt\}/);
  const map = readFileSync(new URL("../src/radio/Map.tsx", import.meta.url), "utf8");
  assert.match(map, /if \(p\.onMenu && isMenuKey\(e\)\)/, "the lane's handle, by keyboard");
});

test("My setup is a plain link, and a button with why while it has something to ask", async () => {
  const { setupAsks } = await import("../src/radio/none.ts");
  assert.equal(setupAsks([], []), null);
  assert.equal(setupAsks(["B"], []), "Receiver B isn't plugged in.");
  assert.equal(setupAsks([], ["C"]), "Receiver C has no antenna chosen.");
  assert.equal(
    setupAsks(["B"], ["B", "C"]),
    "Receiver B isn't plugged in; Receivers B and C have no antenna chosen.",
  );
  const link = readFileSync(new URL("../src/radio/SetupLink.tsx", import.meta.url), "utf8");
  assert.match(
    link,
    /if \(!why\)\s+return\s+\(?\s*<a className="rd-setup" href=\{SETUP_HASH\}>\s*My setup\s*<\/a>\s*\)?\s*;/,
  );
  assert.match(
    link,
    /className="btn btn-secondary btn-sm rd-setup is-ask"\s+href=\{SETUP_HASH\}\s+title=\{why\}\s+aria-describedby="rd-setup-why"/,
  );
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  assert.equal(
    screen.match(/<SetupLink why=\{setupWhy\(v, /g)?.length,
    2,
    "both places on the map screen",
  );
  assert.doesNotMatch(screen, /<a className="rd-setup"/);
  const list = readFileSync(new URL("../src/radio/List.tsx", import.meta.url), "utf8");
  assert.match(list, /\{!remote && <SetupLink why=\{why\} \/>\}/);
  // My setup itself only through SetupLink; Add a receiver beside it is a link of its own
  assert.doesNotMatch(list, /<a className="rd-setup"[^>]*>My setup</);
  // Add a receiver is the bar's own popover (plug it in, the guide, Look again; the serial number
  // behind its own link), never straight into the serial form
  assert.match(list, /\{!remote && add\}/);
  assert.match(
    list,
    /add=\{\s*v &&\s+\(?\s*<AddReceiver\s+taken=\{v\.receivers\.map\(\(rx\) => rx\.id\)\}/,
  );
  assert.doesNotMatch(list, /#\/radio\/setup\/add/);
});

test("Add a receiver, after the last chip: what the Mac sees beyond the receivers in use, by the pieces My setup uses", async () => {
  const { usbBeyond, usbNote, UNSEEN } = await import("../src/radio/usb.ts");
  // the Mac sees the two in use and nothing more: "check the plug", never "can't reach it"
  assert.deepEqual(usbNote(usbBeyond({ listing: null, seen: 2, held: [] }, 2)), {
    kind: "unseen",
    text: UNSEEN,
  });
  // one more than in use, held by another program: said so
  assert.match(
    usbNote(usbBeyond({ listing: null, seen: 3, held: ["a program"] }, 2)).text,
    /^The Mac sees a receiver, but Wavescribe can't reach it: another program holds it \(a program\)\.$/,
  );
  // macOS can't tell: nothing more than "plug one in"
  assert.equal(usbNote(usbBeyond({ listing: null, seen: null, held: [] }, 2)), null);
  assert.equal(usbBeyond({ listing: null, seen: 1, held: [] }, 3).seen, 0);
  const add = readFileSync(new URL("../src/radio/AddReceiver.tsx", import.meta.url), "utf8");
  assert.match(
    add,
    /usePoll\(\(\) => radioView\(true\), EVERY_MS, \{ on: open \}\)/,
    "asks GET /radio?dongles=1, as the view lists new ones only with none set up",
  );
  assert.match(add, /import \{ FirstReceiver \} from "\.\.\/manage\/Receivers";/);
  assert.match(add, /import \{ AddLine \} from "\.\/setup\/Add";/);
  assert.match(
    add,
    /<FirstReceiver\s+dongles=\{fresh\}\s+[^>]*usb=\{usbBeyond\(v\.usb \?\? NO_USB, plugged\)\}/,
  );
  assert.match(add, /<AddLine\s+[^>]*offered\s+\/>/, "the way by serial number, once");
  assert.doesNotMatch(add, /post\(|"\/receivers"/, "no second way to add one");
  const data = readFileSync(new URL("../src/radio/data.ts", import.meta.url), "utf8");
  assert.match(data, /dongles \? "\/radio\?dongles=1" : "\/radio"/);
  const screen = readFileSync(new URL("../src/radio/Screen.tsx", import.meta.url), "utf8");
  const bar = screen.slice(
    screen.search(/<div className="rd-rxbar" role="group" aria-label="Receivers">\n\s+\{here\.map/),
  );
  assert.ok(bar.search(/<AddReceiver\s/) > bar.indexOf("</Fragment>"), "after the last chip");
  assert.ok(bar.search(/<AddReceiver\s/) < bar.indexOf("<SetupLink "), "before My setup");
});
