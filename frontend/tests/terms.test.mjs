// The terms of use on the page: which screen comes first, which refusal asks for them and in what
// words, the text without its own title, and where the page shows them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { inside, page, render, text } from "./render.mjs";
import { parseMarkdown } from "../src/help/markdown.ts";
import { isTermsRefusal } from "../src/lib/http.ts";
import {
  W,
  acceptedLine,
  changedLead,
  screenFor,
  textBlocks,
  whatFor,
} from "../src/terms/words.ts";

const src = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf8");
const view = (o = {}) => ({
  available: true,
  version: "1",
  sha256: "ab",
  accepted: false,
  changed: false,
  required: true,
  ...o,
});

test("the terms come first while nothing is accepted, and a new version shows what changed", () => {
  assert.equal(screenFor(view(), false), "first");
  assert.equal(
    screenFor(view({ changed: true, accepted_previous: { version: "1", at: 0 } }), false),
    "changed",
  );
  assert.equal(screenFor(view({ accepted: true }), false), null);
  assert.equal(screenFor(view(), true), null, "Skip for now opens the app");
  assert.equal(
    screenFor(view({ required: false }), false),
    null,
    "nothing waits for them: no screen",
  );
  assert.equal(
    screenFor({ available: false, accepted: false, changed: false, required: true }, false),
    null,
  );
  assert.equal(screenFor(null, false), null, "an older server, or another device");
});

test("only a 409 with code terms asks for the terms", () => {
  assert.equal(isTermsRefusal(409, { error: "…", code: "terms" }), true);
  assert.equal(isTermsRefusal(409, { code: "busy" }), false);
  assert.equal(isTermsRefusal(400, { code: "terms" }), false);
  assert.equal(isTermsRefusal(409, null), false);
  assert.equal(isTermsRefusal(409, "terms"), false);
});

test("the panel names what the person tried, from the refused address", () => {
  assert.equal(whatFor("/api/manage/stations/rte1/start"), "hear or add a station");
  assert.equal(whatFor("/api/v1/stations/r%C3%A1dio/start"), "hear or add a station");
  assert.equal(whatFor("/api/manage/radio/look"), "look around with a receiver");
  assert.equal(whatFor("/api/manage/radio/scan"), "look around with a receiver");
  assert.equal(whatFor("/api/manage/live/a/scan"), "look around with a receiver");
  assert.equal(whatFor("/api/v1/radio/tune"), "listen with a receiver");
  assert.equal(whatFor("/api/manage/live/a"), "listen with a receiver");
  assert.equal(whatFor("/api/manage/models/parakeet/fetch"), "download a model");
  assert.equal(whatFor("/api/manage/setup/downloads"), "download a model");
  assert.equal(whatFor("/api/v1/ask"), "ask about what was said");
  assert.equal(whatFor("/api/v1/digest?station=x"), "make a summary");
  assert.equal(whatFor("/api/v1/digest/abcdefgh/cancel"), "make a summary");
  assert.equal(whatFor("/api/v1/outputs/hook/test"), "send a test");
  assert.equal(whatFor("http://127.0.0.1:8750/api/manage/models/x/fetch"), "download a model");
  assert.equal(whatFor("/api/manage/hear"), "hear a station");
  assert.equal(whatFor("/api/v1/hear"), "hear a station");
  assert.equal(
    whatFor("/api/manage/stations/x/translate-later"),
    "translate what was already heard",
  );
  assert.equal(whatFor("/api/manage/receivers/a/move"), "move a receiver");
  assert.equal(whatFor("/api/v1/receivers/a/monitor"), "listen with a receiver");
  assert.equal(whatFor("/api/v1/radio/receivers/a/check"), "check a receiver");
  assert.equal(whatFor("/api/manage/ear"), "listen with a receiver");
  assert.equal(whatFor("/api/v1/radio/ear/scan"), "listen with a receiver");
  assert.equal(whatFor("/api/manage/catalog/stations/refresh"), "download the station directory");
  assert.equal(whatFor("/api/v1/catalog/stations/refresh"), "download the station directory");
  assert.equal(
    whatFor("/api/manage/catalog/stations?q=x&online=1"),
    "search the station directory online",
  );
  assert.equal(whatFor("/api/manage/catalog/models?q=x"), "find a model online");
  assert.equal(whatFor("/api/manage/playlist"), "read a playlist from its address");
  assert.equal(whatFor("/api/v1/playlist"), "read a playlist from its address");
  assert.equal(whatFor("/api/manage/remote/probe"), "reach another Wavescribe");
  assert.equal(whatFor("/api/manage/probe"), "check a stream address");
  assert.equal(whatFor("/api/v1/probe"), "check a stream address");
  assert.equal(whatFor("/api/v1/remote/probe"), "reach another Wavescribe");
  assert.equal(whatFor("/api/manage/rules/suggest"), "suggest words for a rule");
  assert.equal(whatFor("/api/manage/somewhere"), "do this");
  assert.equal(
    W.ask("download a model"),
    "To download a model, read and accept the terms of use, once.",
  );
  assert.doesNotMatch(JSON.stringify(W), /three minutes|carries on/);
});

