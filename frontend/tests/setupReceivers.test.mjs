// My setup has everything Settings → Receivers has: a receiver plugged in offered first, adding
// one by its serial number, each receiver's tuning, stations, antenna test and own signals behind
// its Details, and the region. Both pages mount the same pieces; nothing is copied. Made-up
// receivers and serials only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  ONE_SCAN,
  OWN_SIGNALS,
  addPlace,
  freshDongles,
  gainInUse,
  heldByRegion,
  learnRefusal,
  learningOn,
  learntWords,
  rxName,
  takesInWords,
} from "../src/radio/setup/receivers.ts";

test("the gain in use is the server's number, with its reason as it says it", () => {
  // the server's GAIN_CAPPED (bandplan.py)
  const capped = "Lower than this receiver's gain, which overloads it on this band.";
  // below 30 MHz: the band's gain, and why
  assert.deepEqual(gainInUse({ gain_db: 30, gain_in_use_db: 8.7, gain_capped: capped }), {
    db: 8.7,
    why: capped,
  });
  // at its own gain: nothing said
  assert.equal(gainInUse({ gain_db: 30, gain_in_use_db: 30, gain_capped: null }), null);
  // from a server that sends no gain in use: nothing said
  assert.equal(gainInUse({ gain_db: 30 }), null);
  // a gain given below 30 MHz (hf_gain_db): its number, no reason
  assert.deepEqual(gainInUse({ gain_db: 30, gain_in_use_db: 12, gain_capped: null }), {
    db: 12,
    why: null,
  });
  // the number is never read out of a sentence
  assert.equal(gainInUse({ gain_db: 30, gain_capped: "Lowered to 9 dB." }), null);
});

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const SETUP = [
  "MySetup.tsx",
  "Details.tsx",
  "Add.tsx",
  "ReceiverParts.tsx",
  "receivers.ts",
  "Picker.tsx",
].map((f) => `radio/setup/${f}`);

test("what a receiver takes in, said as Settings → Receivers says it", () => {
  assert.equal(takesInWords([90.8, 93.2]), "Takes in 90.8–93.2 MHz around its centre.");
  assert.equal(takesInWords([444.9000001, 447.3]), "Takes in 444.9–447.3 MHz around its centre.");
  assert.equal(
    takesInWords([119.0625, 121.4625]),
    "Takes in 119.063–121.463 MHz around its centre.",
  );
  assert.equal(rxName("a"), "A");
  assert.equal(rxName("rx12"), "rx12");
});

test("only USB receivers no receiver uses are offered", () => {
  const plugged = [{ serial: "SIM00001" }, { serial: "SIM00004" }];
  assert.deepEqual(freshDongles(plugged, [{ serial: "SIM00001" }]), [{ serial: "SIM00004" }]);
  assert.deepEqual(freshDongles(plugged, [{ serial: "SIM00001" }, { serial: "SIM00004" }]), []);
  assert.deepEqual(freshDongles(null, []), []);
});

test("where adding one goes: as what you have with none yet, first while one waits, else a quiet line at the end", () => {
  assert.equal(addPlace(0, 0, true), "first");
  assert.equal(addPlace(0, 2, false), "first");
  assert.equal(addPlace(3, 1, true), "top");
  assert.equal(addPlace(3, 0, true), "end");
  // without the rtl-sdr tools nothing can be seen to offer: the end line opens "Not working?"
  assert.equal(addPlace(3, 1, false), "end");
});

test("what it has learnt of its own signals, and whether the scan job is learning them", () => {
  assert.equal(learntWords(null), null);
  assert.equal(learntWords(undefined), null);
  assert.match(learntWords({ count: 1, t: 1764300000 }), /^1 line, \S+$/);
  assert.match(learntWords({ count: 12, t: 1764300000 }), /^12 lines, \S+$/);
  assert.equal(learningOn({ learn_spurs: true, device: "c" }, "c"), true);
  assert.equal(learningOn({ learn_spurs: true, device: "c" }, "b"), false);
  assert.equal(
    learningOn({ learn_spurs: false, device: "c" }, "c"),
    false,
    "a scan is not learning",
  );
  assert.equal(learningOn(null, "c"), false);
});

