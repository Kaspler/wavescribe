// Radio · Events: the map side of Caught. A row per band where something happened, at its band's
// height; a dot for each catch Caught lists, a diamond for each alert from a kept station; dots
// that would sit on each other merge with their count; one choice shared with Caught; nothing
// moves or sounds. Made-up bands, frequencies, stations and times only.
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
const E = await import("../src/radio/eventMap.ts");
const src = (f) => readFileSync(new URL(`../src/radio/${f}`, import.meta.url), "utf8");

const BANDS = [
  { id: "example-fm", name: "Example FM", start_mhz: 87.5, stop_mhz: 108 },
  { id: "example-air", name: "Example air", start_mhz: 118, stop_mhz: 137 },
  { id: "example-air-low", name: "Example air, low", start_mhz: 118, stop_mhz: 121 },
  { id: "example-talk", name: "Example talk", start_mhz: 446, stop_mhz: 446.2 },
];
const NOW = 1_800_000_000;
const catchAt = (id, mhz, ago, band = null) => ({ id, mhz, t_start: NOW - ago, band });
const spot = (catches) => ({ catches });

test("each thing goes on its band's row: the band it names, else the narrowest holding it, else its own", () => {
  assert.equal(E.rowKey(BANDS, 120, "example-air"), "example-air");
  assert.equal(E.rowKey(BANDS, 119.5), "example-air-low");
  assert.equal(E.rowKey(BANDS, 130, "not-on-the-scale"), "example-air");
  assert.equal(E.rowKey(BANDS, 300), "f:300.000");
});

test("a dot for every catch Caught holds, and nothing else of Caught's", () => {
  const evs = E.caughtEvents(
    [
      spot([catchAt(1, 130, 60, "example-air"), catchAt(2, 130, 600, "example-air")]),
      spot([catchAt(3, 96, 30)]),
    ],
    BANDS,
  );
  assert.deepEqual(
    evs.map((e) => [e.kind, e.id, e.row]),
    [
      ["caught", 1, "example-air"],
      ["caught", 2, "example-air"],
      ["caught", 3, "example-fm"],
    ],
  );
});

test("a diamond for an alert from a kept station in the range, at that station's frequency; none without a place or on private radio", () => {
  const alerts = [
    { id: 10, first_at: NOW - 600, stations: ["valley"] },
    { id: 11, first_at: NOW - 2 * 86400, stations: ["valley"] },
    { id: 12, first_at: NOW - 60, stations: ["far-away-stream"] },
    { id: 13, first_at: NOW - 60, stations: ["talk-watch"] },
  ];
  const places = { valley: 96.1, "talk-watch": 446.1 };
  const evs = E.alertEvents(
    alerts,
    (id) => places[id] ?? null,
    BANDS,
    24,
    NOW,
    (row) => row !== "example-talk",
  );
  assert.deepEqual(
    evs.map((e) => [e.kind, e.id, e.row, e.mhz]),
    [["alert", 10, "example-fm", 96.1]],
  );
  assert.equal(E.alertEvents(alerts, (id) => places[id] ?? null, BANDS, 168, NOW).length, 3);
});

test("a kept station's place: where a receiver writes it, else where it is kept, else the middle of the band it watches", () => {
  const kept = [
    { id: "a", fm_mhz: [99.9] },
    { id: "b", fm_mhz: [91.1] },
    { id: "c", watch: "example-air" },
    { id: "d", watch: [446.0, 446.2] },
    { id: "e" },
  ];
  const p = E.stationPlaces(kept, [{ stations: [{ id: "a", mhz: 100.2 }] }], BANDS);
  assert.equal(p.a, 100.2);
  assert.equal(p.b, 91.1);
  assert.ok(Math.abs(p.c - Math.sqrt(118 * 137)) < 1e-9);
  assert.ok(p.d > 446 && p.d < 446.2);
  assert.equal(p.e, undefined);
});

