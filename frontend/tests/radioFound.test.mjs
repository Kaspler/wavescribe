// Found (found.ts, FoundList.tsx), Save (SaveHere.tsx), the achievements count in the receivers'
// row, and a receiver's own scan drawn in its lane (sweep.ts scanLane). Made-up places and names.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { foundBands, foundListOf, foundName, foundRowOf, foundState } from "../src/radio/found.ts";
import { scanJobOf } from "../src/radio/look.ts";
import { scanLane, scanShare } from "../src/radio/sweep.ts";
import { rxMenuItems } from "../src/radio/rxitems.ts";

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const row = (o) => ({
  id: 145_500_000,
  freq_hz: 145_500_000,
  band: "2m",
  kind: "narrow",
  privacy: "amateur",
  words: null,
  name: null,
  state: "here",
  new: false,
  first_seen: 10,
  last_seen: 20,
  last_active: 20,
  mark: 3,
  saved: null,
  ...o,
});
const at = (t) => `t${t}`;

test("Found's answer is read newest first as sent; a row it can't read is left out", () => {
  const l = foundListOf({
    found: [
      row({ words: "speech, sounds like French" }),
      { band: "x" },
      row({
        id: 98_300_000,
        freq_hz: 98_300_000,
        band: "fm",
        state: "saved",
        saved: { t: 30, name: "Hill test", note: null },
      }),
    ],
    total: 7,
    offset: 0,
    limit: 200,
  });
  assert.equal(l.rows.length, 2);
  assert.equal(l.total, 7);
  assert.equal(l.rows[0].mhz, 145.5);
  assert.equal(foundListOf({}), null);
  assert.equal(foundRowOf({ id: 1, freq_hz: 1, state: "odd" }).state, "seen");
  assert.deepEqual(foundBands(l.rows), ["2m", "fm"]);
});

test("each row's state as a label, and its name: the one given, else its words", () => {
  assert.equal(foundState(foundRowOf(row({})), at), "on the air");
  assert.equal(foundState(foundRowOf(row({ state: "active" })), at), "on the air");
  assert.equal(foundState(foundRowOf(row({ state: "quiet" })), at), "quiet");
  assert.equal(
    foundState(foundRowOf(row({ state: "ghost", last_seen: 1402 })), at),
    "not seen since t1402",
  );
  assert.equal(
    foundState(foundRowOf(row({ state: "seen", last_seen: null })), at),
    "not seen just now",
  );
  assert.equal(
    foundState(foundRowOf(row({ state: "saved", saved: { t: 1 } })), at),
    "saved by you",
  );
  assert.equal(
    foundState(foundRowOf(row({ saved: { t: 1, name: "Mine" } })), at),
    "on the air · saved by you",
  );
  assert.equal(
    foundName(foundRowOf(row({ words: "speech, sounds like French" }))),
    "speech, sounds like French",
  );
  assert.equal(
    foundName(
      foundRowOf(row({ words: "speech", name: "Club net", saved: { t: 1, name: "Mine" } })),
    ),
    "Mine",
  );
  assert.equal(foundName(foundRowOf(row({}))), null);
});

test("Found's calls ask /api/v1: a band's list, Save with a name if given, Forget, Check again", async (t) => {
  const sent = [];
  const fetchWas = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = fetchWas;
  });
  globalThis.fetch = async (url, init) => {
    const body = init.body ? JSON.parse(init.body) : undefined;
    sent.push([init.method, url, body]);
    const answer =
      init.method === "POST" && url === "/api/v1/radio/found"
        ? { saved: row({ state: "saved", saved: { t: 1, name: body.name ?? null } }) }
        : init.method === "GET"
          ? { found: [row({})], total: 1, offset: 0, limit: 200 }
          : url.endsWith("/check")
            ? { look: { phase: "starting", walk: { places: [145_500_000] } } }
            : { forgot: 145_500_000, what: ["mark"] };
    return new Response(JSON.stringify(answer), { status: 200 });
  };
  const { foundCalls } = await import("../src/radio/found.ts");
  assert.equal((await foundCalls.list("2m")).rows.length, 1);
  await foundCalls.list();
  const r = await foundCalls.save(145.5, "  Club net ");
  assert.equal(r.saved.name, "Club net");
  await foundCalls.save(145.5, "  ");
  await foundCalls.forget(145_500_000);
  await foundCalls.check([145_500_000]);
  await foundCalls.check([145_500_000], ["b"]);
  assert.deepEqual(sent, [
    ["GET", "/api/v1/radio/found?limit=200&offset=0&band=2m", undefined],
    ["GET", "/api/v1/radio/found?limit=200&offset=0", undefined],
    ["POST", "/api/v1/radio/found", { mhz: 145.5, name: "Club net" }],
    ["POST", "/api/v1/radio/found", { mhz: 145.5 }],
    ["DELETE", "/api/v1/radio/found/145500000", undefined],
    ["POST", "/api/v1/radio/found/check", { ids: [145_500_000] }],
    ["POST", "/api/v1/radio/found/check", { ids: [145_500_000], receivers: ["b"] }],
  ]);
});

