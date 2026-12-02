// Context menus in Read and Internet: a secondary click (or Shift+F10 / the context-menu key) on a
// thing offers the actions already in sight beside it, plus Copy of its own text; selected text and
// fields keep the system's menu. Made-up stations and lines only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { keepsSystemMenu } = await import("../src/lib/ownMenu.ts");
const { fromHere, lineCopy } = await import("../src/reading/lineMenu.ts");
const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

const el = (field = false) => ({ closest: (s) => (field && s.includes("input") ? {} : null) });
const sel = (collapsed, holds) => ({ isCollapsed: collapsed, containsNode: () => holds });

test("selected text and fields keep the system's menu; anything else gets the page's", () => {
  assert.equal(keepsSystemMenu(el(true), sel(true, false)), true, "a field");
  assert.equal(keepsSystemMenu(el(), sel(false, true)), true, "inside the selection");
  assert.equal(keepsSystemMenu(el(), sel(false, false)), false, "text selected elsewhere");
  assert.equal(keepsSystemMenu(el(), sel(true, true)), false, "nothing selected");
  assert.equal(keepsSystemMenu(el(), null), false);
  assert.equal(keepsSystemMenu(null, sel(false, true)), false, "not an element");
});

test("Play from here plays from that line to the end of its paragraph, only what has sound", () => {
  const utts = [
    { key: "a", id: 1, audio: true },
    { key: "b", id: 2, audio: true },
    { key: "c", id: null, audio: true },
    { key: "d", id: 4, audio: false },
    { key: "e", id: 5, audio: true },
  ];
  assert.deepEqual(fromHere(utts, "b"), [2, 5]);
  assert.deepEqual(fromHere(utts, "a"), [1, 2, 5]);
  assert.deepEqual(fromHere(utts, "d"), [5]);
  assert.deepEqual(fromHere(utts, "zz"), []);
});

test("Copy the line is the words as heard; with time and station adds both on lines of their own", () => {
  const c = lineCopy({
    heard: "La carretera <unk> sigue cortada.",
    translation: "The road is still closed.",
    station: "Radio Litoral",
    when: "29 Nov 2026, 14:21",
  });
  assert.equal(c.line, "La carretera … sigue cortada.");
  assert.equal(c.translation, "The road is still closed.");
  assert.equal(
    c.withTime,
    "Radio Litoral, 29 Nov 2026, 14:21\nLa carretera … sigue cortada.\nThe road is still closed.",
  );
  const same = lineCopy({ heard: "Bonjour", translation: "Bonjour", station: "Onda", when: "x" });
  assert.equal(same.translation, null, "no translation offered when it reads the same");
  assert.equal(
    lineCopy({ heard: "Hola", translation: null, station: "Onda", when: "x" }).withTime,
    "Onda, x\nHola",
  );
});

test("a line's menu: Play from here, Copy the line, Copy the translation, Copy with time and station", () => {
  const s = src("reading/Column.tsx");
  const m = s.slice(s.indexOf("function LineMenu"), s.indexOf("function UttView"));
  const at = (w) => m.search(new RegExp(`>\\s*${w}\\s*</MenuItem>`));
  for (const w of [
    "Play from here",
    "Copy the line",
    "Copy the translation",
    "Copy with time and station",
  ])
    assert.ok(at(w) > 0, w);
  assert.ok(
    at("Play from here") < at("Copy the line") &&
      at("Copy the line") < at("Copy the translation") &&
      at("Copy the translation") < at("Copy with time and station"),
  );
  assert.match(s, /className="para-text"[^>]*onContextMenu=\{onMenu\}/);
  assert.match(
    s,
    /if \(!k \|\| keepsSystemMenu\(e\.target\)\) return;/,
    "selected text keeps the system's menu",
  );
});

test("a station's row and a column's head open its card, as its ⋯ does", () => {
  assert.match(src("reading/Rack.tsx"), /className="ch-main"[^>]*\{\.\.\.card\.context\}/);
  assert.match(src("reading/Rack.tsx"), /<StationMenu st=\{st\} side ask=\{card\.ask\} \/>/);
  assert.match(src("reading/Column.tsx"), /<div className="col-title" \{\.\.\.card\.context\}>/);
  assert.match(
    src("reading/Column.tsx"),
    /<StationMenu st=\{st\} onlyOne=\{onlyOne\} ask=\{card\.ask\} \/>/,
  );
  assert.match(
    src("reading/StationMenu.tsx"),
    /closest\?\.\("\.card-pop"\)/,
    "a click inside the open card is left alone",
  );
});

test("the card's copies sit after its actions and before Stop", () => {
  const s = src("shell/StationCard.tsx");
  const foot = s.slice(s.indexOf('<div className="card-foot">'));
  const edit = foot.indexOf('"Edit"'),
    name = foot.indexOf("Copy its name"),
    addr = foot.indexOf("Copy its address"),
    stop = foot.indexOf("T.stopStation");
  assert.ok(edit > 0 && edit < name && name < addr && addr < stop);
});

test("an internet row's menu: Hear it or Stop, Add as a station…, Details, then the copies", () => {
  const s = src("shell/InternetPage.tsx");
  const m = s.slice(
    s.indexOf("<Menu menu={menu} label={st.name}>"),
    s.indexOf("</Menu>", s.indexOf("<Menu menu={menu} label={st.name}>")),
  );
  const at = (w) => m.indexOf(w);
  assert.ok(
    at('"Hear it"') > 0 &&
      at('"Hear it"') < at("Add as a station…") &&
      at("Add as a station…") < at(">Details<") &&
      at(">Details<") < at("Copy its name") &&
      at("Copy its name") < at("Copy its address"),
  );
  assert.match(s, /closest\("\.inet-inline, \.menu-pop"\)/, "the card under the row keeps its own");
});

test("a caught alert's menu is its own Play and Show in the transcript, only where it has them", () => {
  const s = src("reading/Alerts.tsx");
  assert.match(s, /\{\(play \|\| show\) && \(\s*<Menu/);
  assert.match(s, /\{play && <MenuItem onSelect=\{then\(play\)\}>\{T\.play\}<\/MenuItem>\}/);
  assert.match(
    s,
    /\{show && <MenuItem onSelect=\{then\(show\)\}>\{T\.showInTranscript\}<\/MenuItem>\}/,
  );
});
