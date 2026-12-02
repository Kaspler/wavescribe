// Setting a receiver aside for another program (POST /api/manage/receivers/<id>/set-aside), and
// using it again: its chip, lane and card say it calmly and nothing is lit; what will stop is said
// before the person confirms, what stopped after; a refusal because of it is in the page's words.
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
const A = await import("../src/radio/aside.ts");
const { jobOf, jobsOf, keptState } = await import("../src/radio/words.ts");
const { seenTrouble, troublesOf } = await import("../src/radio/trouble.ts");
const { rxMenuItems } = await import("../src/radio/rxitems.ts");
const { refusedBar } = await import("../src/radio/moved.ts");
const { busyWith, hearView, laneHears } = await import("../src/radio/ear.ts");
const { barRefusalWords, stoppedWords } = await import("../src/components/playingBar.ts");
const { startWords } = await import("../src/radio/look.ts");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const rx = (o = {}) => ({
  id: "b",
  busy_code: null,
  held_elsewhere: null,
  scanning: false,
  looking: false,
  stations: [],
  state: null,
  trouble: null,
  ...o,
});
const live = () => false;
const ctx = (o = {}) => ({
  band: { id: "air", name: "Aircraft" },
  watches: true,
  look: { chosen: ["Aircraft"] },
  otherScan: null,
  paused: false,
  aside: true,
  ...o,
});
const keys = (items) => items.map((i) => i.key);

test("set aside: its state is read before another program holding it; not a trouble, nothing lit, it can't be moved", () => {
  const held = { program: "Example SDR", wavescribe: false };
  assert.equal(
    seenTrouble(rx({ state: "set_aside", held_elsewhere: held, busy_code: null })),
    null,
  );
  assert.equal(
    seenTrouble(rx({ held_elsewhere: held })),
    "busy",
    "held without being set aside is still in use elsewhere",
  );
  assert.deepEqual(troublesOf({}, [rx({ state: "set_aside", held_elsewhere: held })]), {});
  const job = jobOf(
    rx({
      state: "set_aside",
      held_elsewhere: held,
      stations: [{ id: "s1", name: "Valley Example", mhz: 92.4, running: false }],
    }),
    live,
    null,
    true,
  );
  assert.equal(job.words, "set aside");
  assert.equal(job.movable, false);
  assert.equal(job.trouble, null);
  assert.equal(job.aside.line, "Set aside: Wavescribe isn't using it.");
  assert.equal(job.aside.sentence, "Receiver B is set aside for another program.");
  assert.match(
    job.aside.next,
    /^Example SDR has it now\. Its stations wait for it, or another receiver writes them where one hears them\. Use it again to take it back\.$/,
  );
  assert.match(
    jobOf(rx({ state: "set_aside" }), live).aside.next,
    /^Another program can use it now\. Use it again/,
  );
  // Hear on it waits until it is used again, and a click in its lane doesn't hear
  const busy = busyWith(job);
  assert.deepEqual(busy, {
    sentence: "Receiver B is set aside for another program.",
    back: false,
    until: "in use again",
  });
  assert.equal(
    laneHears({
      ear: true,
      paused: false,
      moving: false,
      busy,
      cls: "broadcast",
      ghost: false,
      policies: {},
    }),
    false,
  );
  // its kept station waits, in the server's words
  const k = {
    id: "s1",
    name: "Valley Example",
    waiting: "held",
    waiting_on: "b",
    waiting_why: "Receiver B is set aside: Wavescribe isn't using it.",
  };
  assert.equal(
    keptState(k, false).words,
    "Waiting: Receiver B is set aside: Wavescribe isn't using it.",
  );
  assert.equal(
    jobsOf([rx({ state: "set_aside" })], [k], () => null, live).b.aside.next.includes(
      "Its stations wait",
    ),
    true,
  );
});