test("rows only where something happened, highest on the scale first, named as the page names the band", () => {
  const evs = [
    { kind: "caught", id: 1, t: NOW, mhz: 96, row: "example-fm" },
    { kind: "caught", id: 2, t: NOW, mhz: 130, row: "example-air" },
    { kind: "alert", id: 3, t: NOW, mhz: 300, row: "f:300.000" },
  ];
  assert.deepEqual(
    E.eventRows(evs, BANDS).map((r) => [r.key, r.name]),
    [
      ["f:300.000", "300.000 MHz"],
      ["example-air", "Example air"],
      ["example-fm", "Example FM"],
    ],
  );
});

test("things of one kind that would sit on each other are one dot with their count; kinds never mix", () => {
  const x = (t) => (t - (NOW - 3600)) / 10; // 360 px for the hour
  const evs = [
    { kind: "caught", id: 1, t: NOW - 600, mhz: 130, row: "r" },
    { kind: "caught", id: 2, t: NOW - 550, mhz: 130, row: "r" },
    { kind: "caught", id: 3, t: NOW - 500, mhz: 130, row: "r" },
    { kind: "caught", id: 4, t: NOW - 100, mhz: 130, row: "r" },
    { kind: "alert", id: 9, t: NOW - 560, mhz: 130, row: "r" },
  ];
  const cs = E.clusters(evs, x, 12);
  assert.deepEqual(
    cs.map((c) => [c.kind, c.items.map((e) => e.id)]),
    [
      ["caught", [1, 2, 3]],
      ["caught", [4]],
      ["alert", [9]],
    ],
  );
  assert.equal(cs[0].x, (x(NOW - 600) + x(NOW - 500)) / 2);
});

test("one choice: a dot chooses all it holds; chosen again, nothing is; a catch in Caught is chosen the same way", () => {
  const c = { kind: "caught", items: [{ id: 1 }, { id: 2 }] };
  let sel = E.choose(null, "caught", [1, 2]);
  assert.deepEqual(sel, { kind: "caught", ids: [1, 2] });
  assert.ok(E.isChosen(c, sel));
  assert.ok(E.isChosen(c, E.choose(null, "caught", [2])));
  assert.ok(!E.isChosen(c, E.choose(null, "alert", [2])));
  sel = E.choose(sel, "caught", [2, 1]);
  assert.equal(sel, null);
});

test("each dot says what it holds, its band and its times", () => {
  const t = (s) =>
    ({ "-2400": "12:40", "-1800": "12:50", "-1500": "12:55" })[String(s - NOW)] ?? "?";
  const items = [-2400, -1800, -1500].map((d, i) => ({ id: i + 1, t: NOW + d, mhz: 121.375 }));
  const f = (m) => m.toFixed(3);
  assert.equal(
    E.clusterWords({ kind: "caught", items }, "Aircraft", t, f),
    "3 caught on Aircraft, 12:40 to 12:55",
  );
  assert.equal(
    E.clusterWords({ kind: "caught", items: items.slice(0, 1) }, "Aircraft", t, f),
    "Caught on Aircraft at 12:40, 121.375 MHz",
  );
  assert.equal(
    E.clusterWords(
      { kind: "alert", items: items.slice(0, 1) },
      "FM radio",
      t,
      f,
      () => "Valley Example",
    ),
    "Alert from Valley Example at 12:40",
  );
  assert.equal(
    E.clusterWords({ kind: "alert", items: items.slice(0, 2) }, "FM radio", t, f),
    "2 alerts on FM radio, 12:40 to 12:50",
  );
});

