// A refusal waiting for the terms of use (409, code "terms") is asked for by the page's one panel,
// so Radio's own spots and the playing bar say nothing of it: the button is as it was, nothing is
// tried again. Made-up frequencies only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { EAR0, earStep, hearView, quietRefusal } from "../src/radio/ear.ts";
import { isTermsRefusal } from "../src/terms/words.ts";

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
const { waitsForTerms } = await import("../src/lib/waitsForTerms.ts");
const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
const TERMS = { error: "Accept the terms of use first.", code: "terms" };

test("only a 409 with code terms waits for the terms", () => {
  assert.equal(isTermsRefusal(409, TERMS), true);
  assert.equal(isTermsRefusal(409, { code: "busy" }), false);
  assert.equal(isTermsRefusal(400, TERMS), false);
  assert.equal(isTermsRefusal(409, null), false);
});

test("as each request throws it: Radio's Refused, Settings' ApiError, the bar's own call, the ear's refusal", () => {
  const thrown = (status, data) =>
    Object.assign(new Error(data.error ?? "no"), { status, data, code: data.code ?? null });
  assert.equal(waitsForTerms(thrown(409, TERMS)), true);
  assert.equal(
    waitsForTerms({ mhz: 145.5, status: 409, code: "terms", message: "…", nearest: null }),
    true,
    "the ear's refusal has its code, not the answer",
  );
  assert.equal(waitsForTerms(thrown(409, { code: "busy", error: "Busy." })), false);
  assert.equal(waitsForTerms(thrown(409, { code: "set_aside", error: "Set aside." })), false);
  assert.equal(
    waitsForTerms(new Error("Couldn't reach Wavescribe")),
    false,
    "no answer at all: said as before",
  );
  assert.equal(waitsForTerms({ code: "terms" }), false, "not an answer: no status");
  assert.equal(waitsForTerms(null), false);
  // Settings' requests keep the answer's status, so the same rule reads them
  assert.match(
    src("manage/api.ts"),
    /throw new ApiError\(\s*isTermsRefusal\(r\.status, data\) \? TERMS_WAIT : data\.error \|\| `\$\{r\.status\} \$\{r\.statusText\}`,\s+data,\s+r\.status,?\s*\);/,
  );
});

test("Hear it and Hear whoever talks: refused for the terms, they are as they were, with nothing said", () => {
  const terms = {
    mhz: 145.5,
    status: 409,
    code: "terms",
    message: "Accept the terms of use first.",
    nearest: null,
  };
  const busy = { ...terms, code: "busy", message: "Its receiver is busy just now." };
  let m = earStep(EAR0, { t: "ask", mhz: 145.5 });
  assert.equal(hearView(m, 145.5, "145.5").state, "opening");
  m = earStep(m, quietRefusal({ t: "refused", refusal: terms }, waitsForTerms));
  assert.equal(m.asking, null);
  assert.equal(m.refusal, null);
  assert.deepEqual(hearView(m, 145.5, "145.5"), {
    state: "idle",
    words: null,
    hears: null,
    nearest: null,
    kept: null,
    move: null,
  });
  // any other refusal is said as before
  assert.deepEqual(quietRefusal({ t: "refused", refusal: busy }, waitsForTerms), {
    t: "refused",
    refusal: busy,
  });
  let s = earStep(EAR0, { t: "scan_ask", band: "walkie" });
  s = earStep(
    s,
    quietRefusal({ t: "scan_refused", band: "walkie", refusal: terms }, waitsForTerms),
  );
  assert.equal(s.scanning, null);
  assert.equal(s.scanRefusal, null);
  // the screen's ear takes every event through it
  assert.match(
    src("radio/Hear.tsx"),
    /earActions\(server, player, \(e\) => dispatch\(quietRefusal\(e, waitsForTerms\)\)\)/,
  );
});