test("the Found tab sits beside Caught where the server lists it; ticks lead to the plan sheet, Check again and Forget", () => {
  const panel = src("radio/Panel.tsx"),
    list = src("radio/FoundList.tsx"),
    plan = src("radio/PlanSheet.tsx");
  assert.match(panel, /export type Tab = "this" \| "kept" \| "caught" \| "found";/);
  assert.match(panel, /\{fd && \(\s*<button\s+type="button"\s+role="tab"\s+id="rd-tab-found"/);
  assert.match(
    list,
    /<Button size="sm" icon="plus" onClick=\{addAll\}>\s*Add as stations\s*<\/Button>/,
  );
  assert.match(list, />\s*Check again\s*<\/Button>/);
  assert.match(list, />\s*Forget\s*<\/Button>/);
  // a click shows it, Enter or a double-click hears it
  assert.match(
    list,
    /onClick=\{\(\) => onShow\(r\.mhz\)\}\s+onDoubleClick=\{\(\) => onHear\(r\.mhz, nm\)\}/,
  );
  assert.match(
    list,
    /if \(e\.key === "Enter"\) \{\s+e\.preventDefault\(\);\s+onHear\(r\.mhz, nm\);\s+\}/,
  );
  // New only for a kind that isn't quiet until confirmed
  assert.match(list, /r\.new && r\.state !== "saved" && !quiet\(S\.kindRules, r\.privacy\)/);
  // the plan sheet opens with the ticked finds
  assert.match(plan, /const want = asked \? chosenTicks\(a, asked, policies\) : \[\];/);
  assert.match(
    plan,
    /if \(mine\) setTicked\(want\);\s*else setTicked\(sheetRows\(a, policies\)\.ticked\);/,
  );
});

test("Save is in the listening bar and in a find's panel, only where the server keeps Found", () => {
  const save = src("radio/SaveHere.tsx");
  assert.match(save, /foundCalls\.list\(null\)\.then\(\s*\(l\) => !!l,\s+\(\) => false,?\s*\)/);
  assert.match(save, /if \(!shown\) return null;/);
  assert.match(save, /placeholder=\{name \?\? "Name, if you like"\}/);
  assert.match(
    src("components/NowPlaying.tsx"),
    /\{v\.can\.step && e && <SaveHere mhz=\{e\.mhz\} name=\{v\.name \?\? null\} \/>\}/,
  );
  assert.match(
    src("radio/Panel.tsx"),
    /\{!k && <SaveHere mhz=\{p\.mhz\} name=\{name \|\| null\} \/>\}/,
  );
});

test("the achievements reached, of how many, in the receivers' row, opening their list where it is", () => {
  const note = src("radio/AchievementNote.tsx"),
    screen = src("radio/Screen.tsx");
  assert.match(note, /<span className="num">\s*\{count\.reached\} of \{count\.total\}\s*<\/span>/);
  assert.match(note, /onClick=\{openAchievements\}/);
  assert.match(note, /if \(!count \|\| !count\.total\) return null;/);
  assert.match(screen, /<AchievementsEntry count=\{ach\.count\} \/>\s*<SetupLink/);
});

test("a receiver's own scan is drawn in its lane as a look's stretch is, and said in its menu", () => {
  const fmt = (m) => m.toFixed(1);
  const s = scanJobOf({
    device: "b",
    what: "fm",
    start_mhz: 88,
    stop_mhz: 100,
    phase: "sweep",
    done: 3,
    total: 10,
    started: 5,
    spectrum: null,
    signals: [
      { freq_hz: 92_000_000, mhz: 92, privacy: "broadcast" },
      { freq_hz: 99_000_000, mhz: 99, spur: true },
      { freq_hz: 120_000_000, mhz: 120 },
    ],
  });
  const lane = scanLane(s, ["a", "b"], null, 0, fmt);
  assert.deepEqual(Object.keys(lane), ["b"]);
  assert.deepEqual(
    [lane.b.lo, lane.b.hi, lane.b.phase, lane.b.n, lane.b.of, lane.b.finds.length],
    [88, 100, "sweep", 0, 0, 1],
  );
  assert.equal(scanShare(s), 30);
  // not on the dial: nothing; ended: kept a moment once seen ending, then gone
  assert.deepEqual(scanLane(s, ["a"], null, 0, fmt), {});
  const done = { ...s, phase: "done" };
  assert.equal(scanLane(done, ["b"], 1000, 2000, fmt).b.phase, "done");
  assert.deepEqual(scanLane(done, ["b"], 1000, 9000, fmt), {});
  assert.deepEqual(scanLane(done, ["b"], null, 2000, fmt), {});
  assert.equal(scanJobOf({ device: "b", start_mhz: 5, stop_mhz: 4 }), null);
  // the menu says the stretch and how much is swept, in labels
  const job = {
    words: "scanning",
    movable: false,
    writing: [],
    showing: [],
    hearing: null,
    trouble: null,
    aside: null,
    free: false,
  };
  const items = rxMenuItems("b", job, {
    band: null,
    watches: false,
    look: null,
    otherScan: null,
    paused: false,
    scan: { range: "88.00–100.00 MHz", share: 30 },
  });
  assert.equal(items[0].line, "88.00–100.00 MHz · 30% swept · its stations wait until it ends");
  assert.match(
    src("radio/Screen.tsx"),
    /const looked = useSweeps\(look, fmtMhz, policies\),\s+sweeps = \{ \.\.\.scanned, \.\.\.looked \};/,
  );
});
