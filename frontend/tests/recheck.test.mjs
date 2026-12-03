// The second listen's switch in Settings → Languages: what it says it gives and costs, the quiet
// line of counts while on, and the model offered while none is installed.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve(spec, ctx, next) {
    if (/^\.\.?\//.test(spec) && !/\.[cm]?[jt]sx?$/.test(spec)) return next(`${spec}.ts`, ctx);
    return next(spec, ctx);
  },
});

const { RECHECK_NONE, recheckCounts, recheckGives, recheckOf, recheckOffer } =
  await import("../src/lib/recheck.ts");
const installed = JSON.parse(
  readFileSync(new URL("./fixtures/models-installed.json", import.meta.url), "utf8"),
);
const clean = JSON.parse(
  readFileSync(new URL("./fixtures/models-clean.json", import.meta.url), "utf8"),
);

test("the answer is taken as the server gives it, and a server without the switch shows none", () => {
  assert.deepEqual(
    recheckOf({
      on: true,
      model: "whisper-large-v3-turbo",
      waiting: 2,
      replaced: 3,
      kept: 12,
      skipped: 1,
    }),
    { on: true, model: "whisper-large-v3-turbo", waiting: 2, replaced: 3, kept: 12, skipped: 1 },
  );
  assert.deepEqual(recheckOf({ on: false, model: null }), {
    on: false,
    model: null,
    waiting: 0,
    replaced: 0,
    kept: 0,
    skipped: 0,
  });
  assert.equal(recheckOf(undefined), null);
  assert.equal(recheckOf({ model: "x" }), null);
});

test("one sentence on what it gives and costs, with the memory of the model that does it", () => {
  assert.equal(
    recheckGives(1.8),
    "A second speech model hears such a line again and writes it again when it hears the station's language: fewer misheard lines, at the cost of about 1.8 GB of memory while stations run.",
  );
  assert.match(recheckGives(null), /at the cost of the memory it takes while stations run\.$/);
});

test("while on, the counts since the start in one quiet line, only those that happened", () => {
  const r = { on: true, model: "w", waiting: 0, replaced: 3, kept: 12, skipped: 1 };
  assert.equal(
    recheckCounts(r, "Whisper large-v3-turbo"),
    "Whisper large-v3-turbo listens again. Since Wavescribe started: 3 lines written again, 12 left as heard, 1 skipped while busy.",
  );
  assert.equal(
    recheckCounts({ ...r, replaced: 1, kept: 0, skipped: 0, waiting: 2 }, "W"),
    "W listens again. Since Wavescribe started: 1 line written again. 2 waiting now.",
  );
  assert.equal(
    recheckCounts({ ...r, replaced: 0, kept: 0, skipped: 0 }, "W"),
    "W listens again. Nothing has needed it since Wavescribe started.",
  );
});

test("with none installed, the first Whisper in the order that speaks a station's language is offered", () => {
  const offer = recheckOffer(clean, ["pt-PT"]);
  assert.equal(offer?.id, "whisper-large-v3-turbo", "the order's own, before the larger one");
  assert.equal(offer.installed, false);
  assert.match(
    RECHECK_NONE,
    /^No second speech model is installed, so nothing is checked again\.$/,
  );
});

test("nothing is offered once a Whisper is installed, or when none fits this machine", () => {
  assert.equal(recheckOffer(installed, ["pt-PT"]), null);
  const tooBig = {
    ...clean,
    models: clean.models.map((e) =>
      /whisper/i.test(e.id) ? { ...e, fit: { ...e.fit, level: "too_big" } } : e,
    ),
  };
  assert.equal(recheckOffer(tooBig, ["pt-PT"]), null);
});

test("a Whisper is one by the family the server names, whatever its id says", () => {
  const rename = (id) => (id === "whisper-large-v3-turbo" ? "my-fine-tune" : id);
  const renamed = {
    ...clean,
    models: clean.models.map((e) => ({
      ...e,
      id: rename(e.id),
      family: rename(e.id) === "my-fine-tune" ? "whisper" : "",
    })),
    chains: { ...clean.chains, asr: clean.chains.asr.map(rename) },
  };
  assert.equal(recheckOffer(renamed, ["pt-PT"])?.id, "my-fine-tune");
  const unnamed = { ...clean, models: clean.models.map((e) => ({ ...e, family: "" })) };
  assert.equal(recheckOffer(unnamed, ["pt-PT"]), null, "an id with whisper in it isn't enough");
});