test("before the person confirms: what setting it aside would stop there, from what the page sees", () => {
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
  assert.deepEqual(A.asideWillStop(rx(), job(), [], false), []);
  assert.equal(
    A.asideAsk("b", []).text,
    "Wavescribe lets go of it and doesn't open it until you use it again, a restart included. Nothing runs on it now.",
  );
  assert.equal(A.asideAsk("b", []).lead, "Set Receiver B aside so another program can use it?");
  const st = [
    { id: "s1", name: "Valley Example", mhz: 92.4, running: true },
    { id: "s2", name: "Harbour Example", mhz: 92.9, running: true },
  ];
  const will = A.asideWillStop(
    rx({ looking: true, stations: st }),
    job({ hearing: "you hear 92.4 on it" }),
    [{ id: "s2", name: "Harbour Example", pinned: "b" }],
    false,
  );
  assert.deepEqual(will, [
    "its part of the look around, which another receiver takes on",
    "what you hear on it",
    "writing Valley Example and Harbour Example there: another receiver that hears Valley Example takes it on, or it waits; Harbour Example, pinned to it, waits for it",
  ]);
  assert.deepEqual(
    A.asideWillStop(
      rx({ stations: st }),
      job(),
      [
        { id: "s1", pinned: "b" },
        { id: "s2", pinned: "b" },
      ],
      false,
    ),
    ["writing Valley Example and Harbour Example there: pinned to it, they wait for it"],
  );
  assert.deepEqual(A.asideWillStop(rx({ stations: st }), job(), [], false), [
    "writing Valley Example and Harbour Example there: another receiver that hears them takes them on, or they wait",
  ]);
  assert.deepEqual(A.asideWillStop(rx({ busy_code: "live" }), job(), [], false), [
    "tuning it by hand",
  ]);
  assert.deepEqual(A.asideWillStop(rx({ busy_code: "monitor" }), job(), [], true), [
    "what you hear on it",
    "the test of its antenna",
  ]);
  assert.deepEqual(
    A.asideWillStop(rx({ busy_code: "watch", stations: [st[0]] }), job(), [], false),
    ["the band watch on it"],
  );
  assert.deepEqual(A.asideWillStop(rx({ scanning: true, busy_code: "scan" }), job(), [], false), [
    "the scan",
  ]);
  // Check my setup running on it (the server stops it: stopped gains "check")
  assert.deepEqual(A.asideWillStop(rx({ busy_code: "check" }), job(), [], false), [
    "the check of its setup",
  ]);
});

test("while the server lets go of it, the line says so; after, what it stopped, with Use it again", () => {
  const w = A.asideWorkingBar("b", true);
  assert.equal(w.lead, "Setting Receiver B aside…");
  assert.deepEqual(w.acts, []);
  assert.match(w.rest[0], /a few seconds/);
  const done = A.asideBar("b", true, ["look", "station", "hear"]);
  assert.equal(done.lead, "Receiver B is set aside: Wavescribe isn't using it.");
  assert.equal(
    done.rest[0],
    "It stopped its part of the look around (another receiver took it on), writing its stations (each is written by another receiver that hears it, or waits) and what you heard on it.",
  );
  assert.deepEqual(
    done.acts.map((a) => [a.act, a.label]),
    [[{ kind: "back", rx: "b" }, "Use it again"]],
  );
  assert.equal(done.label, "What setting Receiver B aside did");
  assert.equal(A.asideBar("b", true, []).rest[0], "Nothing was running on it.");
  assert.equal(A.asideBar("b", true, ["check"]).rest[0], "It stopped the check of its setup.");
  const back = A.asideBar("b", false, []);
  assert.equal(back.lead, "Receiver B is in use again.");
  assert.deepEqual(back.acts, []);
  assert.equal(A.asideWorkingBar("b", false).lead, "Using Receiver B again…");
});