test("the text is drawn without its own title and version line; every heading and list stays", () => {
  const md =
    "# Terms of use\n\nVersion: 1\n\n## What Wavescribe is\n\nA program.\n\n## What it is not\n\n- **Not a safety or emergency system.** An alert can come late.\n- **Not legal advice.**\n";
  const b = textBlocks(parseMarkdown(md));
  assert.equal(b[0].t, "h");
  assert.equal(b[0].text, "What Wavescribe is");
  assert.equal(b.filter((x) => x.t === "h").length, 2);
  assert.equal(b.find((x) => x.t === "list").items.length, 2);
  const plain = textBlocks(parseMarkdown("## Only a section\n\nWords."));
  assert.equal(plain[0].text, "Only a section", "nothing is dropped when there is no title");
  const dated = textBlocks(
    parseMarkdown("# Terms of use\n\nVersion 1 · 29 November 2026\n\n## A\n"),
  );
  assert.equal(dated[0].text, "A");
});

test("raw HTML in the text is shown as text, never run", () => {
  const b = textBlocks(
    parseMarkdown("# T\n\nVersion: 1\n\n<script>alert(1)</script>\n\nA <b>bold</b> word.\n"),
  );
  const words = JSON.stringify(b);
  assert.ok(!b.some((x) => x.t === "html"), "no HTML block");
  assert.match(words, /<script>alert\(1\)<\/script>/, "kept as text");
  assert.ok(
    !/dangerouslySetInnerHTML|innerHTML/.test(src("terms/TermsPage.tsx") + src("help/Doc.tsx")),
    "drawn as React text",
  );
});

test("read again says which version was accepted and when; a changed text says which it replaces", () => {
  const at = Date.UTC(2026, 10, 29, 12) / 1000;
  assert.match(
    acceptedLine(view({ accepted: true, accepted_at: at })),
    /^You accepted version 1 on .*2026\.$/,
  );
  assert.equal(acceptedLine(view()), null);
  assert.equal(
    acceptedLine(view({ accepted: true, accepted_at: null })),
    "You accepted version 1.",
  );
  assert.match(
    changedLead(view({ version: "2", changed: true, accepted_previous: { version: "1", at } })),
    /^Version 2 replaces version 1, which you accepted on .*2026\.$/,
  );
  // a version the record doesn't hold is left out, never a bare "?"
  assert.match(
    changedLead(view({ version: "2", changed: true, accepted_previous: { version: "", at } })),
    /^Version 2 replaces the version you accepted on .*2026\.$/,
  );
  assert.equal(
    changedLead(
      view({ version: "2", changed: true, accepted_previous: { version: "", at: null } }),
    ),
    "Version 2 replaces the version you accepted before.",
  );
  assert.equal(
    changedLead(
      view({ version: "2", changed: true, accepted_previous: { version: "1", at: null } }),
    ),
    "Version 2 replaces version 1.",
  );
  assert.doesNotMatch(src("terms/TermsPage.tsx"), /\|\| "\?"/); // no bare "?" for a version either
});