test("the playing bar: a step, Hear again, the nearest station refused for the terms say nothing", () => {
  const np = src("components/NowPlaying.tsx");
  assert.match(
    np,
    /const refusalOf = \(mhz: number, e: unknown\): BarRefusal \| null =>\s+\(?waitsForTerms\(e\)\s+\? null\s+: \{/,
  );
  // every refusal the bar says is read by refusalOf
  const sets = np.match(/setRefusal\([^)]*\)/g) ?? [];
  assert.ok(sets.length >= 4);
  for (const s of sets) assert.match(s, /^setRefusal\((null|refusalOf\()/, s);
});

test("Radio's own spots: a move, Set aside and Use it again, Forget, Look around (and for me, as chosen last), the receiver's menu, a note, a watch, learning its own signals", () => {
  const spots = {
    "radio/setup/Details.tsx": 1,
    "radio/Screen.tsx": 3,
    "radio/List.tsx": 2,
    "radio/LookAround.tsx": 2,
    "radio/BandGuide.tsx": 1,
    "radio/RxMenu.tsx": 1,
    "radio/CaughtList.tsx": 1,
    "radio/WatchPanel.tsx": 1,
  };
  const SAYS =
    /toast\(|setSaid\(|showBar\(|setWhy\(|setMoved\(|setTrouble\(|refused\(|setRefused\(/;
  for (const [f, n] of Object.entries(spots)) {
    const s = src(f);
    const blocks = s
      .split("} catch (e) {")
      .slice(1)
      .map((b) => b.slice(0, b.search(/\n {4}\}/)));
    assert.equal(blocks.length, n, f);
    for (const b of blocks) {
      const at = b.indexOf("waitsForTerms(e)"),
        says = b.search(SAYS);
      assert.ok(at >= 0, `${f}: ${b.trim().slice(0, 80)}`);
      assert.ok(says < 0 || at < says, `${f}: said before the terms are looked at`);
    }
  }
});

test("the first run: the panel asks there too, the terms open over the journey kept as the person left it, and it says so before Download", async () => {
  const { TERMS_WAIT, waitsForTerms } = await import("../src/terms/words.ts");
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  const app = src("App.tsx");
  const branch = app.slice(
    app.indexOf("const fromJourney"),
    app.indexOf("return (", app.indexOf("if (journey)") + 200),
  );
  assert.match(
    app,
    /<div hidden=\{terms\}>\s*<Journey \/>\s*<\/div>/,
    "kept mounted while the terms are read from it",
  );
  assert.match(app, /\{terms && \([\s\S]*?<TermsPage mode="read" \/>/);
  const jBlock = app.slice(app.indexOf("if (journey) {"), app.indexOf("if (journey) {") + 1200);
  assert.match(
    jBlock,
    /<TermsAsk \/>/,
    "the journey's own surface asks for the terms as the app does",
  );
  assert.ok(branch.length > 0);
  // Never the server's Terminal words: no toast for a terms refusal, the page's words wherever a message shows.
  assert.equal(waitsForTerms({ data: { code: "terms" }, status: 409 }), true);
  assert.equal(waitsForTerms({ code: "terms" }), true);
  assert.equal(waitsForTerms(new Error("x")), false);
  assert.equal(waitsForTerms(null), false);
  assert.doesNotMatch(TERMS_WAIT, /terms accept|--version|ACCEPT_TERMS/);
  assert.match(
    src("components/ui.tsx"),
    /if \(!waitsForTerms\(e\)\) toast\(\(e as Error\)\.message, true\);/,
  );
  assert.match(
    src("manage/api.ts"),
    /new ApiError\(\s*isTermsRefusal\(r\.status, data\) \? TERMS_WAIT : data\.error/,
  );
  assert.match(src("reading/Ask.tsx"), /isTermsRefusal\(r\.status, d\) \? TERMS_WAIT : d\.error/);
  const j = src("journey/Journey.tsx");
  assert.match(
    j,
    /\{!started && termsWait\(\) && \(\s*<p className="jy-terms" role="note">\s*\{TW\.downloadWaits\}/,
  );
  assert.match(
    j,
    /catch\(\(e: Error\) => \{\s+if \(waitsForTerms\(e\)\) throw e;\s+toast\(e\.message\);\s+\}\)/,
    "refused for the terms, it stays on the step",
  );
});