test("the receiver menu: Set aside… last, asking first; set aside, Use it again and why the rest waits", () => {
  const free = {
    words: "free",
    writing: [],
    showing: [],
    movable: true,
    free: true,
    hearing: null,
    trouble: null,
  };
  const items = rxMenuItems("b", free, ctx());
  assert.deepEqual(keys(items), ["now", "watch", "look", "test", "aside"]);
  assert.equal(items.at(-1).title, "Set aside…");
  assert.equal(items.at(-1).need, null);
  assert.match(items.at(-1).line, /another program can use it/);
  // an older server can't: left out, not greyed
  assert.deepEqual(keys(rxMenuItems("b", free, ctx({ aside: false }))), [
    "now",
    "watch",
    "look",
    "test",
  ]);
  // while one is being set aside or taken back, it says to wait a moment
  assert.match(rxMenuItems("b", free, ctx({ acting: true })).at(-1).need.say, /a moment/);
  // not plugged in: still only Remove…
  const gone = {
    ...free,
    words: "unplugged",
    movable: false,
    free: false,
    trouble: {
      kind: "unplugged",
      word: "unplugged",
      sentence: "Receiver B isn't plugged in.",
      next: "",
      stations: false,
    },
  };
  assert.deepEqual(keys(rxMenuItems("b", gone, ctx())), ["now", "remove"]);
  // set aside
  const aside = jobOf(rx({ state: "set_aside" }), live);
  const its = rxMenuItems("b", aside, ctx());
  assert.deepEqual(keys(its), ["now", "back", "watch", "look", "test"]);
  assert.equal(its[0].title, "Set aside");
  assert.equal(its[0].current, true);
  assert.equal(its[1].title, "Use it again");
  assert.equal(its[1].need, null);
  for (const it of its.slice(2))
    assert.equal(it.need.say, "Receiver B is set aside for another program. Use it again first.");
  const m = src("radio/RxMenu.tsx");
  assert.match(
    m,
    /aside: \(\) => \{\s+ask\(rx\.id\);\s+return false;\s+\}/,
    "Set aside… asks first, where it was pressed",
  );
  assert.match(m, /const acts = useRxActs\(menu\.of, o, setAsk\);/, "the menu asks in the menu");
  assert.match(m, /const acts = useRxActs\(id, o, setAsk\);/, "Selected asks in Selected");
  assert.match(
    m,
    /<MenuItem\s+data-confirm\s+className="rd-mi-yes"[^>]*onSelect=\{\(\) => \{\s+o\.onAside\(rx\.id, true\);\s+menu\.close\(true\);\s+\}\}\s*>/,
  );
  assert.match(
    m,
    /if \(ask\) menu\.box\.current\?\.querySelector<HTMLElement>\("\[data-confirm\]"\)\?\.focus\(\)/,
  );
  assert.match(m, /back: \(\) => \{\s+o\.onAside\(rx\.id, false\);\s+return true;\s+\}/);
  assert.match(m, /aside: rx\.state !== undefined,/);
});

test("a refusal because it is set aside: the server's sentence as it comes, and where Use it again is", () => {
  const msg = "Receiver B is set aside: Wavescribe isn't using it. Use it again first.";
  const where = "You'll find Use it again in the receiver's menu, beside its chip.";
  assert.equal(A.asideRefusal(msg), `${msg} ${where}`);
  assert.equal(
    A.asideRefusal(
      "Receiver B is set aside: Wavescribe isn't using it. Use it again first, to hear it there.",
    ),
    `Receiver B is set aside: Wavescribe isn't using it. Use it again first, to hear it there. ${where}`,
  );
  assert.equal(
    A.asideRefusal(
      "No receiver is free to look around: receiver B is set aside for another program",
    ),
    `No receiver is free to look around: receiver B is set aside for another program. ${where}`,
  );
  assert.match(
    A.asideRefusal(""),
    /^That receiver is set aside: Wavescribe isn't using it\. Use it again first\. You'll find/,
  );
  assert.equal(barRefusalWords({ code: "set_aside", message: msg }, "92.4"), A.asideRefusal(msg));
  const bar = refusedBar("b", 150, { status: 400, code: "set_aside", message: msg, data: {} });
  assert.equal(bar.lead, "Receiver B stays: it is set aside for another program.");
  assert.deepEqual(
    bar.acts.map((a) => a.act),
    [{ kind: "back", rx: "b" }],
  );
  // the ear: refused, or stopped as its receiver was set aside
  const m = {
    asking: null,
    refusal: { mhz: 92.4, code: "set_aside", message: msg, status: 400, nearest: null },
    ear: null,
    sound: false,
  };
  assert.equal(hearView(m, 92.4, "92.4").words, A.asideRefusal(msg));
  const ear = { mhz: 92.4, receiver: "b", stopped: "set_aside" };
  assert.equal(
    hearView({ asking: null, refusal: null, ear, sound: false }, 92.4, "92.4").words,
    "No receiver on 92.4 now: receiver B was set aside for another program.",
  );
  assert.equal(
    stoppedWords(ear, "92.4"),
    "No receiver on 92.4 now: receiver B was set aside for another program.",
  );
});