test("what the map holds, and a calm sentence when it holds nothing, with what would put something there", () => {
  const evs = [
    { kind: "caught", row: "a" },
    { kind: "caught", row: "a" },
    { kind: "caught", row: "b" },
    { kind: "alert", row: "c" },
  ];
  assert.equal(
    E.countWords(evs, 24),
    "3 caught on 2 bands in the last day · 1 alert from your stations",
  );
  assert.equal(E.countWords([], 1), "Nothing caught in the last hour");
  // what else is on the map is counted too, so the line never says "nothing" over marks
  const seen = [91.3, 91.7, 91.7].map((mhz, i) => ({
    kind: "seen",
    id: -1 - i,
    t: NOW - 60,
    mhz,
    row: "example-fm",
  }));
  const said = { kind: "said", id: -9, t: NOW - 60, count: 3, mhz: 446.00625, row: "example-talk" };
  const air = [
    {
      kind: "writing",
      id: -10,
      t: NOW - 600,
      end: NOW,
      mhz: 96.1,
      row: "example-fm",
      station: "valley",
    },
    {
      kind: "writing",
      id: -11,
      t: NOW - 60,
      end: NOW,
      mhz: 96.1,
      row: "example-fm",
      station: "valley",
    },
  ];
  const over = { kind: "overload", id: -12, t: NOW - 60, mhz: 96, row: "example-fm" };
  assert.equal(E.countWords(seen, 24), "2 signals seen · nothing caught in the last day");
  assert.equal(
    E.countWords([said, ...air, over], 1),
    "Something said 3 times · 1 of your stations on the air · a receiver overloaded once · nothing caught in the last hour",
  );
  assert.equal(
    E.countWords([...evs, ...seen], 168),
    "3 caught on 2 bands in the last week · 1 alert from your stations · 2 signals seen",
  );
  const none = E.mapEmptyWords(168, null);
  assert.match(none, /^Nothing caught in the last week\. A watch on a band writes down/);
  assert.match(
    E.mapEmptyWords(24, "C is watching Example air"),
    /C is watching Example air: whatever it writes down shows here/,
  );
  assert.match(
    E.mapEmptyWords(24, null, { band: "Example air", speech: true }),
    /^Nothing caught on Example air with speech in the last day\./,
  );
  for (const s of [none, E.mapEmptyWords(24, "C is watching Example air")])
    assert.doesNotMatch(s, /private|walkie|encrypt/i);
});

test("the times along the top: every 10 minutes, 3 hours or day, on the clock, newest first", () => {
  const now = 1_800_003_000; // 1_800_000_000 is a multiple of 10 800 and of 600
  assert.deepEqual(E.axisTicks(1, now, 0).slice(0, 2), [
    now - (now % 600),
    now - (now % 600) - 600,
  ]);
  const day = E.axisTicks(24, now, 0);
  assert.ok(day.every((t) => t % 10800 === 0) && day.length === 8);
  const week = E.axisTicks(168, now, 3600);
  assert.ok(week.every((t) => (t + 3600) % 86400 === 0) && week.length === 7);
});

test("the keys between dots: along a row, to the nearest in time above or below, to a row's ends", () => {
  const rows = [[{ x: 10 }, { x: 200 }], [], [{ x: 50 }, { x: 180 }, { x: 300 }]];
  assert.deepEqual(E.nextDot(rows, [0, 0], "ArrowRight"), [0, 1]);
  assert.equal(E.nextDot(rows, [0, 1], "ArrowRight"), null);
  assert.deepEqual(E.nextDot(rows, [0, 1], "ArrowDown"), [2, 1]);
  assert.deepEqual(E.nextDot(rows, [2, 2], "ArrowUp"), [0, 1]);
  assert.deepEqual(E.nextDot(rows, [2, 0], "End"), [2, 2]);
  assert.equal(E.nextDot(rows, [0, 0], "ArrowUp"), null);
  assert.equal(E.nextDot(rows, [0, 0], "a"), null);
});