test("the page's words: the tick, the buttons, no capitals for emphasis", () => {
  assert.equal(W.tick, "I have read the terms of use and I accept them.");
  assert.equal(W.acceptContinue, "Accept and continue");
  assert.equal(W.save, "Save a copy");
  for (const [k, s] of Object.entries(W))
    if (typeof s === "string") assert.ok(!/\b[A-Z]{3,}\b/.test(s), `${k}: no words in capitals`);
  const css = src("terms/terms.css");
  assert.ok(!/text-transform:\s*uppercase/.test(css), "nothing set in capitals");
  const sizes = [
    ...css.matchAll(/\.terms-(?:col|text|agree|gist)[^{]*\{[^}]*font-size:\s*(\d+)px/g),
  ].map((m) => +m[1]);
  assert.ok(
    sizes.length && sizes.every((n) => n >= 15),
    "the text at reading size, 11 pt (14.7 px) or more",
  );
});

test("Quit only through the Mac app's bridge; Save a copy saves TERMS.md", () => {
  const state = src("terms/state.ts"),
    page = src("terms/TermsPage.tsx");
  assert.match(state, /messageHandlers\?\.wavescribe/);
  assert.match(state, /postMessage\(\{ action: "quit" \}\)/);
  assert.match(
    page,
    /canQuit\(\) && <Button onClick=\{quitApp\}>/,
    "shown only when the bridge exists",
  );
  assert.match(state, /a\.download = "TERMS\.md"/);
});

test("every refusal with code terms reaches the one panel; a station start doesn't also say it", async () => {
  globalThis.location = { hash: "#/radio" };
  const answers = [];
  globalThis.fetch = async () => answers.shift();
  const answer = (status, body) => answers.push(new Response(JSON.stringify(body), { status }));
  const { TS, watchTerms } = await import("../src/terms/state.ts");
  const { ApiError, TERMS_WAIT, post } = await import("../src/lib/http.ts");
  const { fetchRead } = await import("../src/lib/auth.ts");
  const { S, pressStart } = await import("../src/lib/live.ts");
  watchTerms();
  const TERMS = { error: "Run `terms accept` first.", code: "terms" };

  answer(409, TERMS);
  const e = await post("/stations/one/start").catch((x) => x);
  assert.ok(e instanceof ApiError);
  assert.equal(e.code, "terms");
  assert.equal(e.message, TERMS_WAIT, "the page's words, never the Terminal's");
  assert.deepEqual(TS.asked, { what: "hear or add a station", back: "#/radio" });

  TS.asked = null;
  answer(409, TERMS);
  const r = await fetchRead("/api/v1/ask", { method: "POST" });
  assert.equal(r.status, 409, "the answer goes on to its caller");
  assert.equal((await r.json()).code, "terms", "unread");
  assert.equal(TS.asked?.what, "ask about what was said");

  TS.asked = null;
  answer(409, TERMS);
  assert.equal(await pressStart("one"), false);
  assert.equal(S.notice, "", "the panel asks; the notice says nothing of it");
  assert.equal(TS.asked?.what, "hear or add a station");

  TS.asked = null;
  answer(409, { error: "The receiver is busy.", code: "busy" });
  assert.equal(await pressStart("one"), false);
  assert.equal(S.notice, "The receiver is busy.");
  assert.equal(TS.asked, null, "another refusal is said where it happened");
});

test("the panel is in the app, the terms come first, and Settings has them", () => {
  assert.match(src("App.tsx"), /<TermsAsk \/>/);
  assert.match(
    src("App.tsx"),
    /const first = wanted\(\) \? null : screen\(\);/,
    "the terms come first while nothing is accepted",
  );
  assert.match(
    src("manage/Manage.tsx"),
    /\["about", "About", "info", \(\) => <About \/>\]/,
    "Settings → About, as the text says",
  );
});

// As many lines as the server says changed (five for version 2), each drawn.
const CHANGES = ["One.", "Two.", "Three.", "Four.", "Five."].map((n) => `Change ${n}`);

test("whoever accepted an older text reads what changed above the summary", async () => {
  const { TS } = await page("terms/state.ts");
  const { default: TermsPage } = await page("terms/TermsPage.tsx");
  TS.view = view({
    version: "2",
    changed: true,
    accepted_previous: { version: "1", at: 1 },
    heading: "The terms of use have changed",
    what_changed: CHANGES,
    summary: ["One.", "Two.", "Three."],
    markdown: "# Terms of use\n\nVersion 2\n",
  });
  try {
    const markup = render(TermsPage, { mode: "changed" });
    const changes = inside(markup, "ul", "terms-what");
    assert.equal(changes.length, 1, "one list of what changed");
    assert.deepEqual(inside(changes[0], "li").map(text), CHANGES, "each change, in order");
    const at = (cls) => markup.indexOf(`class="${cls}"`);
    assert.ok(at("terms-what") >= 0 && at("terms-gist") > at("terms-what"), "above the summary");
    assert.ok(text(inside(markup, "p", "terms-lead")[0]).endsWith(W.whatChanged));
  } finally {
    TS.view = null;
  }
});