test("look around: the receivers it skips, set aside, are said", () => {
  const la = { free: ["a"], set_aside: ["b"], estimate_s: null, estimate_kind: null };
  assert.match(
    startWords(la, []),
    /^With A\. B is set aside for another program, so it isn't used\./,
  );
  assert.match(
    startWords({ ...la, free: [], set_aside: ["b", "c"] }, []),
    /^No receiver is free just now: it waits for one\. B and C are set aside for another program, so they aren't used\./,
  );
  assert.match(
    src("radio/LookAround.tsx"),
    /e instanceof Refused && e\.code === "set_aside"\s+\? asideRefusal\(e\.message\)/,
  );
});

test("on the screen: the line beside the receivers while it works and after; chip, lane, scale and card say it", () => {
  const s = src("radio/Screen.tsx");
  // working first, then what stopped, then the views asked again
  assert.match(
    s,
    /showBar\(asideWorkingBar\(id, on\), id, null\);\n\s+try \{\n\s+const r = await setAside\(id, on\);\n\s+setActing\(false\);\n\s+showBar\(asideBar\(id, on, r\.stopped\), id, null\);/,
  );
  assert.match(s, /if \(a\.kind === "back"\) return asideGo\(a\.rx, false\);/);
  assert.match(s, /const lamp = aside\s+\? "off"\s+:/, "nothing lit: the person chose it");
  assert.match(
    s,
    /<span className="rd-rxt aside">\s*<span className="sr-only">: <\/span>set aside\s*<\/span>/,
  );
  const lane = src("radio/Lane.tsx");
  assert.match(
    lane,
    /const held = !!p\.job\.trouble \|\| !!p\.job\.aside;/,
    "its lane asks for no picture",
  );
  assert.match(lane, /<b>\{aside\.line\}<\/b>/);
  assert.match(
    lane,
    /\{p\.onUseAgain && \(\s*<button\s+type="button"\s+className="btn btn-secondary btn-sm rd-gone-rm"\s+onClick=\{p\.onUseAgain\}/,
  );
  const map = src("radio/Map.tsx");
  assert.match(
    map,
    /job\?\.aside\s+\? `\$\{job\.aside\.sentence\} It can't be moved until you use it again\.`/,
  );
  const panel = src("radio/Panel.tsx");
  // Use it again is the receiver's own item in Selected, as in its menu (one list: RxMenu.tsx)
  assert.match(panel, /\{p\.rxActs && <RxActions id=\{rx\.id\} \{\.\.\.p\.rxActs\} skipNow \/>\}/);
  assert.doesNotMatch(panel, /onUseAgain/);
  const list = src("radio/List.tsx");
  assert.match(
    list,
    /if \(job\.aside\)\s+return \{\s+key: rx\.id,\s+title,\s+lamp: "off",\s+line: job\.aside\.sentence/,
  );
  assert.match(
    src("radio/data.ts"),
    /manage<\{ stopped\?: unknown \}>\(\s*"POST",\s+`\/receivers\/\$\{encodeURIComponent\(id\)\}\/set-aside`,\s+\{ on \},?\s*\)/,
  );
  assert.match(src("radio/Guard.tsx"), /aria-label=\{bar\.label \?\? "What the last move did"\}/);
  for (const f of ["radio/aside.ts"]) assert.doesNotMatch(src(f), /encrypt|\.play\(/i);
});
