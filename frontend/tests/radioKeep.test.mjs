// Keep from Radio through the one Keep (shell/keep.ts): what it is given for a frequency on the
// air (radio/keepMark.ts), what its toast says once kept, and that the panel, its Caught tab, the
// narrow list and the bar all keep that way and no longer keep by themselves. Made-up names only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { keepMark, keepOffered, keptSaying, KEEP_PLAYING } =
  await import("../src/radio/keepMark.ts");
const { policiesOf } = await import("../src/radio/words.ts");
const { K, confirmationsWith } = await import("./kindTable.mjs");

const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
// the policies as the radio view gives them, the server's table folded in (aircraft and ship
// radio here kept 30 days, with its sound)
const raw = { ...K.policies, utility: { ...K.policies.utility, text_days: 30, audio: true } };
const policies = policiesOf(raw, confirmationsWith());
const retention = { text_days: 365, audio_days: 7, recording: true };
const at = (more = {}) => ({
  mhz: 156.8,
  mode: "nfm",
  cls: "utility",
  band: "Boats and ports",
  name: "Example Harbour",
  cover: "b",
  free: null,
  movable: null,
  policies,
  retention,
  ...more,
});

test("a frequency a receiver covers: written by whichever covers it, B as the fallback; the tick in the server's words", () => {
  assert.deepEqual(keepMark(at()), {
    mhz: 156.8,
    mode: "nfm",
    name: "Example Harbour",
    privacy: "utility",
    band: "Boats and ports",
    device: "any",
    cover: "b",
    asks: K.says.utility.listen,
    kept: "Once added: text kept 30 days · sound kept 7 days",
    note: "Written while B covers it.",
  });
});

test("on a band where voice is single sideband, Keep says the band's note above Add as a station, listening only first; text can still be chosen", () => {
  // the server's note for 20 m (bandplan.SSB_NOTE), as the band carries it
  const note =
    "Voices here are sent in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled hiss, not words.";
  assert.equal(keepMark(at({ voice: note })).voice, note);
  assert.equal("voice" in keepMark(at()), false);
  assert.equal("voice" in keepMark(at({ voice: null })), false);
  // the band's note on a detected language (auto_note, below 30 MHz) rides on the mark the same way
  const auto =
    "With the language left to be detected, noise can come out as words that weren't said.";
  assert.equal(keepMark(at({ auto })).auto, auto);
  assert.equal("auto" in keepMark(at({ auto: null })), false);
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  // both screens give Keep the band's own note
  for (const f of ["radio/Panel.tsx", "radio/List.tsx"])
    assert.match(
      src(f),
      /band: band \? bandLabel\(band\) : null,\s+voice: band\?\.note \?\? null,/,
      f,
    );
  const keep = src("shell/KeepDialog.tsx");
  // listening only is where it starts; the same choice of what it does stays open
  assert.match(keep, /useState<string>\(mark\?\.voice \? "listen" : startMode\(home\)\)/);
  // the note sits above what Keep will do and its button
  assert.ok(
    keep.indexOf('<p className="m-hint keep-voice">{mark.voice}</p>') <
      keep.indexOf('<p className="keep-says"'),
  );
  assert.ok(keep.indexOf('<p className="keep-says"') < keep.lastIndexOf("Add as a station\n"));
});

test("none covering it: a free receiver goes there, else one that may move; none at all, nothing to keep", () => {
  assert.equal(keepMark(at({ cover: null, free: "c" })).device, "c");
  assert.equal(keepMark(at({ cover: null, free: "c" })).note, "C goes there to write it.");
  // while it plays here, Keep says what it changes: the writing, not the sound
  assert.equal(
    KEEP_PLAYING,
    "Adding it as a station writes it down from now on; the sound goes on.",
  );
  assert.equal(keepMark(at({ playing: true })).note, KEEP_PLAYING);
  assert.match(keepMark(at({ playing: false })).note, /goes there to write it\.$|^Written while/);
  assert.equal(keepMark(at({ cover: null, movable: "a" })).device, "a");
  assert.equal(keepMark(at({ cover: null })), null);
  // offered all the same, so the page can say no receiver can take it now
  assert.equal(keepOffered(at({ cover: null })), true);
});

test("walkie-talkies behind their own tick; never digital radio, never off every known band; no tick where the kind asks none", () => {
  // Add is offered for walkie-talkies too, the server's sentence as the tick (never ticked here)
  const walkie = keepMark(at({ cls: "private", band: "Walkie-talkies" }));
  assert.equal(walkie.asks, K.says.private.listen);
  assert.equal(walkie.kept, "Shown live · nothing kept");
  assert.equal(keepOffered(at({ cls: "private" })), true);
  // digital radio: a fact rules it out, so no Add at all
  assert.equal(keepMark(at({ cls: "digital" })), null);
  assert.equal(keepOffered(at({ cls: "digital" })), false);
  assert.equal(keepMark(at({ band: null })), null);
  assert.equal(keepMark(at({ cls: "amateur", band: "Amateurs 2 m" })).asks, null);
  // listening to it confirmed: Keep asks nothing again
  assert.equal(
    keepMark(at({ policies: policiesOf(raw, confirmationsWith(["utility"])) })).asks,
    null,
  );
  assert.equal(
    keepMark(at({ cls: "private", policies: policiesOf(raw, confirmationsWith(["private"])) }))
      .asks,
    null,
  );
  assert.equal(keepMark(at({ name: "" })).name, null);
});