test("where the server keeps what happened: its alerts and the rest by row, something said never with words, receivers on their own side", () => {
  const ans = {
    since: NOW - 86400,
    until: NOW,
    bucket_s: 300,
    bands: [
      {
        band: "example-talk",
        lo_hz: 446e6,
        hi_hz: 446.2e6,
        privacy: "private",
        events: [
          {
            kind: "said",
            t_start: NOW - 900,
            t_end: NOW - 890,
            count: 3,
            freq_hz: 446_006_250,
            band: "example-talk",
            privacy: "private",
          },
          {
            kind: "caught",
            t_start: NOW - 800,
            t_end: NOW - 790,
            count: 1,
            freq_hz: 446_006_250,
            band: "example-talk",
            privacy: "private",
            id: 77,
          },
        ],
      },
      {
        band: "example-fm",
        lo_hz: 87.5e6,
        hi_hz: 108e6,
        privacy: "broadcast",
        events: [
          {
            kind: "alert",
            t_start: NOW - 600,
            t_end: NOW - 600,
            count: 1,
            freq_hz: 96_100_000,
            band: "example-fm",
            privacy: "broadcast",
            id: 5,
            station: "valley",
          },
          {
            kind: "writing",
            t_start: NOW - 7200,
            t_end: NOW - 60,
            count: 1,
            freq_hz: 96_100_000,
            band: "example-fm",
            privacy: "broadcast",
            station: "valley",
            receiver: "a",
            listen_only: true,
          },
          {
            kind: "overload",
            t_start: NOW - 3000,
            t_end: NOW - 2100,
            count: 1,
            freq_hz: 96_000_000,
            band: "example-fm",
            privacy: "broadcast",
            receiver: "a",
            clipped: true,
          },
          {
            kind: "something-new",
            t_start: NOW - 10,
            t_end: NOW,
            count: 1,
            freq_hz: 96_000_000,
            band: "example-fm",
            privacy: "broadcast",
          },
        ],
      },
    ],
    receivers: [{ kind: "unplugged", t_start: NOW - 5000, t_end: NOW - 4000, receiver: "c" }],
    elsewhere: [
      {
        kind: "seen",
        t_start: NOW - 500,
        t_end: NOW - 490,
        count: 1,
        freq_hz: 300_000_000,
        band: null,
        privacy: null,
        shape: "narrow",
        receiver: null,
      },
    ],
    memory_only: ["private"],
    truncated: false,
  };
  // the server says where something said stands (where its words aren't kept): the page takes
  // each as sent and holds no kinds of its own
  const out = E.serverEvents(ans, BANDS);
  assert.deepEqual(
    out.evs.map((e) => [e.kind, e.row]),
    [
      ["said", "example-talk"],
      ["alert", "example-fm"],
      ["writing", "example-fm"],
      ["overload", "example-fm"],
      ["seen", "f:300.000"],
    ],
  );
  assert.equal(out.evs[0].count, 3);
  assert.equal(out.evs[1].id, 5);
  assert.ok(
    out.evs[0].id < 0 && out.evs[0].id === E.serverEvents(ans, BANDS).evs[0].id,
    "the same event keeps its number from one answer to the next",
  );
  assert.equal(out.evs[2].listenOnly, true);
  assert.equal(out.evs[3].clipped, true);
  assert.deepEqual(out.receivers, [
    { receiver: "c", kind: "unplugged", t: NOW - 5000, end: NOW - 4000 },
  ]);
  assert.deepEqual(out.memoryOnly, ["private"]);
  // each kind by the server's name in a sentence (lib/kinds.ts), none of the page's own
  const nm = {
    private: "walkie-talkies, business radio and unlisted frequencies",
    digital: "digital radio",
    amateur: "radio amateurs",
    utility: "aircraft and ship radio",
  };
  assert.equal(
    E.memoryWords(["private"], (c) => nm[c]),
    "The marks for walkie-talkies, business radio and unlisted frequencies last only until Wavescribe stops.",
  );
  assert.equal(
    E.memoryWords(["private", "digital"], (c) => nm[c]),
    "The marks for walkie-talkies, business radio and unlisted frequencies, and digital radio last only until Wavescribe stops.",
  );
  assert.equal(
    E.memoryWords(["amateur", "utility"], (c) => nm[c]),
    "The marks for radio amateurs, and aircraft and ship radio last only until Wavescribe stops.",
  );
  assert.equal(
    E.memoryWords([], (c) => nm[c]),
    null,
  );
  assert.equal(
    E.rxSpanWords(out.receivers[0], "C", (t) => (t === NOW - 5000 ? "10:00" : "11:30")),
    "Receiver C not plugged in, 10:00 to 11:30",
  );
  // a station's hours are a bar among the row's dots, in the order the keys go
  const marks = E.rowMarks(
    out.evs.filter((e) => e.row === "example-fm"),
    (t) => (t - (NOW - 86400)) / 100,
  );
  assert.deepEqual(
    marks.map((m) => m.kind),
    ["writing", "overload", "alert"],
  );
  assert.ok(marks[0].x0 < marks[0].x1);
  const t = () => "12:00";
  assert.equal(
    E.clusterWords({ kind: "said", items: [out.evs[0]] }, "Walkie-talkies", t, (f) => f.toFixed(3)),
    "Something said 3 times on Walkie-talkies, at 12:00, 446.006 MHz",
  );
  // seen on several frequencies at once (a look's finds, a watch's): signals, not times
  const four = [91.3, 91.7, 92.4, 92.9].map((mhz, i) => ({
    kind: "seen",
    id: -1 - i,
    t: NOW - 60,
    end: NOW - 10,
    count: 1,
    mhz,
    row: "example-fm",
  }));
  assert.equal(
    E.clusterWords({ kind: "seen", items: four }, "FM radio", t, String),
    "4 signals seen on FM radio, at 12:00",
  );
  assert.deepEqual(E.placesOf([four[3], four[0], four[3]]), [91.3, 92.9]);
  assert.equal(
    E.clusterWords(
      { kind: "said", items: [out.evs[0], { ...out.evs[0], mhz: 446.01875 }] },
      "Walkie-talkies",
      t,
      String,
    ),
    "Something said 6 times on 2 channels of Walkie-talkies, at 12:00",
  );
  assert.equal(
    E.clusterWords(
      { kind: "writing", items: [out.evs[2]] },
      "FM radio",
      t,
      String,
      () => "Valley Example",
    ),
    "Valley Example listened to on FM radio, at 12:00",
  );
});