test("a refused learn says the server's sentence; only running stations can be paused for it", () => {
  const busy = {
    message:
      "Receiver A is running Example FM. Pause it for the scan, or scan with another receiver.",
    code: "busy",
    data: { holders: ["Example FM", 3] },
  };
  assert.deepEqual(learnRefusal(busy), { sentence: busy.message, pause: ["Example FM"] });
  const one = {
    message: "Receiver C is already scanning: one scan runs at a time. Wait for it, or stop it.",
    code: "scanning",
    data: {},
  };
  assert.deepEqual(learnRefusal(one), { sentence: one.message, pause: [] });
  assert.deepEqual(learnRefusal({ message: "Listening is paused." }), {
    sentence: "Listening is paused.",
    pause: [],
  });
});

test("learning says, on the control, that it takes the one scan slot", () => {
  assert.match(ONE_SCAN, /one scan Wavescribe runs at a time/);
  assert.match(ONE_SCAN, /look around/);
  assert.match(OWN_SIGNALS, /Disconnect the antenna/);
  const details = src("radio/setup/Details.tsx");
  assert.match(details, /\{OWN_SIGNALS\} \{ONE_SCAN\}/);
  assert.match(
    details,
    /role="status">\s*\{refused\.sentence\}/,
    "the server's own sentence, said in place",
  );
  assert.match(details, /Learnt signals: /);
});