test("once kept: Keep's one line, then where a receiver went and what it left waiting, in the screen's own words", () => {
  const kept = [
    { id: "valley", name: "Valley FM", waiting_on: "a" },
    { id: "talk", name: "Harbour Talk", waiting_on: null },
  ];
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: null }, [], kept),
    "Added. It's written whenever a receiver is there.",
  );
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: "b" }, [], kept),
    "Added. It's written whenever a receiver is there.",
  );
  assert.equal(
    keptSaying({ id: "x", name: "Example Harbour", receiver: "any", written_by: "b" }, [], kept),
    "Added. Text starts now.",
  );
  assert.equal(
    keptSaying(
      { id: "x", name: "Example Harbour", receiver: { id: "c", center_mhz: 156.8, moved: false } },
      [],
      kept,
    ),
    "Added. Text starts now.",
  );
  assert.equal(
    keptSaying(
      {
        id: "x",
        name: "Example Harbour",
        receiver: { id: "c", center_mhz: 156.8, moved: true },
        waiting: ["valley", "talk"],
      },
      [{ id: "c", covering: { for: "a" } }],
      kept,
    ),
    "Added. Text starts now. Receiver C went there to write it. Valley FM and Harbour Talk wait for A.",
  );
});

test('the bar\'s Add sends the receiver lent where it plays (to Hear it, or to be looked at there), never "any"', () => {
  const np = src("components/NowPlaying.tsx");
  assert.match(np, /const lent = await lentHere\(e\);/);
  assert.match(np, /cover: e\.receiver,\s+lent,\s+free: null,\s+movable: null,/);
  // Hear it's own loan, else the radio view's word on that receiver now
  assert.match(np, /if \(e\.loan\?\.receiver === rx\) return rx;/);
  assert.match(np, /return v\.receivers\?\.some\(\(r\) => r\.id === rx && r\.loan\) \? rx : null;/);
  const lent = keepMark(at({ cover: "b", lent: "b" }));
  assert.deepEqual([lent.device, lent.cover], ["b", "b"]);
  assert.equal(keepMark(at({ cover: "b" })).device, "any");
});

test("every Keep on Radio is the one Keep; none keeps by itself any more", () => {
  for (const f of ["radio/Panel.tsx", "radio/List.tsx", "components/NowPlaying.tsx"]) {
    const s = src(f);
    assert.match(s, /openKeep\(\s*\{ mark \},\s+\{/, f);
    assert.match(s, /keepMark\(/, f);
    assert.doesNotMatch(s, /keepStation\(|"\/radio\/tune"|Keep anyway/, f);
  }
  // once kept, the focus goes where the kept thing now is, after the dialog gives it back
  assert.match(
    src("radio/Panel.tsx"),
    /focusAfterKeep\(\(\) => document\.querySelector<HTMLElement>\("\.rd-panel \.rd-bhead h2"\)\)/,
  );
  assert.match(
    src("radio/List.tsx"),
    /focusAfterKeep\(\(\) =>\s+document\.querySelector<HTMLElement>\("#rd-sv-at a, #rd-sv-at button"\),?\s*\)/,
  );
  assert.match(
    src("components/NowPlaying.tsx"),
    /focusAfterKeep\(\(\) => document\.querySelector<HTMLElement>\("\.np"\)\)/,
  );
  assert.match(
    src("radio/keepMark.ts"),
    /requestAnimationFrame\(\(\) => requestAnimationFrame\(\(\) => find\(\)\?\.focus\(\)\)\)/,
  );
  // the panel's own tick is Hear it's alone now: the dialog asks Keep's
  assert.match(src("radio/Panel.tsx"), /const asks = hearTick;/);
});

test("a name the person noted shows in Selected and the narrow list, of any kind (a person's own name is always shown), and goes into the mark", () => {
  const p = src("radio/Panel.tsx"),
    l = src("radio/List.tsx");
  assert.match(
    p,
    /const name = k\?\.name \|\| \(h && heardName\(h\)\) \|\| m\?\.name \|\| p\.noted\?\.\(p\.mhz\) \|\| null;/,
  );
  assert.match(
    l,
    /const name = k\?\.name \|\| \(h && heardName\(h\)\) \|\| m\?\.name \|\| at\.noted\(mhz\) \|\| null;/,
  );
  assert.match(p, /factsAt\(q, s\.mhz, s\.mode, s\.privacy, band \?\? null, s\.name \|\| null\)/);
  assert.match(l, /factsOf\(s\.mhz, s\.mode, s\.privacy, band \?\? null, s\.name \|\| null\)/);
});

test("the noted name of a frequency: within a channel's width, a blank one is none", () => {
  assert.match(
    src("radio/CaughtList.tsx"),
    /Math\.abs\(x\.freq_hz \/ 1e6 - mhz\) <= 0\.003 && x\.name\?\.trim\(\)/,
  );
});
