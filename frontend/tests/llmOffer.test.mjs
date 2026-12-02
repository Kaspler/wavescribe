// The writing model offered in place where Summary and Ask say no_llm on this machine.
import assert from "node:assert/strict";
import { test } from "node:test";
import { llmAskRow, llmOffer, llmWords } from "../src/lib/models.ts";
import { T } from "../src/reading/strings.ts";

const qwen = {
  id: "qwen",
  name: "Qwen",
  capability: "translate",
  installed: false,
  size_gb: 5.6,
  tier: "default",
  accepted: false,
  in_use: [],
};
const view = (o = {}, e = {}) => ({
  models: [{ ...qwen, ...e }],
  llm: "qwen",
  downloads: {},
  ...o,
});

test("a server that doesn't name the model: as before", () => {
  assert.equal(llmOffer({ models: [qwen] }), null);
  assert.equal(llmOffer(null), null);
});

test("no model that writes fits: none, and no download", () => {
  assert.deepEqual(llmOffer(view({ llm: null })), { kind: "none" });
  assert.deepEqual(llmOffer(view({ llm: "gone" })), { kind: "none" }, "named but not in the list");
});

test("to download: its licence first where its tier asks, and an earlier part goes on", () => {
  const get = llmOffer(view());
  assert.equal(get.kind, "get");
  assert.equal(get.accept, false);
  assert.equal(get.kept, false);
  assert.equal(llmOffer(view({}, { tier: "opt-in" })).accept, true);
  assert.equal(llmOffer(view({}, { tier: "restricted", accepted: true })).accept, false);
  assert.equal(llmOffer(view({}, { have_bytes: 2e9, left_bytes: 3.6e9 })).kept, true);
});

test("downloading, and failed with its job", () => {
  assert.equal(
    llmOffer(view({ downloads: { qwen: { model: "qwen", state: "running", percent: 40 } } })).kind,
    "downloading",
  );
  assert.equal(
    llmOffer(view({ downloads: { qwen: { model: "qwen", state: "stopping" } } })).kind,
    "downloading",
  );
  const failed = llmOffer(
    view({
      downloads: { qwen: { model: "qwen", state: "failed", error: "the network went away" } },
    }),
  );
  assert.equal(failed.kind, "failed");
  assert.equal(failed.job.error, "the network went away");
  assert.equal(
    llmOffer(view({ downloads: { qwen: { model: "qwen", state: "stopped" } } })).kind,
    "get",
    "stopped: download again",
  );
});

test("on disk but not started by this run: no download", () => {
  assert.equal(
    llmOffer(view({ downloads: { qwen: { model: "qwen", state: "done" } } }, { installed: true }))
      .kind,
    "here",
  );
  assert.equal(llmOffer(view({}, { installed: true })).kind, "here");
});

test("what Summary and Ask say in each state, and the one thing to do", () => {
  const w = (o, what = "summaries") => llmWords(llmOffer(o), what);
  assert.deepEqual(w(view({ llm: null })), {
    line: "No model that writes summaries fits this machine.",
    act: "settings",
    label: null,
  });
  assert.equal(
    w(view({ llm: null }), "questions").line,
    "No model that answers questions fits this machine.",
  );
  assert.deepEqual(w(view()), {
    line: "Qwen writes summaries on this machine, offline. It is downloaded once.",
    act: "download",
    label: "Download · 5.6 GB",
  });
  assert.equal(
    w(view(), "questions").line,
    "Qwen answers questions on this machine, offline. It is downloaded once.",
  );
  const accept = w(view({}, { tier: "opt-in", license: "LicenseRef-Some-Terms" }));
  assert.equal(accept.act, "accept");
  assert.match(accept.line, /Its licence \(Some-Terms\) asks you to accept it first\.$/);
  const kept = w(view({}, { have_bytes: 2e9, left_bytes: 3.6e9 }));
  assert.equal(kept.label, "Continue · 3.6 GB");
  assert.equal(
    kept.line,
    "Qwen writes summaries on this machine, offline. 2.0 of 5.6 GB downloaded already: Continue goes on from there.",
  );
  const running = { qwen: { model: "qwen", state: "running", bytes: 1e9, total_bytes: 5.6e9 } };
  assert.deepEqual(w(view({ downloads: running })), {
    line: "Downloading Qwen. Summaries can be made once it's here.",
    act: null,
    label: null,
  });
  assert.equal(
    w(view({ downloads: running }), "questions").line,
    "Downloading Qwen. You can ask once it's here.",
  );
  assert.deepEqual(
    w(
      view({
        downloads: { qwen: { model: "qwen", state: "failed", error: "the network went away." } },
      }),
    ),
    { line: "The download of Qwen failed: the network went away.", act: "retry", label: "Retry" },
  );
  assert.equal(
    w(view({ downloads: { qwen: { model: "qwen", state: "failed" } } })).line,
    "The download of Qwen failed: it didn't say why.",
  );
  assert.deepEqual(w(view({}, { installed: true })), {
    line: "Qwen is downloaded, but this run isn't using it.",
    act: "settings",
    label: null,
  });
  assert.equal(
    w(view({}, { installed: true, error: "out of memory" })).line,
    "Qwen is downloaded but failed to load: out of memory.",
  );
});

test("the header's ask row says it short, and where to go", () => {
  const r = (o) => llmAskRow(llmOffer(o));
  assert.equal(r(view({ llm: null })), "No model that answers questions fits this machine");
  assert.equal(r(view()), "Asking needs Qwen: open Ask to download it");
  assert.equal(
    r(view({}, { tier: "restricted" })),
    "Asking needs Qwen: open Ask to accept its licence",
  );
  assert.equal(
    r(view({}, { have_bytes: 2e9, left_bytes: 3.6e9 })),
    "Asking needs Qwen: open Ask to continue its download",
  );
  assert.equal(
    r(
      view({
        downloads: { qwen: { model: "qwen", state: "running", bytes: 1e9, total_bytes: 5.6e9 } },
      }),
    ),
    "Asking waits for Qwen: 1.0 of 5.6 GB",
  );
  assert.equal(
    r(view({ downloads: { qwen: { model: "qwen", state: "failed" } } })),
    "Asking needs Qwen: its download failed, open Ask to retry",
  );
  assert.equal(
    r(view({}, { installed: true })),
    "Asking needs Qwen, downloaded but not in use: open Ask",
  );
});

test("from a server that names no model, Summary's way to Settings asks for no restart", () => {
  // a model downloaded from the page is used by the run at once (app.models_changed)
  const said = T.summaryOffWhat.no_llm_here;
  assert.match(said, /Settings → Languages/);
  assert.match(said, /once it's here/, "as the offer in place says it");
  assert.doesNotMatch(said, /start|again/i);
});