test("a span the server keeps growing is cut to the range: one begun days before starts at its edge, one wholly outside is left out", () => {
  const seen = (t_start, t_end, f) => ({
    kind: "seen",
    t_start,
    t_end,
    count: 1,
    freq_hz: f,
    band: "example-fm",
    privacy: "broadcast",
    shape: "wide",
    receiver: "a",
  });
  const ans = {
    since: NOW - 3600,
    until: NOW,
    bucket_s: 0,
    memory_only: [],
    truncated: false,
    elsewhere: [],
    bands: [
      {
        band: "example-fm",
        lo_hz: 87.5e6,
        hi_hz: 108e6,
        privacy: "broadcast",
        events: [
          seen(NOW - 3 * 86400, NOW - 5, 96_000_000), // seen all along
          seen(NOW - 7200, NOW - 4000, 96_100_000), // over before the hour
          seen(NOW - 600, NOW + 30, 96_200_000), // noted a moment past the answer's end
        ],
      },
    ],
    receivers: [
      { kind: "busy", t_start: NOW - 2 * 86400, t_end: NOW - 1800, receiver: "b" },
      { kind: "stalled", t_start: NOW - 9000, t_end: NOW - 8000, receiver: "c" },
    ],
  };
  const out = E.serverEvents(ans, BANDS);
  assert.deepEqual(
    out.evs.map((e) => [e.mhz, e.t, e.end]),
    [
      [96, NOW - 3600, NOW - 5],
      [96.2, NOW - 600, NOW],
    ],
  );
  assert.deepEqual(out.receivers, [
    { receiver: "b", kind: "busy", t: NOW - 3600, end: NOW - 1800 },
  ]);
});