test("the radio stations a region change holds are the ones whose kind it would loosen", () => {
  const st = [
    { id: "x", privacy: "private", privacy_region: "amateur" },
    { id: "y", privacy: "broadcast", privacy_region: "broadcast" },
    { id: "z", privacy: "broadcast" },
  ];
  assert.deepEqual(
    heldByRegion(st).map((s) => s.id),
    ["x"],
  );
  assert.deepEqual(heldByRegion(undefined), []);
  assert.match(
    src("manage/Radio.tsx"),
    /const held = heldByRegion\(/,
    "the region's choice names them, counted the same way",
  );
});

test("My setup mounts the receiver pieces kept in manage/, copied nowhere", () => {
  const add = src("radio/setup/Add.tsx"),
    details = src("radio/setup/Details.tsx"),
    my = src("radio/setup/MySetup.tsx");
  assert.match(
    add,
    /import \{ DeviceForm, FirstReceiver, NotWorking, nextId \} from "\.\.\/\.\.\/manage\/Receivers";/,
  );
  assert.match(my, /import \{ FirstReceiver \} from "\.\.\/\.\.\/manage\/Receivers";/);
  assert.match(
    my,
    /import \{ REGION_WHY, RegionChoice, useRadio \} from "\.\.\/\.\.\/manage\/Radio";/,
  );
  assert.match(details, /from "\.\/ReceiverParts";/);
  // each piece is defined once in the page's sources
  const all = ["manage/Receivers.tsx", "manage/Radio.tsx", ...SETUP].map(src).join("\n");
  for (const def of [
    "function drawSpectrum",
    "function drawFall",
    "function useTuning",
    "function Spectrum",
    "function StationsTable",
    "const RATES",
    "function DeviceForm",
    "function FirstReceiver",
    "function NotWorking",
    "function RegionChoice",
  ]) {
    assert.equal(all.split(def).length - 1, 1, def);
  }
  for (const used of [
    "useTuning(d, reload)",
    "<TuningFields",
    "<WidthFields",
    "<ApplyBar",
    "<AwayNotes",
    "<StatusTags",
    "<AntennaTest",
    "<RemoveReceiver",
    "{open && <Spectrum",
    "<StationsTable",
  ]) {
    assert.ok(details.includes(used), `My setup: ${used}`);
  }
  // one call starts learning a receiver's own signals
  assert.equal(all.split("learn_spurs: true").length - 1, 1);
});

test("each receiver's technical side waits behind one Details fold; width and correction behind Advanced in it", () => {
  const details = src("radio/setup/Details.tsx");
  assert.match(
    details,
    /<Fold\s+id=\{`su-rx\.\$\{d\.id\}`\}\s+summary=\{\s*<>\s*Details<span className="sr-only"> of Receiver \{name\}<\/span>\s*<\/>\s*\}/,
  );
  // each receiver's Advanced is named with its receiver, for a screen reader among three of them
  assert.match(
    details,
    /<Advanced\s+id=\{`su-rx-\$\{d\.id\}`\}\s+label=\{\s*<>\s*Advanced<span className="sr-only"> settings of Receiver \{name\}<\/span>\s*<\/>\s*\}\s*>\s*<WidthFields d=\{d\} t=\{t\} \/>/,
  );
  assert.match(
    src("components/ui.tsx"),
    /export const Advanced = \(\{\s+id,\s+children,\s+label = "Advanced",?\s+\}: \{\s+id: string;\s+children: FoldBody;\s+label\?: ReactNode;?\s+\}\)/,
  );
  // the spectrum polls only while the fold is open; its stations out of reach show either way
  assert.match(details, /\{open && <Spectrum d=\{d\} bands=\{bands\} \/>\}/);
  assert.ok(details.indexOf("<AwayNotes") < details.indexOf("<Fold"));
  // Remove only for a receiver added on the page
  assert.match(
    details,
    /d\.origin === "page" &&\s+\(?\s*<div className="m-actions su-dt-remove">\s*<RemoveReceiver/,
  );
  const parts = src("radio/setup/ReceiverParts.tsx");
  assert.match(parts, /label="Width it takes in"/);
  assert.match(parts, /label="Frequency correction"/);
  assert.match(parts, /\(sample rate\)/);
  assert.match(parts, /\(ppm\)/);
});

test("My setup is where receivers are added and the region chosen: no way out to Settings → Receivers", () => {
  for (const f of SETUP) assert.doesNotMatch(src(f), /#\/settings\/receivers/, f);
  const my = src("radio/setup/MySetup.tsx");
  assert.doesNotMatch(my, /RegionLine/);
  assert.match(my, /<RegionChoice\s+v=\{v\}/);
  assert.match(my, /\{place === "top" &&\s+\(?\s*<AddOffer/);
  assert.match(my, /\{place &&\s+\(?\s*<AddLine/);
  // the receiver parts other pages mount send a person to My setup, never to Settings → Receivers
  const rx = src("manage/Receivers.tsx");
  const useDongle = rx.slice(rx.indexOf("export function UseDongle"), rx.indexOf("const PLUG_IN"));
  // one line, a label: what it listens to is My setup's, through Choose by serial
  assert.match(useDongle, /plugged in, not in use\s+yet\.\n\s*<\/p>/);
  assert.match(
    useDongle,
    /<LinkButton href="#\/radio\/setup" variant="ghost">\s*Choose by serial\s*<\/LinkButton>/,
  );
  assert.doesNotMatch(rx, /#\/settings\/receivers|>Settings → Receivers</);
  const add = src("radio/setup/Add.tsx");
  assert.match(add, />\s*Add a receiver by its serial number\s*</);
  assert.match(add, />\s*Look again\s*</);
  assert.match(add, /<NotWorking tools=\{tools\} inApp=\{inApp\} \/>/);
});

test("the page's words: USB receiver, never dongle, where a person reads it", () => {
  const words = [ONE_SCAN, OWN_SIGNALS, takesInWords([1, 2])];
  // JSX text and quoted words with a space in them, each on one line: what a person reads
  const shown = (f) =>
    [...src(f).matchAll(/>([^<>{}]+)</g)]
      .map((m) => m[1].replace(/\s+/g, " "))
      .concat([...src(f).matchAll(/"([^"\n]*\s[^"\n]*)"/g)].map((m) => m[1]));
  for (const f of [
    "radio/setup/Details.tsx",
    "radio/setup/Add.tsx",
    "radio/setup/ReceiverParts.tsx",
  ])
    words.push(...shown(f));
  for (const w of words) assert.doesNotMatch(w, /dongle|demodulat|band plan(?! \))|spur/i, w);
});

test("a receiver not plugged in: its last try said so, or the USB listing doesn't show it", async () => {
  const { isGone } = await import("../src/radio/setup/receivers.ts");
  assert.equal(isGone({ serial: "X1", running: false, trouble: "unplugged" }, null), true);
  assert.equal(isGone({ serial: "X1", running: false, trouble: null }, [{ serial: "Y2" }]), true);
  assert.equal(
    isGone({ serial: "X1", running: false, trouble: null }, [{ serial: "X1" }]),
    false,
    "plugged in and idle",
  );
  assert.equal(
    isGone({ serial: "X1", running: false, trouble: null }, null),
    false,
    "no listing: nothing is claimed",
  );
  assert.equal(
    isGone({ serial: "X1", running: true, trouble: "unplugged" }, []),
    false,
    "sending now",
  );
});

test("Remove on an unplugged receiver says what happens to its stations before it is pressed", async () => {
  const { goneWords } = await import("../src/radio/setup/receivers.ts");
  const w = goneWords("B", ["Valley FM", "Harbour Talk"], false);
  assert.equal(w.confirm, "Remove it and its 2 stations");
  assert.equal(
    w.after,
    "Its stations go with it: Valley FM and Harbour Talk. What they wrote down stays, in Earlier.",
  );
  assert.equal(goneWords("C", [], false).confirm, "Remove Receiver C");
  assert.equal(
    goneWords("A", ["X"], true).confirm,
    null,
    "one from the stations file is removed there",
  );
  const f = goneWords("B", ["Valley FM", "Harbour Talk"], false, ["Harbour Talk"]);
  assert.equal(f.confirm, null, "a station set in the stations file can't be removed here");
  assert.match(f.line, /first remove Harbour Talk from the stations file, where it is set\.$/);
});

test("Remove takes the receiver's own stations, wherever they run now, not those listed under it", () => {
  const src = readFileSync(new URL("../src/radio/setup/Gone.tsx", import.meta.url), "utf8");
  assert.match(src, /const stations: Any\[\] = d\.assigned \|\| \[\];/);
  assert.doesNotMatch(src, /d\.stations/);
});

test("a receiver added by its serial says what its id needs before /api/v1 refuses one in its own words", async () => {
  const { rxIdNeed } = await import("../src/radio/setup/receivers.ts");
  assert.equal(rxIdNeed(""), "Give it a short id, such as a.");
  assert.equal(rxIdNeed("  "), "Give it a short id, such as a.");
  for (const ok of ["a", "rx2", "shed_1", "b-2", " c "]) assert.equal(rxIdNeed(ok), null, ok);
  // "-a" and "_a" use only what the sentence names: it says where they may start
  for (const bad of ["A", "rx 2", "-a", "_a", "ä", "a.b"])
    assert.equal(
      rxIdNeed(bad),
      "Its id is lowercase letters, digits, - or _, starting with a letter or digit, such as a or rx2.",
      bad,
    );
  for (const ok of ["2", "a-", "a_"]) assert.equal(rxIdNeed(ok), null, ok);
  const form = src("manage/Receivers.tsx");
  assert.match(form, /const idNeed = rxIdNeed\(id\);/);
  assert.match(form, /\.\.\.\(idNeed \? \[\{ id: "dv-id", say: idNeed \}\] : \[\]\),/);
});