test("on the dial: Events takes the place of the lanes, the funnels and the receivers' windows; the scale, its zoom and light stay", () => {
  const m = src("Map.tsx");
  assert.match(m, /\{H > 0 && ev && ev\(\{ r, w: LW, xr, h: H, top, bottom, view: r\.view \}\)\}/);
  assert.match(m, /\{H > 0 &&\s+!ev &&\s+lanes\.map/);
  assert.match(m, /\{!ev &&\s+\(?\s*<svg className="rd-funnels"/);
  assert.match(m, /\{H > 0 &&\s+!ev &&\s+tabs\.map/);
  assert.match(m, /\{H > 0 && lt && \(\s*\/\/ the reach light[^\n]*\n\s*<span className="rd-rl"/);
  assert.match(
    m,
    /<div className="rd-tb-mid">\s*\{!idle && p\.switcher\}\s*<span>MHz<\/span>\s*<\/div>/,
  );
});

test("one home: Events opens Caught and shares its range, filters and choice; an alert points to Alerts", () => {
  const s = src("Screen.tsx");
  assert.match(s, /if \(m === "events"\) tabs\.pick\("caught"\);/);
  assert.match(s, /useCaught\(tabs\.tab === "caught" \|\| mode === "events"\)/);
  assert.match(s, /<EventsBar hours=\{caught\.hours\} onHours=\{caught\.setHours\}/);
  assert.match(s, /rangeAbove: true/);
  assert.match(s, /if \(e\.key === "Escape" && \(sel \|\| evd\.sel\)\)/);
  // a dot chosen clears what the dial chose, and the other way round
  assert.match(s, /const pickDot = \(c: Cluster\) => \{\n\s+setSel\(null\);/);
  assert.match(s, /useEffect\(\(\) => \{\s+if \(sel\) evd\.setSel\(null\);\s+\}, \[sel\]\);/);
  const c = src("CaughtList.tsx");
  assert.match(c, /\{!pick\?\.rangeAbove && \(/);
  assert.match(c, /className=\{`rd-cg-catch\$\{on \? " is-sel" : ""\}`\}/);
  const e = src("Events.tsx");
  assert.match(e, /href=\{`#\/alert\/\$\{a\.id\}`\}>\s*Open in Alerts\s*<\/a>/);
  assert.match(e, /goToLine\(st, a\.segment_id!\)\}>\s*Read this moment/);
  // the band Caught's filter chose holds the alerts too
  assert.match(
    e,
    /caught\.filter\.band \? all\.filter\(\(e\) => e\.row === caught\.filter\.band\) : all/,
  );
  // the server's record where it keeps one, else the alerts the page holds; catches stay Caught's
  assert.match(e, /const rest = fromSrv\s+\? fromSrv\.evs\s+: alertEvents\(/);
  assert.match(e, /href="#\/settings\/health">\s*Open Health/);
  assert.match(e, /Something was said here: when, not what\. Its words aren't kept\./);
  assert.match(e, /\["said", "Something said"\]/);
  assert.match(e, /k === "said" \? `\$\{l\}, not what`/);
  assert.doesNotMatch(e, /never words|never written down/);
  assert.match(e, /memoryWords\([^;]*,\s+\(c\) => kindName\(S\.kindNames, c\),?\s*\)/);
  assert.match(
    src("data.ts"),
    /manage<EventsAnswer>\("GET", `\/radio\/events\?hours=\$\{hours\}`\)/,
  );
  // the narrow list: the rows above Caught's list
  assert.match(src("List.tsx"), /map=\{\s*<EventRows\s+ev=\{evd\}/);
  // Events has an address a link can come back to; switching keeps it, whichever tab is open
  assert.match(
    s,
    /useState<MapMode>\(\(\) =>\s+\(?location\.hash === EVENTS_HASH \? "events" : "signal"\)?,?\s*\)/,
  );
  assert.match(
    s,
    /want = m === "events" \? EVENTS_HASH : tabs\.tab === "caught" \? CAUGHT_HASH : RADIO_HASH/,
  );
  assert.match(s, /if \(hash === EVENTS_HASH\) setMode\("events"\);/);
  assert.match(
    src("Panel.tsx"),
    /location\.hash === CAUGHT_HASH \|\| location\.hash === EVENTS_HASH \? "caught" : "this"/,
  );
  assert.match(src("List.tsx"), /hash !== CAUGHT_HASH && hash !== EVENTS_HASH/);
});

test("choosing only shows: nothing in Events plays, moves a receiver, or says encrypted", () => {
  for (const f of ["Events.tsx", "eventMap.ts"]) {
    const s = src(f);
    assert.doesNotMatch(s, /playReplay|ear\.hear|moveReceiver|onTravel|\.play\(/);
    assert.doesNotMatch(s, /encrypt/i);
  }
  assert.match(src("Events.tsx"), /prefers-reduced-motion: reduce/);
});
